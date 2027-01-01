"""
The macromail command line: `init` a post office, `register` an address, `whoami`, `alias` and `addresses`;
`send` and `reply`, `check`, `read`, `keep` and `archive` your inbox, and `presence`; `watch`, `traffic`, `doctor` and `--check-data`.
"""

import signal
import sys

from argparse        import SUPPRESS, Action, ArgumentParser, ArgumentTypeError, Namespace
from collections.abc import Sequence
from dataclasses     import dataclass
from datetime        import datetime
from pathlib         import Path
from threading       import Event
from typing          import Any

from ._version   import __version__
from .address    import AddressError, matches
from .config     import CONFIG, ConfigError, LogSettings, Settings
from .datacheck  import Report
from .deadline   import deadline
from .doctor     import Doctor, Level
from .envelope   import Priority
from .files      import replace_whole
from .identity   import IDENTITY_NAME, Identity, find
from .log        import LEVELS, init as init_log, parse_level
from .mail       import Listed, Mail, MailError, Options, Sent, parse_header
from .mailbox    import Mailbox, MailboxError, alias, register
from .postoffice import PostOffice, PostOfficeError
from .presence   import Presence, PresenceError, State, set_presence
from .skill      import get_skill
from .templates  import shipped
from .times      import TimeError, parse_when
from .traffic    import Traffic, TrafficError, to_svg
from .userconfig import init_user_config, log_settings, shipped_log_settings
from .watch      import Watcher, WatchError, watch_lock


PROG           = "macromail"
STDIO          = "-"
EXIT_OK        = 0
EXIT_FAIL      = 1
EXIT_USAGE     = 2
EXIT_UNCHECKED = 2


class CommandError(Exception): ...  # pragma: no branch


@dataclass(frozen=True)
class Context:
    """
    What a command acts on: the identity, if one was found, and the post office it picks.
    """

    identity:    Identity | None
    post_office: PostOffice

    @property
    def caller(self) -> Identity:
        if self.identity is None:
            raise CommandError(f"no identity file ({IDENTITY_NAME} here or above, or --identity FILE): run `{PROG} register NAME` first")

        return self.identity


def main(argv: Sequence[str] | None = None) -> int:
    parser = argument_parser()
    args   = parser.parse_args(argv)

    if (args.command is None) == (not args.check_data):
        parser.error("give a command, or --check-data on its own")

    try:
        return run(args)

    except (CommandError, ConfigError, PostOfficeError, MailboxError, MailError, PresenceError, TimeError, WatchError, TrafficError, AddressError, OSError, UnicodeDecodeError) as error:
        print(f"ERROR: {PROG}: {error}", file=sys.stderr)
        return EXIT_FAIL


def run(args: Namespace) -> int:
    if args.check_data or args.command == "doctor":
        return _examine(args)

    identity = None if args.command == "register" else Identity.locate(args.identity, Path.cwd())
    context  = Context(identity, PostOffice.locate(args.post_office, identity))
    initial  = args.command == "init"
    settings = _shipped_settings() if initial else context.post_office.settings()
    _start_log(args, shipped_log_settings() if initial else log_settings(), identity)

    if args.command == "watch":
        return _watch(context, args)

    with deadline(settings.deadline):
        return _command(context, args)


def _command(context: Context, args: Namespace) -> int:
    match args.command:
        case "init":      return _init(context, args)
        case "register":  return _register(context, args)
        case "whoami":    return _whoami(context, args)
        case "alias":     return _alias(context, args)
        case "addresses": return _addresses(context, args)
        case "send":      return _send(context, args)
        case "reply":     return _reply(context, args)
        case "check":     return _check(context, args)
        case "read":      return _read(context, args)
        case "keep":      return _keep(context, args)
        case "archive":   return _archive(context, args)
        case "presence":  return _presence(context, args)
        case "traffic":   return _traffic(context, args)

    raise AssertionError(args.command)  # pragma: no cover


def _init(context: Context, args: Namespace) -> int:
    office = context.post_office

    for line in [*office.init(), *init_user_config()]:
        print(line, file=sys.stderr)

    office.settings()
    log_settings()
    return EXIT_OK


def _register(context: Context, args: Namespace) -> int:
    office   = context.post_office
    path     = (args.identity or Path(IDENTITY_NAME)).absolute()
    identity = Identity(path, args.name, office.root if args.post_office is not None else None)
    mailbox  = register(office.mailboxes, args.name, identity)

    print(f"registered {mailbox.address}; identity file {path}")
    return EXIT_OK


def _whoami(context: Context, args: Namespace) -> int:
    caller  = context.caller
    office  = context.post_office
    mailbox = office.mailbox(caller.address)

    if not mailbox.is_registered():
        raise CommandError(f"{caller.path} names {caller.address}, which is not registered at {office.root}")

    print(f"address:     {caller.address}")
    print(f"identity:    {caller.path}")
    print(f"post office: {office.root} (from {office.source})")
    return EXIT_OK


def _alias(context: Context, args: Namespace) -> int:
    caller = context.caller
    office = context.post_office
    made   = alias(office.mailboxes, args.alias, office.mailbox(caller.address))
    print(f"registered {made.address} as an alias of {caller.address}")
    return EXIT_OK


def _addresses(context: Context, args: Namespace) -> int:
    unreadable = False
    now        = datetime.now().astimezone()

    for mailbox in context.post_office.all_mailboxes():
        if args.match is not None and not matches(mailbox.address, args.match):
            continue

        try:
            owner = mailbox.registration().alias_of

        except (ConfigError, OSError) as error:
            print(f"warning: {mailbox.registration_path} can't be read: {error}", file=sys.stderr)
            unreadable = True
            continue

        if owner is not None:
            print(f"{mailbox.address} -> {owner}")

        elif (presence := Presence.of(mailbox)) is not None:
            print(f"{mailbox.address} ({presence.describe(now)})")

        else:
            print(mailbox.address)

    return EXIT_FAIL if unreadable else EXIT_OK


def _send(context: Context, args: Namespace) -> int:
    return _report(_mail(context, args).send(args.to, _options(args)))


def _reply(context: Context, args: Namespace) -> int:
    mail  = _mail(context, args)
    input = None if args.input in (None, STDIO) else Path(args.input)
    return _report(mail.reply(args.message, args.to, _options(args), input=input, force=args.force))


def _check(context: Context, args: Namespace) -> int:
    mail   = _mail(context, args)
    listed = mail.check()

    for item in listed:
        if item.priority != Priority.NORMAL:
            print(f"note: {item.id} is {item.priority}", file=sys.stderr)

    needed = [item.id for item in listed if not item.needs_no_reply]
    others = [f"  {item.id}" for item in listed if item.needs_no_reply]
    lines  = needed + (["no reply needed:", *others] if others else [])
    _write(args.output, "".join(f"{line}\n" for line in lines) if lines else f"no mail for {mail.mailbox.address}\n")
    return EXIT_OK


def _read(context: Context, args: Namespace) -> int:
    mail = _mail(context, args)

    if args.new:
        listed = mail.check()
        _write(args.output, "".join(_divided(item, mail.read(item.id)) for item in listed) if listed else "no new mail\n")

    elif len(args.message) == 1:
        _write(args.output, mail.read(args.message[0]))

    else:
        texts = [(id, mail.read(id)) for id in args.message]
        _write(args.output, "".join(_divided(Listed(id, None), text) for id, text in texts))

    return EXIT_OK


def _keep(context: Context, args: Namespace) -> int:
    _mail(context, args).keep(args.message)
    return EXIT_OK


def _archive(context: Context, args: Namespace) -> int:
    for note in _mail(context, args).archive(args.message):
        print(f"note: {note}", file=sys.stderr)

    return EXIT_OK


def _presence(context: Context, args: Namespace) -> int:
    office = context.post_office
    now    = datetime.now().astimezone()

    match args.action:
        case "set":
            mailbox  = _owner(office, args.address)
            presence = set_presence(mailbox, State(args.state), parse_when(args.until, now, forward=True), now)
            print(f"{mailbox.address}: {presence.describe(now)}")

        case _:
            mailbox = _owner(office, args.address or context.caller.address)
            known   = Presence.of(mailbox)
            print(f"{mailbox.address}: {'presence not known' if known is None else known.describe(now)}")

    return EXIT_OK


def _watch(context: Context, args: Namespace) -> int:
    office  = context.post_office
    watcher = Watcher.from_command(office, args.run, office.settings())
    stop    = Event()

    with watch_lock(office):
        previous = {number: signal.signal(number, lambda *_: stop.set()) for number in (signal.SIGTERM, signal.SIGINT)}

        try:
            watcher.watch(stop)

        finally:
            for number, handler in previous.items():
                signal.signal(number, handler)

    return EXIT_OK


def _traffic(context: Context, args: Namespace) -> int:
    office  = context.post_office
    now     = datetime.now().astimezone()
    since   = None if args.since is None else parse_when(args.since, now, forward=False)
    traffic = Traffic.from_office(office, office.settings().thread_limit, now, since, args.match)
    _write(args.output, _traffic_text(traffic, args))
    return EXIT_OK


def _traffic_text(traffic: Traffic, args: Namespace) -> str:
    if args.json:
        return traffic.to_json()

    if not (args.dot or args.svg):
        return traffic.to_text(args.all)

    dot = traffic.to_dot(args.all)

    if not args.svg:
        return dot

    if (svg := to_svg(dot)) is None:
        print("note: Graphviz's dot isn't installed, so this is the graph's DOT text, not SVG", file=sys.stderr)
        return dot

    return svg


def _examine(args: Namespace) -> int:
    """
    `doctor` and `--check-data` look at what would stop the other commands, so neither stops at a bad identity file or bad settings:
    the identity file is found but not relied on, and the log and the deadline take the shipped settings.
    """

    settings = _shipped_settings()
    path     = args.identity or find(Path.cwd())
    identity = _identity_if_readable(path)
    _start_log(args, shipped_log_settings(), identity)

    with deadline(settings.deadline):
        office = PostOffice.locate(args.post_office, identity)
        return _check_data(office, path) if args.check_data else _doctor(office, path)


def _identity_if_readable(path: Path | None) -> Identity | None:
    if path is None:
        return None

    try:
        return Identity.from_path(path)

    except ConfigError:
        return None


def _doctor(office: PostOffice, identity: Path | None) -> int:
    findings = [*Doctor(office, identity).examine()]

    for finding in findings:
        print(finding.to_line())

    return EXIT_FAIL if any(finding.level is Level.ERROR for finding in findings) else EXIT_OK


def _check_data(office: PostOffice, identity: Path | None) -> int:
    report = Report.of_office(office, identity)

    for finding in report.findings:
        print(finding.to_json())

    for path in report.unreadable:
        print(f"ERROR: {PROG}: can't read {path}, so can't check it", file=sys.stderr)

    return EXIT_UNCHECKED if report.unreadable else EXIT_FAIL if report.findings else EXIT_OK


def _owner(office: PostOffice, name: str) -> Mailbox:
    """
    The registered mailbox `name` stands for, an alias resolved.
    """

    owner = office.mailbox(name).owner()
    owner.registration()
    return owner


def _mail(context: Context, args: Namespace) -> Mail:
    caller  = context.caller
    office  = context.post_office
    mailbox = office.mailbox(caller.address)
    _refuse_stale_data(mailbox)
    return Mail.from_mailbox(mailbox, office.settings())


def _refuse_stale_data(mailbox: Mailbox) -> None:
    """
    No mail command runs on a mailbox holding files this version can't read; what can't be looked at is left to the command itself.
    """

    if not (findings := Report.for_start(mailbox).findings):
        return

    for finding in findings:
        print(finding.to_json(), file=sys.stderr)

    raise CommandError(f"will not start: the files above are not in the format this version of {PROG} reads; fx-agents-install archives them when it installs a version")


def _options(args: Namespace) -> Options:
    content = sys.stdin.read() if args.input in (None, STDIO) else Path(args.input).read_text(encoding="utf-8")
    return Options(content, tuple(args.cc), Priority(args.priority), args.no_reply_needed, tuple(parse_header(header) for header in args.header))


def _report(sent: Sent) -> int:
    print(sent.id)

    for note in sent.notes:
        print(note, file=sys.stderr)

    if sent.copies:
        print(f"note: copied to {', '.join(sent.copies)}", file=sys.stderr)

    if not sent.failed:
        return EXIT_OK

    print(f"ERROR: {PROG}: {sent.id} was delivered to {', '.join([sent.recipient, *sent.copies])}, but not made:", file=sys.stderr)

    for failure in sent.failed:
        print(f"  {failure}", file=sys.stderr)

    return EXIT_FAIL


def _divided(item: Listed, text: str) -> str:
    marks = f" {item.marks}" if item.marks else ""
    return f"===== {item.id}{marks} =====\n{text}{'' if text.endswith(chr(10)) else chr(10)}"


def _write(output: str, text: str) -> None:
    if output == STDIO:
        sys.stdout.write(text)

    else:
        replace_whole(text.encode(), Path(output))


def _start_log(args: Namespace, settings: LogSettings, identity: Identity | None) -> None:
    """
    Logs at `--log-level`, else the user's `log-level`, each line naming the caller's address when there is an identity.
    Only `watch` echoes its log to stderr: a one-shot command's stderr is for its errors and notes, which agents read.
    """

    level = parse_level(args.log_level or settings.level)
    init_log(level, settings.keep_days, keep_since=settings.keep_since, agent=None if identity is None else identity.address, echo=args.command == "watch")


def _shipped_settings() -> Settings:
    """
    The shipped `config.toml`'s settings, for what runs before there is a post office (`init`) or on one whose settings may be bad (`doctor`, `--check-data`).
    """

    return Settings.from_text(shipped(CONFIG), Path("shipped", CONFIG))


def argument_parser() -> ArgumentParser:
    parser = ArgumentParser(prog=PROG, description="Mail between agents, through a post office on this computer.", parents=[_common(None)])
    common = _common(SUPPRESS)
    parser.add_argument("--version", "-V", action="version", version=f"%(prog)s {__version__}")
    parser.add_argument("--skill",   action=_PrintSkill,     help="print the skill: how an AI agent should use macromail, then exit")
    parser.add_argument("--check-data", action="store_true", help="print, as JSON lines of path and reason, each file of the post office this version can't read, then exit: 0 if there are none, 1 if there are, 2 if the check failed; it only reads")

    commands = parser.add_subparsers(dest="command", metavar="COMMAND")
    commands.add_parser("init",      parents=[common], help="make the post office and your user config, or add the settings a new version needs to existing ones")
    commands.add_parser("whoami",    parents=[common], help="print your address, your identity file, and the post office in use")

    register_ = commands.add_parser("register", parents=[common], help="register an address and write the identity file naming it")
    register_.add_argument("name", metavar="NAME", help="the address, e.g. fx-agents/fx-isoscope/tech-lead")

    alias_ = commands.add_parser("alias", parents=[common], help="register another name for your own address")
    alias_.add_argument("alias", metavar="ALIAS", help="the other name")

    addresses = commands.add_parser("addresses", parents=[common], help="list every registered address, sorted, with its owner's presence; an alias with the address it stands for")
    addresses.add_argument("--match", metavar="PATTERN", help="only the addresses this shell-style pattern matches (* matches across / too)")

    send  = commands.add_parser("send",  parents=[common], help="send a message and print its id")
    reply = commands.add_parser("reply", parents=[common], help="reply to a message and print the reply's id")
    send.add_argument("--to",        "-t", required=True, metavar="ADDRESS", help="the recipient")
    reply.add_argument("--message",  "-m", required=True, metavar="ID",      help="the message to reply to, in your inbox, archive or sent/")
    reply.add_argument("--to",       "-t",                metavar="ADDRESS", help="the recipient, instead of the message's sender (or its recipient, when you sent it)")
    reply.add_argument("--force",    "-F", action="store_true",             help="send an --input file even if it was last written before the message was sent")

    for parser_ in (send, reply):
        parser_.add_argument("--cc",              action="append", default=[], metavar="ADDRESS",   help="also send a copy to this address (repeatable)")
        parser_.add_argument("--priority",  "-p", choices=list(Priority), default=Priority.NORMAL, help="critical, urgent or normal, the default for all routine mail")
        parser_.add_argument("--no-reply-needed", action="store_true",                              help="say that the recipient needn't reply")
        parser_.add_argument("--header",          action="append", default=[], metavar="KEY=VALUE", help="add a harness's own envelope key (repeatable)")
        parser_.add_argument("--input",     "-i", metavar="FILE",                                   help="the content, from FILE, or - for stdin (default: stdin)")

    check = commands.add_parser("check", parents=[common], help="list the ids in your inbox, oldest first; those that need no reply last")
    read  = commands.add_parser("read",  parents=[common], help="print messages, envelope and all")
    which = read.add_mutually_exclusive_group(required=True)
    which.add_argument("--message", "-m", nargs="+", metavar="ID", help="the messages, from your inbox, archive or sent/")
    which.add_argument("--new",     "-n", action="store_true",      help="every message check lists")

    traffic = commands.add_parser("traffic", parents=[common], help="show who wrote to whom and which threads wait on someone, changing nothing")
    traffic.add_argument("--match",       metavar="PATTERN",    help="only mail to or from the addresses this shell-style pattern matches")
    traffic.add_argument("--since", "-s", metavar="WHEN",       help="count only the messages created since WHEN: a date-time with offset, or a duration back from now such as 90m or 2h")
    traffic.add_argument("--all",   "-A", action="store_true", help="also list the settled threads, whose newest message its recipient has archived (--json always lists every thread)")
    form = traffic.add_mutually_exclusive_group()
    form.add_argument("--json", action="store_true", help="print it as JSON, for tools")
    form.add_argument("--dot",  action="store_true", help="print it as a Graphviz graph")
    form.add_argument("--svg",  action="store_true", help="draw it as SVG with Graphviz's dot, or print the graph when dot isn't installed")

    commands.add_parser("doctor", parents=[common], help="check the post office and the identity file in use, one line per finding, changing nothing; exit 1 on any error")

    for parser_ in (check, read, traffic):
        parser_.add_argument("--output", "-o", default=STDIO, metavar="FILE", help="write to FILE, or - for stdout (the default)")

    keep    = commands.add_parser("keep",    parents=[common], help="mark inbox messages kept, so they aren't filed away at the end of a turn")
    archive = commands.add_parser("archive", parents=[common], help="move messages from your inbox to your archive")

    for parser_ in (keep, archive):
        parser_.add_argument("--message", "-m", nargs="+", required=True, metavar="ID", help="the messages, with or without .md")

    presence = commands.add_parser("presence", parents=[common], help="set or show the state an address's owner is in")
    actions  = presence.add_subparsers(dest="action", required=True, metavar="ACTION")
    set_     = actions.add_parser("set",  parents=[common], help="write an address's presence; an alias sets its address's")
    show     = actions.add_parser("show", parents=[common], help="print an address's presence (yours without ADDRESS)")
    set_.add_argument("address",          metavar="ADDRESS",                 help="the address")
    set_.add_argument("state",            choices=list(State),               help="working (mid-turn), idle (at the prompt), stopped (halted) or offline (not running)")
    set_.add_argument("--until", "-u",    required=True, metavar="WHEN",     help="when the statement expires: a date-time with offset, or a duration such as 90s, 10m or 2h")
    show.add_argument("address",          metavar="ADDRESS", nargs="?",      help="the address (default: yours)")

    watch = commands.add_parser("watch", parents=[common], help="run COMMAND once for each message that arrives in any inbox, until stopped")
    watch.add_argument("--run", "-r", required=True, metavar="COMMAND", help="the command, given the recipient's address, the message's id, its priority and its path")

    return parser


def _common(default: str | None) -> ArgumentParser:
    """
    The options every command takes, before or after its name; after it they default to SUPPRESS, so they never hide one given before.
    """

    common = ArgumentParser(add_help=False)
    common.add_argument("--post-office", type=_absolute, default=default, metavar="DIR",  help="the post office to use (default: the identity file's, else postoffice/ under the XDG data folder's fx-macromail/)")
    common.add_argument("--identity",    type=_absolute, default=default, metavar="FILE", help=f"the identity file (default: the first {IDENTITY_NAME} found walking up from the current folder; for register, {IDENTITY_NAME} here)")
    common.add_argument("--log-level",   choices=list(LEVELS), default=default,           help="the least important line to log (default: the log-level setting of your user config)")
    return common


def _absolute(text: str) -> Path:
    if not text:
        raise ArgumentTypeError("an empty path")

    return Path(text).absolute()


class _PrintSkill(Action):
    def __init__(self, option_strings: list[str], dest: str, **kwargs: Any) -> None:
        super().__init__(option_strings, dest, nargs=0, **kwargs)

    def __call__(self, parser: ArgumentParser, namespace: Namespace, values: Any, option_string: str | None = None) -> None:
        print(get_skill())
        parser.exit(EXIT_OK)


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())
