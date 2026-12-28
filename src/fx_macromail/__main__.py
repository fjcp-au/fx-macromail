"""
The fx-macromail command line: `init` a microspace's mail, `run` the mover, `doctor` the settings and the mail, or `heal` (reserved);
for a microagent, `send`, `reply`, `check`, `read` and `archive` its mail, and list the `addresses` it can write to;
for fx-macroscope and fx-macroharness, show, nominate, follow or release a microbox's `recipient` conversation; and show the macrospace's mail `traffic`.
"""

import faulthandler
import logging
import os
import sys
import tempfile
import threading
import time

from argparse        import SUPPRESS, Action, ArgumentParser, ArgumentTypeError, Namespace
from collections.abc import Callable, Iterator, Sequence
from contextlib      import contextmanager, suppress
from datetime        import UTC, datetime
from pathlib         import Path

from ._version   import __version__
from .addresses  import Addresses
from .config     import Address, ConfigError, ConversationID, LocalConfig, code_address, conversation_id, slugify
from .datacheck  import Report
from .log        import DEFAULT_LEVEL, LEVELS, init as init_log, logs_folder, parse_level
from .doctor     import Level, examine_microbox, examine_settings, examine_tree
from .macrospace import MACROSPACE_DIR, macrospace_root
from .envelope   import AUTO_KINDS
from .mail       import MAX_THREAD_LENGTH, URGENT_LIMIT, URGENT_PER_RECIPIENT, Inbox, Mail, MailError, existing_microbox, message_id
from .microbox   import Microbox, MicroboxError
from .protocol   import LineWriter, MessageID, Seconds
from .routing    import ConvoError, key_of, split_target
from .runner     import EXIT_FAILURE, Runner
from .settings   import Settings, SettingsSource
from .templates  import shipped
from .traffic    import Traffic, TrafficError, to_svg


PROG             = "fx-macromail"
DEFAULT_INTERVAL = 1.0
STDIO            = "-"
AGENT_ENV        = "FX_AGENTS_MICROAGENT_ID"
OLD_AGENT_ENV    = "MICA_AGENT"
CONVERSATION_ENV = "MICA_CONVERSATION"

MAIL_DEADLINE = 20
DEADLINE_LOG  = "mail-deadline.log"

EXIT_USAGE        = 2
EXIT_CHECK_FAILED = 2


def main(argv: Sequence[str] | None = None) -> int:
    parser = _argument_parser()
    args   = parser.parse_args(argv)

    if args.check_data:
        return _check_data()

    if args.command is not None and (refusal := _refuse_stale_data(args)) is not None:
        return refusal

    match args.command:
        case "init" if args.address is not None and args.microbox is None:
            parser.error("--address/-a needs --microbox/-b DIR: it is the address of that microspace")

        case "read" if args.all and not args.new:
            parser.error("--all/-A needs --new/-n: it widens which new mail is read")

        case "init":    return _init(args)
        case "run":    return _run(args)
        case "doctor": return _doctor(args)
        case "heal":   return _heal()

        case "send":    return _mail(_send,    args)
        case "reply":   return _mail(_reply,   args)
        case "check":   return _mail(_check,   args)
        case "read":    return _mail(_read,    args)
        case "archive": return _mail(_archive, args)
        case "keep":    return _mail(_keep,    args)

        case "addresses": return _addresses(args)
        case "recipient": return _recipient(args)
        case "traffic":   return _traffic(args)

        case _:
            parser.print_help(file=sys.stderr)
            return EXIT_USAGE


def _argument_parser() -> ArgumentParser:
    ap = ArgumentParser(prog=PROG, description="Deliver macromail between the microspaces of a macrospace.")
    ap.add_argument("--version", "-V", action="version", version=f"%(prog)s {__version__}")
    ap.add_argument("--check-data",    action="store_true", help="print, as JSON lines of path and reason, each file this version cannot read (in the user's and the macrospace's config and every microspace's config and mail under the macrospace at or above here), then exit: 0 if there are none, 1 if there are, 2 if the check failed; it only reads")
    ap.add_argument("--skill",         action=_PrintSkill, help="print the skill that teaches an AI agent to use its mail with these commands, then exit")

    sp     = ap.add_subparsers(dest="command")
    init   = sp.add_parser("init",   help="with --microbox, set up a microspace's mail: its .microspace/mail/ folder, and its address in a [mail] section of .microspace/config.toml")
    run    = sp.add_parser("run",    help="run the mover, speaking the JSONL protocol on stdin and stdout")
    doctor = sp.add_parser("doctor", help="check the settings, from the macrospace config, and with --microbox or --root the mail of a microspace or every one under a root, changing nothing")
    heal   = sp.add_parser("heal",   help="reserved for fixing what doctor finds; does nothing yet")

    send    = sp.add_parser("send",    help=f"post a message to the outbox, for the mover to deliver, and print its id; it records ${CONVERSATION_ENV}, if set, as from-conversation; to send to one conversation of a microspace, give --address CODE/NAME")
    reply   = sp.add_parser("reply",   help=f"post a reply to a message from the inbox or the archive, to its sender (or its recipient, if this microspace sent it), and to the conversation it came from, and print its id; a thread stops at {MAX_THREAD_LENGTH} messages")
    check   = sp.add_parser("check",   help=f"list the ids of the messages in the inbox, oldest first (one line saying so if it is empty); with ${CONVERSATION_ENV} set, only the ones for that conversation")
    read    = sp.add_parser("read",    help="print a message from the inbox, or else the archive: its front matter, then its content; or with --new, every message `check` would list")
    archive = sp.add_parser("archive", help="move a message from the inbox to the archive; one for another live conversation is refused to whoever the harness names as the agent, a human in an agent's terminal included (it acts as that agent; --force overrides); with no agent named, only a warning")
    keep    = sp.add_parser("keep",    help="mark a message in the inbox kept, in its front matter: you mean to come back to it, so `check` lists it as kept and the mover reports the mark; archive it when it is done with; one for another live conversation is refused to an agent that names itself")

    addresses = sp.add_parser("addresses", help=f"list the addresses there are to send to: every microspace with mail in the macrospace, at any depth under the nearest directory at or above this one's that holds a {MACROSPACE_DIR}/, or with --root under DIR; under each, its conversations as CODE/NAME")
    traffic   = sp.add_parser("traffic",   help="show the macrospace's mail traffic, reading every microspace's inbox, outbox and archive and changing nothing: messages per pair, the threads waiting on someone, and warnings (a thread near its cap, a held message, an inbox message over a day old)")
    recipient = sp.add_parser("recipient", help="print the conversation new mail to this microspace goes to (nothing if none is set), from [mail] in .microspace/config.local.toml, and whether it was nominated or followed; with --set, --follow, --release or --clear change it")

    init.add_argument("--microbox", "-b", type=Path,  metavar="DIR",  help="the microspace (a directory with a .microspace/) whose mail to set up")
    init.add_argument("--address",  "-a", type=_code, metavar="CODE", help="with -b, the microspace's address: letters and digits only, lowercased (default: the directory's name, lowercased, with everything else removed)")


    run.add_argument("--root",     "-r", type=Path,     required=True,            metavar="DIR",     help="the microspace with mail in this directory, or else every one found under it (required)")
    run.add_argument("--interval", "-n", type=_seconds, default=DEFAULT_INTERVAL, metavar="SECONDS", help=f"seconds between scans (default: {DEFAULT_INTERVAL:g})")
    run.add_argument("--once",           action="store_true",                                       help="make one delivery pass, then exit")
    run.add_argument("--log-level",      choices=list(LEVELS), default=DEFAULT_LEVEL,               help=f"the least important line to log, to stderr and the files under the user's state folder, logs/fx-macromail/ (default: {DEFAULT_LEVEL})")

    _add_where(doctor, "check")
    _add_where(heal,   "heal")

    for parser in (send, reply, check, read, archive, keep, recipient):
        parser.add_argument("--microbox", "-b", type=Path, default=Path("."), metavar="DIR", help="the microspace whose mail to use (default: the current directory)")

    change = recipient.add_mutually_exclusive_group()
    change.add_argument("--set",     "-s", type=_conversation_id, metavar="ID", help="nominate this live conversation (its directory name in .microspace/convos/, current or stale, or just its stamp; stored as the stamp, its identity, so a rename keeps it): it stays the recipient, whatever --follow says, until another is nominated, it is released, or it is archived or gone")
    change.add_argument("--follow",  "-f", type=_conversation_id, metavar="ID", help="make this conversation the recipient, unless a live one is nominated, in which case change nothing (every automatic move)")
    change.add_argument("--release",       type=_conversation_id, metavar="ID", help="if this conversation is the nominated recipient, drop the nomination but keep it the recipient, so the next --follow moves it; otherwise change nothing (a Stop of its session)")
    change.add_argument("--clear",   "-c", action="store_true",               help="drop the recipient and any nomination")

    send.add_argument("--address",  "-a", type=_target, required=True, metavar="CODE[/CONVERSATION]", help="the recipient's address (required); CODE/CONVERSATION is one of its conversations, by slug, six-digit time (if unique), unique prefix or full id, as `addresses` lists them (CODE/NAME of your own microspace is allowed, to reach another of its conversations; a name that matches none or several is refused)")
    reply.add_argument("--address", "-a", type=_code,                   metavar="CODE", help="reply to this address instead of the message's sender")

    for parser in (send, reply):
        parser.add_argument("--cc", action="append", type=_copy, default=[], metavar="CODE[/CONVERSATION]", help="also copy the message to this address, or with CODE/CONVERSATION to one of its conversations, as for --address; may be given more than once; the macrospace's coordinator, if its settings name one, is copied anyway")
        parser.add_argument("--input", "-i", default=STDIO, metavar="FILE", help="read the message's content from this file, or - for stdin (default: stdin)")
        parser.add_argument("--urgent", "-u", action="store_true", help=f"mark the message urgent, so the recipient's harness may show it to a working agent mid-turn: only to stop it, change its plan or correct its work in progress; at most {URGENT_LIMIT} per recipient (address and, when given, its conversation) per {URGENT_PER_RECIPIENT.seconds // 60} minutes from one conversation, except during a Red Alert, when there is no limit; over it a message goes as normal mail, saying so on stderr")

    for parser in (send, reply):
        parser.add_argument("--low", action="store_true", help="mark the message low: nobody need act on it within minutes (a report, a note), so it is gathered and rides in with any other nudge (normal mail, a person, a reminder), and wakes the recipient after 15 minutes at most, and is read with other mail; refused with --urgent; every copy (--cc) is low whatever the original's kind")

    send.add_argument("--auto", choices=AUTO_KINDS, metavar="KIND", help=f"say that a harness wrote the message, not an agent ({', '.join(AUTO_KINDS)}): the recipient's `check` and `read` list it as mail that needs no reply, marked with its kind; for harnesses, not agents; never urgent")
    reply.add_argument("--force", "-F", action="store_true", help="send the --input file even if it was last written before the message it answers was created (by default refused, as likely an old reply)")
    archive.add_argument("--force", "-F", action="store_true", help=f"archive the message even if it is for another conversation (by default refused when ${AGENT_ENV}, else ${CONVERSATION_ENV}, names this agent and the message is another live conversation's)")

    reply.add_argument("--message", "-m", type=_message, required=True, metavar="ID", help="the message's id, with or without its .md (required)")

    for parser in (archive, keep):
        parser.add_argument("--message", "-m", type=_message, action="append", dest="messages", required=True, metavar="ID", help="the message's id, with or without its .md (required); give it again for each further message")

    which = read.add_mutually_exclusive_group(required=True)
    which.add_argument("--message", "-m", type=_message, action="append", dest="messages", metavar="ID", help="the message's id, with or without its .md; give it again for each further message, and they print in turn, each under a `===== ID =====` divider")
    which.add_argument("--new",     "-n", action="store_true",         help=f"instead, print every message `check` would list (so only this conversation's, if ${AGENT_ENV}, else ${CONVERSATION_ENV}, names it), oldest first, each under a `===== ID =====` divider; `no new mail` if there is none")
    read.add_argument("--all", "-A", action="store_true", help="with --new, list every message in the inbox, as `check --all` does")

    where = addresses.add_mutually_exclusive_group()
    where.add_argument("--microbox", "-b", type=Path, default=Path("."), metavar="DIR", help=f"look in the macrospace at or above this directory, the microspace whose mail is yours, or under its parent if there is no {MACROSPACE_DIR}/ at or above it (default: the current directory)")
    where.add_argument("--root",     "-r", type=Path,                    metavar="DIR", help="look in and under this directory instead, as `run -r DIR` would")

    whence = traffic.add_mutually_exclusive_group()
    whence.add_argument("--microbox", "-b", type=Path, default=Path("."), metavar="DIR", help="look in the macrospace at or above this directory, as `addresses` does (default: the current directory)")
    whence.add_argument("--root",     "-r", type=Path,                    metavar="DIR", help="look in and under this directory instead")
    traffic.add_argument("--since", "-s", type=_since, metavar="WHEN", help="count only the messages created since WHEN, a date or date and time (local time if it has no offset); the waiting threads and warnings are unaffected")
    traffic.add_argument("--all",   "-A", action="store_true", help="also list the threads whose newest message its recipient has archived (--json always lists every thread)")
    form = traffic.add_mutually_exclusive_group()
    form.add_argument("--json", action="store_true", help="write JSON instead of text, for fx-macroscope")
    form.add_argument("--dot",  action="store_true", help="write a Graphviz graph instead of text: agents as nodes, edges weighted by count, waiting edges dashed red")
    form.add_argument("--svg",  action="store_true", help="draw that graph as SVG with Graphviz's dot; if dot isn't installed, write the graph's DOT text instead, with a note on stderr")

    check.add_argument("--all", "-A", action="store_true", help=f"list every message in the inbox, whatever ${CONVERSATION_ENV} says")

    for parser in (check, read, addresses, traffic):
        parser.add_argument("--output", "-o", default=STDIO, metavar="FILE", help="write to this file, or - for stdout (default: stdout)")

    return ap


class _PrintSkill(Action):
    def __init__(self, option_strings: Sequence[str], dest: str, help: str | None = None) -> None:
        super().__init__(option_strings, dest, nargs=0, default=SUPPRESS, help=help)

    def __call__(self, parser: ArgumentParser, namespace: Namespace, values: object, option_string: str | None = None) -> None:
        sys.stdout.write(skill_text())
        parser.exit()


def skill_text() -> str:
    return shipped("skill", "SKILL.md")


@contextmanager
def _deadline() -> Iterator[None]:
    """
    From a harness (stdin not a terminal), a hang past MAIL_DEADLINE seconds dumps every stack to the log folder and exits 1.
    """

    if sys.stdin is not None and sys.stdin.isatty():
        yield
        return

    timer = threading.Timer(MAIL_DEADLINE, _expire)
    timer.daemon = True
    timer.start()

    try:
        yield

    finally:
        timer.cancel()


def _expire() -> None:
    """
    Records the hang, whatever that costs, then exits 1: a failure to record must never leave the process hung.
    """

    try:
        with suppress(Exception):
            _record()

    finally:
        os._exit(EXIT_FAILURE)


def _record() -> None:
    """
    Writes one block, a header then every thread's stack, to `mail-deadline.log` (to the real stderr if that can't be opened).
    """

    with tempfile.TemporaryFile("w+", encoding="utf-8") as scratch:
        faulthandler.dump_traceback(scratch, all_threads=True)
        scratch.seek(0)
        stacks = scratch.read()

    stamp = datetime.now().astimezone().isoformat(timespec="seconds")
    block = f"--- {stamp} pid {os.getpid()} deadline {MAIL_DEADLINE} s: {' '.join(sys.argv)}\n{stacks}\n".encode("utf-8", "replace")

    try:
        folder = logs_folder()
        folder.mkdir(parents=True, exist_ok=True)
        descriptor = os.open(folder / DEADLINE_LOG, os.O_WRONLY | os.O_APPEND | os.O_CREAT, 0o644)

    except OSError:
        descriptor = sys.__stderr__.fileno()  # type: ignore[union-attr]

    os.write(descriptor, block)


def _mail(action: Callable[[Mail, Namespace], None], args: Namespace) -> int:
    try:
        with _deadline():
            if args.command in ("keep", "archive", "send", "reply"):
                init_log(logging.INFO, agent=_conversation(), echo=False)

            action(Mail.from_root(_absolute(args.microbox), _conversation(), _coordinator(args), _locator(args)), args)

    except (MailError, ConfigError, ConvoError, OSError, UnicodeDecodeError) as error:
        return _failure(str(error))

    return 0


def _coordinator(args: Namespace) -> Address | None:
    """
    The macrospace's coordinator, whom a `send` or `reply` copies; if the settings can't be read, none, with a warning, so mail is never held for it.
    """

    if args.command not in ("send", "reply"):
        return None

    try:
        return SettingsSource.for_walk(_absolute(args.microbox)).load().coordinator

    except ConfigError as error:
        print(f"warning: not copying the coordinator, as the settings can't be read: {error}", file=sys.stderr)
        return None


def _locator(args: Namespace) -> Callable[[Address], Path | None]:
    """
    Finds the one microspace with an address, for the `to-agent` header; None when there is not exactly one.
    """

    def locate(code: Address) -> Path | None:
        try:
            return _microspace_with(_absolute(args.microbox), code)

        except (MailError, ConfigError):
            return None

    return locate


def _conversation() -> ConversationID | None:
    """
    The conversation these commands run for, which the harness names in the environment, as `FX_AGENTS_MICROAGENT_ID`, else the older `MICA_AGENT`, else the older `MICA_CONVERSATION`; None for a human at a shell.
    """

    for name in (AGENT_ENV, OLD_AGENT_ENV, CONVERSATION_ENV):
        if text := os.environ.get(name, "").strip():
            try:
                return conversation_id(text)

            except ConfigError as error:
                raise ConfigError(f"${name}: {error}") from None

    return None


def _send(mail: Mail, args: Namespace) -> None:
    code, name = args.address
    stamp      = None

    if name:
        code, stamp = _target_of(mail, code, name)

    else:
        _require_microspace(mail, code)

    if args.auto and args.urgent:
        raise MailError("--auto and --urgent can't go together: a message a harness wrote is never urgent")

    _posted(mail, mail.send(code, _input(args.input), cc=args.cc, to_conversation=stamp, urgent=args.urgent, auto=args.auto, low=args.low), args.urgent)


def _require_microspace(mail: Mail, code: Address) -> None:
    """
    An address no microspace has is refused at once: the mover could only hold the message, and it would sit unseen in the outbox. This microspace's own address is left to `send`.
    """

    if code == mail.address:
        return

    root, claimants = _claimants(mail.microbox.root, code)

    if not claimants:
        raise MailError(f"no microspace under {root} has the address {code!r}, so the mover could not deliver the message: `fx-macromail addresses` lists the addresses, and each one's conversations as CODE/NAME")


def _target_of(mail: Mail, code: Address, name: str) -> tuple[Address, ConversationID]:
    """
    The address code and stamp of the live conversation `name` means in the microspace with the address, which may be this one, or the one its alias forwards to; anything else is a MailError naming the conversation.
    """

    root = mail.microbox.root if code == mail.address else _microspace_with(mail.microbox.root, code)

    try:
        return mail.target_of(root, code, name)

    except ConvoError as error:
        raise MailError(f"cannot send to {code}/{name}: {error}") from error


def _claimants(here: Path, code: Address) -> tuple[Path, list[Path]]:
    root = _macrospace_of(here)
    return root, Addresses.from_root(root, _walk_settings(root), conversations=False).claimants(code)


def _microspace_with(here: Path, code: Address) -> Path:
    root, claimants = _claimants(here, code)

    if not claimants:
        raise MailError(f"no microspace under {root} has the address {code!r}, so its conversations can't be listed")

    if len(claimants) > 1:
        raise MailError(f"the address {code!r} is claimed by more than one microspace under {root}, so its conversations can't be listed")

    return claimants[0]


def _reply(mail: Mail, args: Namespace) -> None:
    written = None if args.input == STDIO else datetime.fromtimestamp(Path(args.input).stat().st_mtime, UTC)

    if args.address is not None:
        _require_microspace(mail, args.address)

    if mail.auto_of(args.message):
        print(f"warning: {args.message} was written by a harness, not an agent: its sender is a stopped agent, which will not read a reply until it resumes", file=sys.stderr)

    _posted(mail, mail.reply(args.message, _input(args.input), written=written, force=args.force, cc=args.cc, address=args.address, urgent=args.urgent, low=args.low), args.urgent)


def _posted(mail: Mail, id: MessageID, urgent: bool = False) -> None:
    """
    Prints the posted message's id, and on stderr who else it was copied to, and whether an urgent one went as normal mail.
    """

    print(id)

    if copied := mail.copied_to(id):
        print(f"note: copied to {', '.join(copied)}", file=sys.stderr)

    if urgent and not mail.is_urgent(id):
        print("urgent limit reached: sent as normal mail", file=sys.stderr)


def _check(mail: Mail, args: Namespace) -> None:
    inbox = mail.inbox(args.all)
    kept   = mail.kept_among([*inbox.listed, *inbox.no_reply])
    direct = "".join(f"{id}\n" for id in inbox.listed)
    apart  = "no reply needed:\n" + "".join(f"  {id}\n" for id in inbox.no_reply) if inbox.no_reply else ""
    _output(args.output, (direct + apart) or f"{inbox.none_line(mail.address)}\n")

    _inbox_notes(mail, inbox)

    if kept:
        print(f"note: [kept] {', '.join(kept)}: marked kept, to come back to; archive {'it' if len(kept) == 1 else 'them'} when done", file=sys.stderr)

    if waiting := mail.microbox.waiting(time.time()):
        print(f"note: {len(waiting)} of your messages {'has' if len(waiting) == 1 else 'have'} waited in the outbox for over a minute, so {'it is' if len(waiting) == 1 else 'they are'} not being delivered ({', '.join(path.name for path in waiting)}); `fx-macromail doctor` says why", file=sys.stderr)


def _inbox_notes(mail: Mail, inbox: Inbox) -> None:
    if note := inbox.note():
        print(f"note: {note}", file=sys.stderr)

    if mail.conversation is None and mail.shares_inbox():
        print(f"note: ${AGENT_ENV} is unset, so this lists every agent's mail: act on and archive only your own", file=sys.stderr)

    if urgent := mail.urgent_among(inbox.listed):
        print(f"note: [URGENT] {', '.join(urgent)}: read {'it' if len(urgent) == 1 else 'them'} now, before your next step", file=sys.stderr)

    if low := mail.low_among([*inbox.listed, *inbox.no_reply]):
        print(f"note: [low] {', '.join(low)}: nobody must act on {'it' if len(low) == 1 else 'them'} within minutes; {'it waits' if len(low) == 1 else 'they wait'} for the agent's next turn", file=sys.stderr)

    for kind in AUTO_KINDS:
        if ids := [id for id, auto in mail.auto_among(inbox.no_reply).items() if auto == kind]:
            print(f"note: [{kind}] {', '.join(ids)}: written by a harness, not an agent, so no reply is needed ({AUTO_KINDS[kind]})", file=sys.stderr)


def _marks(mail: Mail, ids: list[MessageID]) -> dict[MessageID, str]:
    urgent = mail.urgent_among(ids)
    autos  = mail.auto_among(ids)
    low    = mail.low_among(ids)
    kept   = mail.kept_among(ids)

    return {id: (' [URGENT]' if id in urgent else '') + (f' [{autos[id]}]' if id in autos else '') + (' [low]' if id in low else '') + (' [kept]' if id in kept else '') for id in ids}


def _read_new(mail: Mail, args: Namespace) -> None:
    inbox  = mail.inbox(args.all)
    ids    = sorted([*inbox.listed, *inbox.no_reply])
    marks  = _marks(mail, ids)
    _output(args.output, "".join(f"===== {id}{marks[id]} =====\n{mail.read(id).rstrip()}\n\n" for id in ids) or "no new mail\n")
    _inbox_notes(mail, inbox)

    if copies := [id for id in ids if mail.copy_of(id) is not None]:
        print(f"note: {', '.join(copies)} {'is a copy' if len(copies) == 1 else 'are copies'}, so no reply is needed", file=sys.stderr)


def _read(mail: Mail, args: Namespace) -> None:
    if args.new:
        return _read_new(mail, args)

    ids = args.messages

    if len(ids) > 1:
        return _read_several(mail, args, ids)

    id = ids[0]
    _output(args.output, mail.read(id))

    if mail.urgent_among([id]):
        print("note: [URGENT] this message is marked urgent: its sender wants it read now, before your next step", file=sys.stderr)

    if mail.low_among([id]):
        print("note: [low] nobody must act on this message within minutes", file=sys.stderr)

    if kind := mail.auto_of(id):
        print(f"note: [{kind}] this message was written by a harness, not an agent, so no reply is needed ({AUTO_KINDS.get(kind, 'a harness wrote it')})", file=sys.stderr)

    if (copy_of := mail.copy_of(id)) is not None:
        print(f"note: this is a copy of a message to {copy_of}, so no reply is needed; a reply goes to its sender unless given --address", file=sys.stderr)


def _read_several(mail: Mail, args: Namespace, ids: list[MessageID]) -> None:
    urgent = mail.urgent_among(ids)
    autos  = mail.auto_among(ids)
    marks  = _marks(mail, ids)
    _output(args.output, "".join(f"===== {id}{marks[id]} =====\n{mail.read(id).rstrip()}\n\n" for id in ids))

    if urgent:
        print(f"note: [URGENT] {', '.join(urgent)}: its sender wants it read now, before your next step", file=sys.stderr)

    for kind in AUTO_KINDS:
        if harness := [id for id, auto in autos.items() if auto == kind]:
            print(f"note: [{kind}] {', '.join(harness)}: written by a harness, not an agent, so no reply is needed ({AUTO_KINDS[kind]})", file=sys.stderr)

    if copies := [id for id in ids if mail.copy_of(id) is not None]:
        print(f"note: {', '.join(copies)} {'is a copy' if len(copies) == 1 else 'are copies'}, so no reply is needed", file=sys.stderr)


def _archive(mail: Mail, args: Namespace) -> None:
    if not args.force:
        for id in args.messages:
            _guard_archive(mail, id)

    for id in args.messages:
        print(f"archived {mail.archive(id).name}")


def _keep(mail: Mail, args: Namespace) -> None:
    for id in args.messages:
        try:
            owner = mail.other_owner(id) if mail.conversation is not None else None

        except ConvoError:
            owner = None

        if owner is not None:
            raise MailError(f"{id} is for {owner}, not this agent: leave it for it")

    for id in args.messages:
        mail.keep(id)
        print(f"kept {id}")


def _guard_archive(mail: Mail, id: MessageID) -> None:
    """
    Another conversation's message is refused to an agent that names itself, and warned of for a caller with no identity (a human, or a shell the harness gave none), so no one is stopped;
    if MICA can't say whose it is, it is archived with a warning.
    """

    try:
        owner = mail.other_owner(id)

    except ConvoError as error:
        print(f"warning: cannot tell whether {id} is for another conversation, so archiving it: {error}", file=sys.stderr)
        return

    if owner is None:
        return

    if mail.conversation is not None:
        raise MailError(f"{id} is for {owner}, not this agent: leave it for it (--force archives it anyway)")

    print(f"warning: {id} is for {owner}, and ${AGENT_ENV} is unset, so this cannot tell whether you are {owner}: archive only your own mail", file=sys.stderr)


def _addresses(args: Namespace) -> int:
    try:
        root = _absolute(args.root) if args.root is not None else _macrospace_of(existing_microbox(_absolute(args.microbox)).root)

    except MailError as error:
        return _failure(f"{error}, or give --root DIR to look under DIR")

    if not root.is_dir():
        return _failure(f"{root} is not a directory")

    found = Addresses.from_root(root, _walk_settings(root))

    for warning in found.warnings():
        print(f"warning: {warning}", file=sys.stderr)

    try:
        _output(args.output, found.to_text())

    except OSError as error:
        return _failure(str(error))

    return 0


def _traffic(args: Namespace) -> int:
    try:
        root = _absolute(args.root) if args.root is not None else _macrospace_of(existing_microbox(_absolute(args.microbox)).root)

    except MailError as error:
        return _failure(f"{error}, or give --root DIR to look under DIR")

    if not root.is_dir():
        return _failure(f"{root} is not a directory")

    traffic = Traffic.from_root(root, _walk_settings(root), since=args.since)

    try:
        _output(args.output, _traffic_text(traffic, args))

    except (OSError, TrafficError) as error:
        return _failure(str(error))

    return 0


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


def _since(text: str) -> datetime:
    try:
        moment = datetime.fromisoformat(text)

    except ValueError:
        raise ArgumentTypeError(f"not a date, or a date and time: {text!r}") from None

    return moment if moment.tzinfo else moment.astimezone()


def _macrospace_of(directory: Path) -> Path:
    if (root := macrospace_root(directory)) is not None:
        return root

    print(f"note: no {MACROSPACE_DIR}/ in or above {directory}, so looking under its parent instead: give --root DIR to look under DIR", file=sys.stderr)
    return directory.parent


def _walk_settings(root: Path) -> Settings:
    """
    The walk's exclude patterns, or the shipped ones if they can't be read (an agent's sandbox may not read the user's config).
    """

    try:
        return SettingsSource.for_walk(root).load()

    except ConfigError:
        return Settings.shipped()


def _recipient(args: Namespace) -> int:
    with _deadline():
        return _recipient_within(args)


def _recipient_within(args: Namespace) -> int:
    try:
        microbox = existing_microbox(_absolute(args.microbox))

        if args.set is not None:
            convo = microbox.nominate(args.set)
            print(f"recipient set to {convo.stamp}, nominated{_live_as(convo.id)}")

        elif args.clear:
            microbox.set_recipient(None)
            print("recipient cleared")

        elif args.follow is not None:
            _changed(microbox.follow(args.follow), f"recipient set to {key_of(args.follow)}, followed", _why_kept(microbox))

        elif args.release is not None:
            _changed(microbox.release(args.release), f"nomination of {args.release} released: it stays the recipient until the next follow", f"{args.release} is not the nominated recipient")

        elif (config := microbox.local_config).recipient:
            print(f"{key_of(config.recipient)} ({_standing(microbox, config)})")

    except (MailError, MicroboxError, OSError, ConfigError, ConvoError) as error:
        return _failure(str(error))

    return 0


def _changed(changed: bool, done: str, why_not: str) -> None:
    """
    A follow or release that changes nothing is no failure: it says so on stderr.
    """

    if changed:
        print(done)

    else:
        print(f"note: nothing changed: {why_not}", file=sys.stderr)


def _why_kept(microbox: Microbox) -> str:
    match microbox.conversations.matches(microbox.recipient):
        case [_, _, *_] as several: return f"the nominated stamp names more than one live conversation ({', '.join(several)}): archive or rename one"
        case _:                     return "a live conversation is nominated"


def _live_as(full: ConversationID) -> str:
    """
    The live conversation's directory name, when it says more than its stamp.
    """

    return "" if key_of(full) == full else f", live as {full}"


def _standing(microbox: Microbox, config: LocalConfig) -> str:
    """
    How the recipient stands, and the live conversation its stamp names; a stamp naming several says so loudly, as a nomination stays in force then.
    """

    standing = "nominated" if config.nominated else "followed"

    match microbox.conversations.matches(config.recipient), config.nominated:
        case [full], _:   return f"{standing}{_live_as(full)}"
        case [], True:    return "nominated, but archived or gone, so the next follow moves it"
        case [], False:   return "followed, but archived or gone"
        case several, _:  return f"{standing}, but WARNING: its stamp names more than one live conversation ({', '.join(several)}): archive or rename one"


def _input(name: str) -> str:
    return sys.stdin.read() if name == STDIO else Path(name).read_text(encoding="utf-8")


def _output(name: str, text: str) -> None:
    if name == STDIO:
        sys.stdout.write(text)

    else:
        Path(name).write_text(text, encoding="utf-8")


def _run(args: Namespace) -> int:
    root = _absolute(args.root)

    if not root.is_dir():
        return _failure(f"{root} is not a directory")

    init_log(parse_level(args.log_level))

    try:
        runner = Runner(LineWriter(sys.stdout), args.interval, root, SettingsSource.for_walk(root))

    except ConfigError as error:
        logging.getLogger("fx_macromail.run").error("the settings can't be used: %s", error)
        return _failure(str(error))

    return runner.run_once() if args.once else runner.run(sys.stdin.fileno())


def _doctor(args: Namespace) -> int:
    if args.root is not None:
        root     = _absolute(args.root)
        findings = [*examine_tree(SettingsSource.for_walk(root), root)]

    elif args.microbox is not None:
        directory = _absolute(args.microbox)
        findings  = [*examine_microbox(SettingsSource.for_walk(directory), directory)]

    else:
        findings = [*examine_settings(SettingsSource.for_walk(Path.cwd()))]

    for finding in findings:
        print(finding.to_line())

    return EXIT_FAILURE if any(finding.level is Level.ERROR for finding in findings) else 0


def _address_clash(directory: Path, address: Address, defaulted: bool) -> str | None:
    """
    Why the address can't be used, if another microspace in the directory's macrospace already has it: two microspaces with one address are both
    duplicate-address to the mover, so neither sends nor receives. Outside a macrospace there is nothing to check against.
    """

    if (root := macrospace_root(directory)) is None:
        return None

    if not (others := [path for path in Addresses.from_root(root, _walk_settings(root), conversations=False).claimants(address) if path.resolve() != directory]):
        return None

    default = " (the default, from the directory's name)" if defaulted else ""
    return f"the address {address}{default} is already used in the macrospace {root} by {', '.join(map(str, others))}: two microspaces with one address get no mail, so give another with --address"


def _heal() -> int:
    print("nothing to heal yet: run `fx-macromail doctor` to see what is wrong")
    return 0


def _init(args: Namespace) -> int:
    if args.microbox is None:
        print("nothing to set up: fx-macromail's settings come from the macrospace config, with defaults built in")
        print("hint: run `fx-macromail init --microbox DIR` to set up the mail of the microspace in DIR")
        return 0

    microbox = Microbox(args.microbox)
    address  = args.address or slugify(args.microbox.resolve().name)

    if clash := _address_clash(args.microbox.resolve(), address, defaulted=args.address is None):
        return _failure(clash)

    try:
        microbox.init(address)

    except ConfigError as error:
        # Only a default address can be invalid here: an explicit one was checked by _code.
        return _failure(f"{error}; the directory's name has no letters or digits, so give one with --address")

    except (MicroboxError, OSError) as error:
        return _failure(str(error))

    print(f"set up {microbox.directory} with the address {address}, in {microbox.config_path}")
    return 0


def _add_where(parser: ArgumentParser, verb: str) -> None:
    where = parser.add_mutually_exclusive_group()
    where.add_argument("--microbox", "-b", type=Path, metavar="DIR", help=f"{verb} the mail of the microspace in this directory too, and the settings of its macrospace")
    where.add_argument("--root",     "-r", type=Path, metavar="DIR", help=f"{verb} every microspace with mail `run -r DIR` would find too, and the settings of its macrospace")


def _absolute(path: Path) -> Path:
    # normpath drops `..` lexically; resolve() would also follow symlinks, changing the paths the user gave.
    return Path(os.path.normpath(path.expanduser().absolute()))


def _check_data() -> int:
    report = Report.of_here(Path.cwd())

    for finding in report.findings:
        print(finding.to_json())

    for path in report.unreadable:
        print(f"ERROR: {PROG}: cannot read {path}, so cannot check it", file=sys.stderr)

    return EXIT_CHECK_FAILED if report.unreadable else int(bool(report.findings))


def _refuse_stale_data(args: Namespace) -> int | None:
    """
    The exit code if the data this command reads (its microspace, or every one under its --root) is not in the format this version reads: nothing runs on it.
    The archive is left to `--check-data`: it is the big one, and the commands that read an archived message (`read`, `reply`, `traffic`) each handle an unreadable one themselves.
    What can't be looked at is not a finding here, so a sandboxed agent that can't read the user's config still works.
    """

    root, microbox = getattr(args, "root", None), getattr(args, "microbox", None)
    report         = (
        Report.of_tree(_absolute(root), archive=False) if root is not None else Report.of_microbox(_absolute(microbox or Path(".")), archive=False)
    )

    if not report.findings:
        return None

    for finding in report.findings:
        print(finding.to_json(), file=sys.stderr)

    return _failure(
        f"will not start: the files above are not in the format this version of {PROG} reads; fx-agents-install archives them when it installs a version, "
        "and fx-microscope's safe mode helps put the rest right"
    )


def _failure(message: str) -> int:
    print(f"ERROR: {PROG}: {message}", file=sys.stderr)
    return EXIT_FAILURE


def _target(text: str) -> tuple[Address, str | None]:
    """
    An address, as `send` takes it: a code, or a code, a slash and a conversation.
    """

    try:
        code, name = split_target(text)

    except ConvoError as error:
        raise ArgumentTypeError(str(error)) from None

    return _code(code), name


def _copy(text: str) -> str:
    """
    A `--cc`: a code, or `CODE/NAME` (resolved when the message is posted); the code is checked as `--address` checks it.
    """

    code, name = _target(text)
    return f"{code}/{name}" if name else code


def _code(text: str) -> Address:
    try:
        return code_address(text)

    except ConfigError as error:
        raise ArgumentTypeError(str(error)) from None


def _conversation_id(text: str) -> ConversationID:
    try:
        return conversation_id(text)

    except ConfigError as error:
        raise ArgumentTypeError(str(error)) from None


def _message(text: str) -> MessageID:
    try:
        return message_id(text)

    except MailError as error:
        raise ArgumentTypeError(str(error)) from None


def _seconds(text: str) -> Seconds:
    try:
        seconds = float(text)

    except ValueError:
        raise ArgumentTypeError(f"not a number: {text!r}") from None

    if not seconds > 0:
        raise ArgumentTypeError(f"must be more than 0: {text!r}")

    return seconds


if __name__ == "__main__":
    raise SystemExit(main())  # pragma: no cover
