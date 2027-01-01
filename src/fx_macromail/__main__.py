"""
The macromail command line: `init` a post office, `register` an address, `whoami`, `alias` and `addresses`; the mail commands join it item by item.
"""

import sys

from argparse        import SUPPRESS, Action, ArgumentParser, ArgumentTypeError, Namespace
from collections.abc import Sequence
from dataclasses     import dataclass
from pathlib         import Path
from typing          import Any

from ._version   import __version__
from .address    import AddressError, matches
from .config     import ConfigError, Settings
from .identity   import IDENTITY_NAME, Identity
from .log        import LEVELS, init as init_log, parse_level
from .mailbox    import MailboxError, alias, register
from .postoffice import CONFIG, PostOffice, PostOfficeError
from .templates  import shipped


PROG       = "macromail"
EXIT_OK    = 0
EXIT_FAIL  = 1
EXIT_USAGE = 2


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
    args = argument_parser().parse_args(argv)

    try:
        return run(args)

    except (CommandError, ConfigError, PostOfficeError, MailboxError, AddressError, OSError) as error:
        print(f"ERROR: {PROG}: {error}", file=sys.stderr)
        return EXIT_FAIL


def run(args: Namespace) -> int:
    identity = None if args.command == "register" else Identity.locate(args.identity, Path.cwd())
    context  = Context(identity, PostOffice.locate(args.post_office, identity))

    match args.command:
        case "init":      return _init(context, args)
        case "register":  return _register(context, args)
        case "whoami":    return _whoami(context, args)
        case "alias":     return _alias(context, args)
        case "addresses": return _addresses(context, args)

    raise AssertionError(args.command)  # pragma: no cover


def _init(context: Context, args: Namespace) -> int:
    office = context.post_office
    _start_log(args, None)

    for line in office.init():
        print(line, file=sys.stderr)

    office.settings()
    return EXIT_OK


def _register(context: Context, args: Namespace) -> int:
    office = context.post_office
    _start_log(args, office)

    path     = (args.identity or Path(IDENTITY_NAME)).absolute()
    identity = Identity(path, args.name, office.root if args.post_office is not None else None)
    mailbox  = register(office.mailboxes, args.name, identity)

    print(f"registered {mailbox.address}; identity file {path}")
    return EXIT_OK


def _whoami(context: Context, args: Namespace) -> int:
    caller = context.caller
    office = context.post_office
    _start_log(args, office)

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
    _start_log(args, office)

    made = alias(office.mailboxes, args.alias, office.mailbox(caller.address))
    print(f"registered {made.address} as an alias of {caller.address}")
    return EXIT_OK


def _addresses(context: Context, args: Namespace) -> int:
    office = context.post_office
    _start_log(args, office)

    for mailbox in office.all_mailboxes():
        if args.match is None or matches(mailbox.address, args.match):
            owner = mailbox.registration().alias_of
            print(mailbox.address if owner is None else f"{mailbox.address} -> {owner}")

    return EXIT_OK


def _start_log(args: Namespace, office: PostOffice | None) -> None:
    """
    Logs at `--log-level`, else the post office's `log-level`; `init`, before there is one, at the shipped one's.
    """

    if args.log_level is not None:
        level = args.log_level

    elif office is not None:
        level = office.settings().log_level

    else:
        level = Settings.from_text(shipped(CONFIG), Path("shipped", CONFIG)).log_level

    init_log(parse_level(level))


def argument_parser() -> ArgumentParser:
    parser = ArgumentParser(prog=PROG, description="Mail between agents, through a post office on this computer.", parents=[_common(None)])
    common = _common(SUPPRESS)
    parser.add_argument("--version", "-V", action="version", version=f"%(prog)s {__version__}")
    parser.add_argument("--skill",   action=_PrintSkill,     help="print the skill that teaches an AI agent to use macromail, then exit")

    commands = parser.add_subparsers(dest="command", required=True, metavar="COMMAND")
    commands.add_parser("init",      parents=[common], help="make the post office, or add the settings a new version needs to an existing one")
    commands.add_parser("whoami",    parents=[common], help="print your address, your identity file, and the post office in use")

    register_ = commands.add_parser("register", parents=[common], help="register an address and write the identity file naming it")
    register_.add_argument("name", metavar="NAME", help="the address, e.g. fx-agents/fx-isoscope/tech-lead")

    alias_ = commands.add_parser("alias", parents=[common], help="register another name for your own address")
    alias_.add_argument("alias", metavar="ALIAS", help="the other name")

    addresses = commands.add_parser("addresses", parents=[common], help="list every registered address, sorted; an alias with the address it stands for")
    addresses.add_argument("--match", metavar="PATTERN", help="only the addresses this shell-style pattern matches (* matches across / too)")

    return parser


def _common(default: str | None) -> ArgumentParser:
    """
    The options every command takes, before or after its name; after it they default to SUPPRESS, so they never hide one given before.
    """

    common = ArgumentParser(add_help=False)
    common.add_argument("--post-office", type=_absolute, default=default, metavar="DIR",  help="the post office to use (default: the identity file's, else postoffice/ under the XDG data folder's fx-macromail/)")
    common.add_argument("--identity",    type=_absolute, default=default, metavar="FILE", help=f"the identity file (default: the first {IDENTITY_NAME} found walking up from the current folder; for register, {IDENTITY_NAME} here)")
    common.add_argument("--log-level",   choices=list(LEVELS), default=default,           help="the least important line to log (default: the post office's log-level setting)")
    return common


def _absolute(text: str) -> Path:
    if not text:
        raise ArgumentTypeError("an empty path")

    return Path(text).absolute()


class _PrintSkill(Action):
    def __init__(self, option_strings: list[str], dest: str, **kwargs: Any) -> None:
        super().__init__(option_strings, dest, nargs=0, **kwargs)

    def __call__(self, parser: ArgumentParser, namespace: Namespace, values: Any, option_string: str | None = None) -> None:
        sys.stdout.write(shipped("skill", "SKILL.md"))
        parser.exit(EXIT_OK)


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())
