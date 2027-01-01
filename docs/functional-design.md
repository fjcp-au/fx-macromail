# fx-macromail functional design

What fx-macromail does, as seen by whoever sends and reads mail with it.

- **How it does it** is in the [technical design](technical-design.md)

- **Status:** the design of standalone fx-macromail (backlog macroitem 000001), which the code follows
- **The previous design,** tied to MICA's microspaces, is in git history up to commit `2040f6e`
- **The decisions behind it** are recorded in macroitem 000001's description


## Purpose

- **Macromail lets agents write to each other,** in markdown messages, through one post office on the machine
- **It is a standalone utility:** it knows nothing of microspaces, macrospaces, MICA or FXMacroscope
- **Any agent can write to any other** that has registered an address, whatever macrospace it lives in
- **How MICA uses it** is in one place: [Using it from MICA](#using-it-from-mica)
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

- **Which post office,** first match wins:
  1. `--post-office DIR` on the command line
  2. the identity file's `post-office` (see [Identity](#identity))
  3. the default: `postoffice/` under `$XDG_DATA_HOME/fx-macromail/` (else `~/.local/share/fx-macromail/`)
- **The folder above the default** is left free for other things
- **`macromail init [--post-office DIR]`** creates a post office: the folder, `mailboxes/`, and `config.toml` copied from the one shipped with the package
  - it makes the user's config too, when there is none (see [Settings](#settings))
  - every other command refuses a folder that isn't a post office, naming `init`
  - the installer runs `init` for the default post office
- **A mailbox folder mirrors its address,** one folder per part, so `fx-agents/*` is one folder to look in
- **A folder is a mailbox** when it holds `mailbox.toml`
- **A mailbox may hold other mailboxes:** `fx-agents/arch` and `fx-agents/arch/tech-lead` can both be addresses
- **Mail is plain files,** and is no longer committed to any repo


## Settings

- **Two files:**
  - the post office's `config.toml`, for how its mail moves
  - the user's `config.toml`, in `$XDG_CONFIG_HOME/fx-macromail/` (else `~/.config/fx-macromail/`), for the log: there is one log folder per user, whatever post office a command uses
- **Every setting is required,** unless the table says optional
- **A missing one is an error** naming it and the file, never filled in by the code
  - so a new version that adds a setting stops until it is added; the error and `doctor` name it, and `init` adds it
- **No user config is an error** naming `init`, which makes it from the shipped copy
- **`init` reads its own settings** from the shipped files it copies

The post office's:

| Setting          | Meaning                                                            | Shipped as |
| ---------------- | ------------------------------------------------------------------ | ---------- |
| `thread-limit`   | the most messages a thread may hold                                | 30         |
| `watch-interval` | how often `watch` looks for new mail, in seconds                   | 1          |
| `watch-timeout`  | how long `watch` lets COMMAND run before stopping it, in seconds   | 30         |
| `deadline`       | how long a one-shot command may run before it gives up, in seconds | 20         |

The user's:

| Setting          | Meaning                                                                               | Shipped as |
| ---------------- | ------------------------------------------------------------------------------------- | ---------- |
| `log-level`      | the least important level logged                                                      | `info`     |
| `log-keep-days`  | how many days of log files are kept                                                   | 30         |
| `log-keep-since` | optional: a date-time with offset; log files from then on are kept whatever their age | left out   |


## Addresses

- **Free text, first come, first served:** whoever registers a name first has it
- **The convention** is `macrospace/microspace/agent`, e.g. `fx-agents/fx-isoscope/tech-lead`
- **macromail doesn't check the convention**
- **Each part,** between `/`s, is lowercase letters, digits and `-`, starting with a letter or digit
- **Lowercase only,** so two names can't differ only in case on a case-insensitive disk
- **`inbox`, `sent` and `archive`** can't be a part
- **`macromail addresses [--match PATTERN]`** lists every registered address, one a line, sorted, with its owner's presence
- **`--match`** takes a shell-style pattern (`*`, `?`, `[...]`), e.g. `--match 'fx-agents/*'`
  - `*` matches across `/` too


## Identity

- **`macromail register NAME [--identity FILE]`** registers the address NAME and writes an identity file naming it
  - the identity file is `.macromail` in the current folder, or FILE
  - refused when the name is not a valid address, the name is taken, or the identity file already exists or can't be written
  - it checks the identity file first, then claims the mailbox, so a failed register doesn't leave a name taken with no identity to use it
  - when two register one name at once, exactly one wins
- **A name registered by mistake** stays taken: a person moves its mailbox folder out of `mailboxes/` by hand
- **The identity file** is a small TOML file: its format and version, `address`, and optionally `post-office` (written when `--post-office` was given)
- **Every other command finds its identity** in `--identity FILE`, or else the first `.macromail` found walking up from the current folder, as git finds `.git`
- **With no identity file,** `init`, `addresses`, `presence`, `traffic` and `doctor` still work; the other commands refuse, naming `register`
- **`macromail whoami`** prints the address, the identity file, and the post office in use and where it came from


## Security

- **There are no passwords:** who you are is whatever your identity file says
- **Protection is the caller's sandbox, not macromail:** every process running as one user can read and write the same files
- **So only a sandbox can keep one agent out of another's mailbox,** or stop it setting another's presence
- **A person at a shell** can use any identity file: nothing stops them, as with local Unix mail


## Messages

- **A message is a `.md` file** whose name is its id: the UTC time and a short random part, e.g. `20270102T001846Z-a3f9.md`
- **The time in its id** is the moment in its `created`
- **It opens with an envelope:** flat `key: value` lines between a first-line `---` and a closing `---`
  - padding, blank lines, extra keys, and values in matching quotes are fine
  - a key given twice is not
- **The subject** is the body's first H1, or `(no subject)` when it has none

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

- **Other keys pass through untouched**
- **A harness adds its own** with `--header KEY=VALUE` (e.g. why a notice was sent)
  - KEY is lowercase letters, digits and `-`, and not one of the keys above
  - VALUE is one line, not wrapped in matching quotes (they would be lost when read back)


## Priorities

- **macromail only records the priority:** what each means to the recipient is up to whatever wakes it
- **`normal`** is the default, for all routine mail
- **No limit** on how many critical or urgent messages anyone sends
- **What MICA does with each** is in [Using it from MICA](#using-it-from-mica)


## Sending

- **`macromail send --to ADDRESS [options]`** sends a message and prints its id
- **Its options,** shared with `reply`:
  - `--cc ADDRESS`, repeatable (see [Copies](#copies))
  - `--priority P`
  - `--no-reply-needed`
  - `--header KEY=VALUE`, repeatable
  - `--input FILE`: the content, from FILE, or stdin when absent or `-`
- **What it does, in order:**
  1. checks everything before writing anything: the content is not empty, and every address (to and each cc, aliases resolved) is registered and is not yours
  2. adds the envelope: `from` (your identity), `to`, `created` (now, UTC, to the second), `priority` when not normal, and the rest asked for
  3. writes the message into the recipient's `inbox/`, whole or not at all, never over another file
  4. writes a copy into each `--cc` address's inbox
  5. writes the message into your own `sent/`
- **One id is used for the message and all its copies**
- **If a write fails after the first:** it still writes `sent/`, says on stderr which deliveries were made and which weren't, and exits 1
  - so you resend only to those that weren't, and nobody gets it twice
- **An alias** as the address delivers to the address it stands for, with a note on stderr (see [Aliases](#aliases))
- **A presence note** on stderr after sending, when the recipient is `stopped` or `offline`, or its presence has expired
  - e.g. `note: fx-agents/arch/tech-lead is offline (since 21:40), so a reply may take a while`
  - times are local
  - nothing when it has no presence file


## Replies and threads

- **`macromail reply --message ID [--to ADDRESS] [options] [--force]`** replies to the message ID and prints the reply's id
  - it takes the same options as `send`
  - ID is looked for in your inbox, then archive, then `sent/`
- **Who it goes to:** the original's sender; or its recipient when you sent it (a follow-up); or `--to ADDRESS`
- **A reply to a copy:** see [Copies](#copies)
- **The envelope gains** `in-reply-to: ID` and `thread-length` (the original's, or 1, plus 1)
- **A thread stops at `thread-limit` messages:** a reply that would make it longer is refused, with a note to ask a person
  - so two agents can't go back and forth forever
- **An old reply file is refused:** an `--input` FILE last written before the original's `created` is probably left over from an earlier request
  - `--force` sends it anyway


## Copies

- **`--cc ADDRESS`** (repeatable) sends each address its own copy, with `copy-of` and `no-reply-needed: true`
- **Every copy, and the message,** carries `cc:`
- **Each address is copied once,** and never the recipient
- **Your own address in `--cc`** is refused, as in Sending
- **A reply to a copy** goes to the original's sender
- **Only the message's id is printed:** stderr says `note: copied to a, b`


## Reading your mail

- **`macromail check [--output FILE]`** lists the ids in your inbox, oldest first, one a line
  - one line saying so when it is empty, so silence never means "didn't run"
  - messages marked `no-reply-needed` come last, under a line `no reply needed:`, each indented
  - critical and urgent messages are noted on stderr, so stdout stays one id a line
- **`macromail read (--message ID... | --new) [--output FILE]`** prints messages, envelope and all
  - `--message` looks in your inbox, then archive, then `sent/`
  - several messages print in turn, each under a `===== ID =====` divider
  - `--new` prints every message `check` would list
  - its dividers are marked with the priority, `[no reply needed]` and `[kept]` as they apply
  - `no new mail` when there is none
- **`macromail keep --message ID...`** marks inbox messages kept (`kept: true`)
  - whoever files mail away at the end of a turn leaves kept mail alone
- **`macromail archive --message ID...`** moves messages from your inbox to your archive
  - it never overwrites: an identical copy already there (or one differing only by `kept`) just drops the inbox copy
  - a different one is filed as `ID.clash-N.md` and logged
- **Message ids** are given with or without `.md`, never as paths


## Aliases

- **`macromail alias ALIAS`** registers ALIAS as another name for your own address
  - refused when ALIAS is taken or not a valid address
  - a later `register` of ALIAS is refused, as for any taken name
- **Retiring an old name for a new one:** a person moves the old mailbox folder out of `mailboxes/`, keeping its mail, then the new owner runs `alias OLD`
  - only an address with no mailboxes under it can be retired this way
- **An alias is resolved once:** it can't name another alias
- **`addresses` lists aliases** with the address each stands for


## Presence

- **Each mailbox may have a presence file** saying what state its owner is in, like a chat app's status
- **`macromail presence set ADDRESS STATE --until WHEN`** writes it: `state`, `since` and `until`
  - ADDRESS must be registered; an alias resolves to its address
  - `--until` is required
  - `since` is kept from the old file when the state is unchanged and it hasn't expired, else now
- **The states:**
  - `working`: mid-turn
  - `idle`: at the prompt
  - `stopped`: halted by a limit, an error or a person
  - `offline`: not running
- **`until`** is when the statement expires
  - the writer picks it, and rewrites the file before then to keep it current
- **`macromail presence show [ADDRESS]`** prints it (yours without ADDRESS)
- **After `until`,** readers don't trust it: they say the presence is not known since `until`, with the last state
  - e.g. `presence not known since 00:40 (was idle)`, in local time
- **Who writes it:** whatever knows the agent's state
- **No presence file** means nothing is known, and nothing is said


## Watching for new mail

- **`macromail watch --run COMMAND`** runs COMMAND once for each message that arrives in any inbox of the post office, until stopped
- **COMMAND gets,** as arguments: the recipient's address, the message's id, its priority, and the path to the message
- **Once per message:** a burst of mail means many runs; whatever COMMAND tells can merge them
- **At start,** it runs COMMAND for every message already in an inbox and not kept
  - so mail that came while nothing watched still wakes its agent
  - kept mail doesn't wake anyone again at each restart
- **It looks every `watch-interval` seconds,** and stops cleanly on SIGTERM or Ctrl-C
- **A COMMAND that fails, or runs past `watch-timeout`,** is stopped, logged and not retried
  - the agent finds the message at its next check


## Traffic

- **`macromail traffic [--match PATTERN] [--since WHEN] [--all] [--json | --dot | --svg] [--output FILE]`** shows who wrote to whom and which threads wait on someone, read only
- **Messages** are counted once each, by id, per pair of addresses
- **`--since`** counts only those created since WHEN
- **Threads** are grouped by `in-reply-to`: the newest message's sender waits on its recipient, for as long as since it was sent
- **Settled threads** wait on nobody, and are hidden unless `--all`:
  - the newest message is marked `no-reply-needed`
  - its recipient has archived it
  - its recipient has no mailbox now
- **Warnings:** a thread at or near its limit (within 2 of it), an inbox message over a day old, a message that can't be read
- **`--json`** for tools, **`--dot`** a Graphviz graph, **`--svg`** drawn with `dot` when it is installed
- **`--match`** keeps only mail to or from the addresses it matches


## Times

- **WHEN** (`presence set --until`, `traffic --since`) is an ISO 8601 date-time with offset, or a duration such as `90s`, `10m` or `2h`
- **A duration** counts forward from now for `--until`, and back from now for `--since`
- **Times shown to people** are local; times in files are ISO 8601 with offset


## Doctor and data checks

- **`macromail doctor`** checks the post office and reports one line per finding (`ok:`, `warning:`, `error:`), changing nothing; exit 1 on any error
- **What it checks:**
  - the user's `config.toml` and the post office's can be read and have every setting
  - each mailbox has a valid `mailbox.toml`, and its folders exist and can be listed and written
  - each alias points to a registered address that is not an alias itself
  - no folder in `mailboxes/` is a stray: neither a mailbox nor on the way to one, and no part is reserved
  - no folder in `mailboxes/` is a symbolic link, nor any `mailbox.toml`
  - each presence file is in the current format (an error, since the mail commands refuse to start on one that isn't)
  - each presence file can be opened (a warning, since the command itself deals with it)
  - every message's envelope can be read
  - leftover part files from an interrupted write
  - the identity file in use, if any, names a registered address
- **`macromail --check-data`** prints a JSON line `{"path": ..., "reason": ...}` for each file of the post office, or the user's `config.toml`, this version can't read, changing nothing
  - exit 0 when there is none, 1 when it listed any, 2 when the check failed
- **Neither stops at a bad identity file or bad settings:** those are what they report
- **The mail commands refuse to start** when the caller's mailbox holds a file in another format, listing it as `--check-data` does
- **Only the current format is read:** fx-macromail never converts older data
- **Old per-microspace mail** (`.microspace/mail/`) is outside the post office: the fx-agents installer finds and archives it itself


## Logs

- **Where:** `logs/` under `$XDG_STATE_HOME/fx-macromail/` (else `~/.local/state/fx-macromail/`)
- **Files:** one per day, with `current.log` pointing to the newest
- **Old files are deleted** once older than `log-keep-days`, unless their day ends after `log-keep-since`
- **The line format and rotation** are macromail's own: see the technical design's [Logging](technical-design.md#logging)
- **Logged at info:** `init`, `register`, `alias`, each message sent (id, from, to, priority), `archive`, `keep`, and `watch` starting and stopping
- **At debug:** presence changes, and each command `watch` runs
- **Never logged:** a message's subject or body
- **Only `watch` echoes its log to stderr:** a one-shot command keeps stderr for its errors and notes
- **A hung command leaves evidence:** a one-shot command run with stdin not a terminal gives up after `deadline` seconds
  - it writes every thread's stack to `deadline.log` in the log folder, then exits 1
  - `watch` runs for good, so it has no deadline
- **`--log-level LEVEL`** overrides the `log-level` setting


## Command line

- **Commands:** `init`, `register`, `whoami`, `addresses`, `alias`, `send`, `reply`, `check`, `read`, `keep`, `archive`, `presence`, `watch`, `traffic`, `doctor`; and `--help`, `--version`, `--check-data`, `--skill`
- **The command** is installed as `fx-macromail`, `macromail` and `mama`
- **Options on every command:** `--post-office DIR`, `--identity FILE`, `--log-level LEVEL`
- **Short forms:** `-t` / `--to`, `-i` / `--input`, `-o` / `--output` (a file, or `-` for stdout, the default), `-m` / `--message`, `-p` / `--priority`, `-n` / `--new`
- **Exit codes:** `0` success, `1` failure, `2` usage error


## The skill

- **Two skills, as macrolog has:**
  - **the microskill,** `fx-macromail-microskill`, is what an agent installs: a stub that says to run `macromail --skill`
  - **the macroskill,** `fx-macromail-macroskill`, is the full skill, shipped inside the package so it always matches the installed version
- **`macromail --skill`** prints the macroskill
- **It covers:** registering, sending, replying, the check, read, act and archive cycle, priorities and when to use each (normal for routine mail), and what to do when something is wrong
- **A harness's own skill** (e.g. MICA's, for its safe scripts) lives with the harness, not here


## Using it from MICA

- **Identity:**
  - each agent's identity file lives in its own agent package, which its tools can't write
  - the agent's sandbox can neither read nor write the post office, nor its own identity file
  - safe scripts (which run outside the sandbox) wrap `macromail`: they pass the calling agent's identity file themselves, and never let the agent name another
  - the wrappers never pass on a path the agent chose, nor `--post-office` or `--identity`
  - content goes in on stdin, read by the wrapper from a file inside the agent's sandbox, and output comes back on stdout
  - so an agent can only send as itself, and only read its own mail
- **Waking:** FXMacroscope runs `watch` as a background task for the whole app
  - its COMMAND asks FXMacroscope to nudge the owner with "check your mail" at the message's priority, never with the message's text
- **Priorities:**
  - `critical`: the agent sees it at once, cutting off its current tool call, as a person pressing stop would (a few calls that mustn't be cut off finish first)
  - `urgent`: the agent sees it when its current tool call finishes
  - `normal`: the agent sees it when its turn ends and it is idle
- **Presence:** FXMacroscope's background task writes each agent's presence
