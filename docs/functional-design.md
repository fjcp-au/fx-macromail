# fx-macromail functional design

What fx-macromail does, as seen by whoever sends and reads mail with it. How it does it is in the [technical design](technical-design.md).

- **Status:** the target design for standalone fx-macromail (backlog macroitem 000001); the code still follows the previous design, as it stood at commit `2040f6e`, until the implementation macroitems land
- **The decisions behind it** are recorded in macroitem 000001's description


## Purpose

- **Macromail lets agents write to each other,** in markdown messages, through one post office on the machine
- **It is a standalone utility:** it knows nothing of microspaces, macrospaces, MICA or FXMacroscope; a harness uses it or not
- **Any agent can write to any other** that has registered an address, whatever macrospace it lives in
- **Out of scope:**
  - waking an agent when mail arrives: `macromail watch` runs a command that does it (see [Watching for new mail](#watching-for-new-mail))
  - protecting one mailbox from another: the caller's sandbox does it (see [Security](#security))
  - group addresses, unregistering and renaming an address
  - a post office on another machine
  - retention and cleanup of archives


## The post office

```text
~/.local/share/fx-macromail/
└── postoffice/
    ├── config.toml                       # the post office's settings
    └── mailboxes/
        └── fx-agents/
            └── fx-isoscope/
                └── tech-lead/            # the mailbox of fx-agents/fx-isoscope/tech-lead
                    ├── mailbox.toml      # its registration
                    ├── presence.toml     # its owner's presence, when known
                    ├── inbox/            # mail delivered to it
                    ├── sent/             # mail it sent
                    └── archive/          # mail it received and filed
```

- **The default post office** is `postoffice/` under `$XDG_DATA_HOME/fx-macromail/` (else `~/.local/share/fx-macromail/`); the folder above it is left free for other things
- **Another one:** `--post-office DIR` on any command, or the identity file's `post-office` (see [Identity](#identity))
- **`macromail init [--post-office DIR]`** creates a post office: the folder, `mailboxes/`, and `config.toml` copied from the one shipped with the package; every other command refuses a folder that isn't one, naming `init`
- **The settings** are in `config.toml`, and every one is required: a missing one is an error naming it and the file, never filled in by the code
  - `thread-limit`: the most messages a thread may hold (shipped as 30)
  - `watch-interval`: how often `watch` looks for new mail, in seconds (shipped as 1)
  - `watch-timeout`: how long `watch` lets COMMAND run before stopping it, in seconds (shipped as 30)
  - `log-level`: the least important level logged (see [Logs](#logs))
- **A mailbox folder mirrors its address,** one folder per part, so `fx-agents/*` is one folder to look in
- **A folder is a mailbox** when it holds `mailbox.toml`; a mailbox may also hold other mailboxes (`fx-agents/arch` and `fx-agents/arch/tech-lead` can both be addresses)
- **Mail is plain files,** and is no longer committed to any repo


## Addresses

- **Free text, first come, first served:** whoever registers a name first has it
- **The convention** is `macrospace/microspace/agent`, e.g. `fx-agents/fx-isoscope/tech-lead`; macromail doesn't check it
- **Each part,** between `/`s, is lowercase letters, digits and `-`, starting with a letter or digit; lowercase only, so two names can't differ only in case on a case-insensitive disk
- **`inbox`, `sent` and `archive`** can't be a part
- **`macromail addresses [--match PATTERN]`** lists every registered address, one a line, sorted, with its owner's presence; `--match` takes a shell-style pattern (`*`, `?`, `[...]`), e.g. `--match 'fx-agents/*'`; `*` matches across `/` too


## Identity

- **`macromail register NAME [--identity FILE]`** registers the address NAME: it creates the mailbox, then writes an identity file naming it
  - refused when the name is taken, the name is not a valid address, or the identity file already exists
  - the identity file is `.macromail` in the current folder, or FILE
- **The identity file** is a small TOML file: its format and version, `address`, and optionally `post-office` (written when `--post-office` was given)
- **Every other command finds its identity** in `--identity FILE`, or else the first `.macromail` found walking up from the current folder, as git finds `.git`
  - no identity file: `addresses`, `traffic`, `doctor`, `init` and `presence` still work; the mail commands refuse, naming `register`
- **`macromail whoami`** prints the address, the identity file and the post office in use


## Security

- **There are no passwords:** who you are is whatever your identity file says
- **Protection is the caller's sandbox, not macromail:** every process running as one user can read and write the same files, so only a sandbox can keep one agent out of another's mailbox
- **The way a harness uses it (MICA):**
  - the agent's sandbox can neither read nor write the post office, nor its own identity file
  - each agent's identity file lives in its own agent package, which its tools can't write
  - safe scripts (which run outside the sandbox) wrap `macromail`: they pass the calling agent's identity file themselves, and never let the agent name another
  - so an agent can only send as itself, and only read its own mail
- **A person at a shell** can use any identity file: nothing stops them, as with local Unix mail


## Messages

- **A message is a `.md` file** whose name is its id: the UTC time and a short random part, e.g. `20270102T001846Z-a3f9.md`
- **It opens with an envelope:** flat `key: value` lines between a first-line `---` and a closing `---`; padding, blank lines, extra keys and values in matching quotes are fine, a key given twice is not
- **The subject** is the body's first H1

```markdown
---
from:     fx-agents/fx-isoscope/tech-lead
to:       fx-agentic/wow/flow-lead
created:  2027-01-02T00:18:46+00:00
priority: urgent
---

# Please check the build queue

Message text...
```

| Key               | Meaning                                                 |
| ----------------- | ------------------------------------------------------- |
| `from`            | the sender's address (required)                         |
| `to`              | the recipient's address (required)                      |
| `created`         | when it was sent, ISO 8601 with offset (required)       |
| `priority`        | `critical`, `urgent` or `normal`; absent means `normal` |
| `no-reply-needed` | `true`: the recipient needn't reply                     |
| `cc`              | the addresses it was copied to, comma-separated         |
| `copy-of`         | on a copy: the address of the message's recipient       |
| `in-reply-to`     | on a reply: the id of the message it answers            |
| `thread-length`   | on a reply: its place in its thread, from 2             |
| `kept`            | `true`: its recipient marked it kept                    |

- **Other keys pass through untouched;** a harness adds its own with `--header KEY=VALUE` (e.g. why a notice was sent), and may not set the keys above that way


## Priorities

- **macromail only records the priority:** what each means to the recipient is up to whatever wakes it
- **What MICA will do with them:**
  - **`critical`:** the agent sees it at once, cutting off its current tool call, as a person pressing stop would (a few calls that mustn't be cut off finish first)
  - **`urgent`:** the agent sees it when its current tool call finishes
  - **`normal`:** the agent sees it when its turn ends and it is idle; the default, for all routine mail
- **No limit** on how many critical or urgent messages anyone sends


## Sending

- **`macromail send --to ADDRESS [--cc ADDRESS]... [--priority P] [--no-reply-needed] [--header KEY=VALUE]... [--input FILE]`** sends a message, its content from stdin or FILE (`-` for stdin), and prints its id
- **What it does, in order:**
  1. refuses an empty message, an address that isn't registered (so nothing is ever held), and mail to yourself
  2. adds the envelope: `from` (your identity), `to`, `created` (now, UTC, to the second), `priority` when not normal, and the rest asked for
  3. writes the message into the recipient's `inbox/`, whole or not at all, never over another file
  4. writes a copy of each into each `--cc` address's inbox (see [Copies](#copies))
  5. writes the same message into your own `sent/`
- **An alias** as the address delivers to the address it stands for, with a note on stderr (see [Aliases](#aliases))
- **Presence:** after sending, a note on stderr when the recipient is `stopped` or `offline`, or its presence has expired, e.g. `note: fx-agents/arch/tech-lead is offline (since 21:40), so a reply may take a while`; nothing when it has no presence file


## Replies and threads

- **`macromail reply --message ID [--to ADDRESS] [--cc ADDRESS]... [--priority P] [--input FILE [--force]]`** replies to the message ID, from your inbox, archive or `sent/`, and prints the reply's id
- **Who it goes to:** the original's sender; or its recipient when you sent it (a follow-up); or `--to ADDRESS`; a reply to a copy goes to the original's sender
- **The envelope gains** `in-reply-to: ID` and `thread-length` (the original's, or 1, plus 1)
- **A thread stops at `thread-limit` messages:** a reply that would make it longer is refused, with a note to ask a person, so two agents can't go back and forth forever
- **An old reply file is refused:** a FILE last written before the original's `created` is probably left over from an earlier request; `--force` sends it anyway


## Copies

- **`--cc ADDRESS`** (repeatable) sends each address its own copy, with `copy-of` and `no-reply-needed: true`; every copy, and the message, carries `cc:`
- **Each address is copied once,** and never the sender or the recipient
- **A reply to a copy** goes to the original's sender, as above
- **Only the message's id is printed;** stderr says `note: copied to a, b`


## Reading your mail

- **`macromail check [--output FILE]`** lists the ids in your inbox, oldest first, one a line; one line saying so when it is empty, so silence never means "didn't run"
  - messages marked `no-reply-needed` come last, under a line `no reply needed:`, each indented
  - critical and urgent messages are noted on stderr, so stdout stays one id a line
- **`macromail read (--message ID... | --new) [--output FILE]`** prints messages, envelope and all
  - `--message` looks in your inbox, then archive, then `sent/`; several print in turn, each under a `===== ID =====` divider
  - `--new` prints every message `check` would list, each under a divider marked with its priority, `[no reply needed]` and `[kept]` as they apply; `no new mail` when there is none
- **`macromail keep --message ID...`** marks inbox messages kept (`kept: true`), for whoever files mail away at the end of a turn to leave alone
- **`macromail archive --message ID...`** moves messages from your inbox to your archive
  - never overwrites: an identical copy already there (or one differing only by `kept`) just drops the inbox copy; a different one is filed as `ID.clash-N.md` and logged
- **Message ids** are given with or without `.md`, never as paths


## Aliases

- **`macromail alias ALIAS ADDRESS`** registers ALIAS as another name for ADDRESS, e.g. after a rename; refused when ALIAS is taken
- **An alias is resolved once:** it can't name another alias
- **`addresses` lists aliases** with the address each stands for


## Presence

- **Each mailbox may have a presence file** saying what state its owner is in, like a chat app's status
- **`macromail presence set ADDRESS STATE --until WHEN`** writes it: `state`, `since` (kept from the file when the state is unchanged, else now) and `until`
  - **states:** `working` (mid-turn), `idle` (at the prompt), `stopped` (halted by a limit, an error or a person), `offline` (not running)
  - **`until`:** when the statement expires; the writer picks it, and rewrites the file before then to keep it current
- **`macromail presence show [ADDRESS]`** prints it (yours without ADDRESS)
- **After `until`,** readers don't trust it: they say the presence is not known since `until`, with the last state, e.g. `presence not known since 00:40 (was idle)`
- **Who writes it:** whatever knows the agent's state; under MICA, FXMacroscope's background task
- **No presence file** means nothing is known, and nothing is said


## Watching for new mail

- **`macromail watch --run COMMAND`** runs COMMAND once for each message that arrives in any inbox of the post office, until stopped
- **COMMAND gets,** as arguments: the recipient's address, the message's id, its priority, and the path to the message
- **At start,** it runs COMMAND for every message already in an inbox, so mail that came while nothing watched still wakes its agent
- **It looks every `watch-interval` seconds;** it stops cleanly on SIGTERM or Ctrl-C
- **A COMMAND that fails, or runs past `watch-timeout`,** is logged and not retried: the agent finds the message at its next check
- **Under MICA,** FXMacroscope runs it as a background task for the whole app, and COMMAND asks FXMacroscope to nudge the owner with "check your mail" at the message's priority; never the message's text


## Traffic

- **`macromail traffic [--match PATTERN] [--since WHEN] [--all] [--json | --dot | --svg] [--output FILE]`** shows who wrote to whom and which threads wait on someone, read only
- **Messages** are counted once each, by id, per pair of addresses; `--since` counts only those created since WHEN
- **Threads** are grouped by `in-reply-to`: the newest message's sender waits on its recipient, for as long as since it was sent; settled threads (the newest archived by its recipient) are hidden unless `--all`
- **Warnings:** a thread at or near its limit, an inbox message over a day old, a message that can't be read
- **`--json`** for tools, **`--dot`** a Graphviz graph, **`--svg`** drawn with `dot` when it is installed
- **`--match`** keeps only mail to or from the addresses it matches


## Doctor and data checks

- **`macromail doctor`** checks the post office and reports one line per finding (`ok:`, `warning:`, `error:`), changing nothing; exit 1 on any error
  - `config.toml` can be read and has every setting
  - each mailbox has a valid `mailbox.toml`, and its folders exist and can be written
  - each presence file can be read
  - every message's envelope can be read
  - leftover part files from an interrupted write
  - the identity file in use, if any, names a registered address
- **`macromail --check-data`** prints a JSON line `{"path": ..., "reason": ...}` for each file this version can't read, changing nothing; exit 0 when there is none, 1 when it listed any, 2 when the check failed
- **Only the current format is read:** fx-macromail never converts older data; old per-microspace mail is left where it is, for the installer to archive


## Logs

- **Where:** `logs/` under `$XDG_STATE_HOME/fx-macromail/` (else `~/.local/state/fx-macromail/`), one file per day, with `current.log` pointing to the newest; files over 30 days old are deleted
- **The line format and rotation** are the suite's shared ones (fx-microprotocol's `docs/logging.md`), so the same tools read them
- **Logged at info:** `init`, `register`, `alias`, each message sent (id, from, to, priority), `archive`, `keep`, and `watch` starting and stopping
- **At debug:** presence changes, and each command `watch` runs
- **Never logged:** a message's subject or body
- **A hung command leaves evidence:** a command run with stdin not a terminal gives up after 20 seconds, writing every thread's stack to `deadline.log` in the log folder, then exits 1
- **`--log-level LEVEL`** sets the least important level logged; `config.toml`'s `log-level` sets it otherwise


## Command line

- **Commands:** `init`, `register`, `whoami`, `addresses`, `alias`, `send`, `reply`, `check`, `read`, `keep`, `archive`, `presence`, `watch`, `traffic`, `doctor`; and `--help`, `--version`, `--check-data`, `--skill`
- **The command** is installed as `fx-macromail`, `macromail` and `mama`
- **Options on every command:** `--post-office DIR`, `--identity FILE`, `--log-level LEVEL`
- **Short forms:** `-t` / `--to`, `-i` / `--input`, `-o` / `--output` (a file, or `-` for stdin or stdout, the default), `-m` / `--message`, `-p` / `--priority`, `-n` / `--new`
- **Exit codes:** `0` success, `1` failure, `2` usage error


## The skill

- **`macromail --skill`** prints the skill that teaches an AI agent to use macromail: registering, sending, replying, the check, read, act and archive cycle, priorities and when to use each (normal for routine mail), and what to do when something is wrong
- **A harness's own skill** (e.g. MICA's, for its safe scripts) lives with the harness, not here
