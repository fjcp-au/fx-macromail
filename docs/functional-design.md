# fx-macromail functional design

What fx-macromail does, as seen by the agents that send mail and by fx-macroscope (macs), which runs it. How it does it is in the [technical design](technical-design.md).


## Purpose

- **Macromail** lets the agents in a macrospace's microspaces write to each other: an agent drops a markdown message in its outbox, and it turns up in the recipient's inbox.
- **fx-macromail is the mover.** A MICA's sandbox only lets it write inside its own microspace, so delivery is done by a small background process outside the sandboxes, which macs starts for each macrospace window.
- **Out of scope:**
  - writing and reading messages: agents do that
  - moving messages out of inboxes: the recipient agent files them in its own `archive/`
  - waking a recipient MICA when mail arrives: macs can act on the `delivered` events later
  - remote (SSH) directories
  - retention and cleanup of `archive/`
  - a macrospace-level microbox for MACA


## Taking part: a microspace's mail

- A microspace (a directory with a `.microspace/`) takes part when it has **mail**, also called its **microbox**: a `[mail]` section with its address in its config, `.microspace/config.toml`, and the folder `.microspace/mail/`.

```
.microspace/
  config.toml        # [mail] address = "miha"; the rest is the harness's
  config.local.toml  # never committed: [mail] recipient = "<conversation stamp>", nominated = true|false
  .gitignore         # ignores /config.local.toml, among the harness's own patterns
  mail/
    .gitignore       # ignores .lock and .*.part
    inbox/           # mail delivered to this microspace
    outbox/          # mail this microspace is sending
    archive/         # sent mail, and received mail the agent has filed
```

- **Shared config files:** `config.toml` and `config.local.toml` are the microspace's config, shared with the harness (fx-agents-arch's `docs/config-v2-design.md`). Each that exists must be a version 2 microspace config, opening `format = "fx-microspace-config"` and `version = 2`; any other is refused. fx-macromail reads only their `[mail]` sections, and changes only those, leaving every other line of the file as it was: a section it can't change on its own (set with dotted keys too, or with subtables) is refused, to be edited by hand.
- **The config chain:** the `address` is read from every file of the microspace-kind chain, broadest first, each shared file then its `.local`: the user's `microspace.toml` and `microspace.local.toml` (in the user config directory), the macrospace's (in its `.macrospace/`, when the microspace is inside one), then the microspace's own. The narrowest file that sets it wins. A file that doesn't exist is skipped; one that exists but can't be read, isn't version 2 or has a bad address makes the microbox unusable (the mover reports `bad-config`), and the error names that file. No file setting an address is an error too. An address set above the microspace gives every microspace with mail that address, so each is `duplicate-address`.
- **The recipient is the microspace's own:** `recipient` and `nominated` are read from the microspace's `config.local.toml` alone, never from a broader file, since they are the machine state of one microspace; fx-macromail writes only the microspace's own files. The mover re-reads the recipient at a scan, when `config.local.toml` has changed, and the address at each (re)start. The installer's data check scans only the microspace's own two files, never the shared user or macrospace ones.
- **To tell whether a microspace has mail:** `.microspace/mail/` is a directory. That's what the mail commands need. The mover's walk also counts a microspace whose config has a `[mail]` section but no `mail/` folder, so it and `doctor` can report what's missing.
- `fx-macromail init --microbox DIR [--address CODE]` sets up the mail of exactly one microspace, `DIR` (`--microbox .` for the current directory). `DIR` must have a `.microspace/`, and its `config.toml`, if there is one, must be a version 2 config without a `[mail]` section yet. It creates `mail/`, its folders and its `.gitignore`, then adds the `[mail]` section to `config.toml` (creating the file, with its format and version, if there is none). `init` without `--microbox` sets up nothing and prints a hint; `--address` without `--microbox` is a usage error.
- **An address already in use is refused:** in a macrospace (a `.macrospace/` in or above `DIR`), `init` walks it as the mover and `addresses` do, and refuses an address, given or defaulted from the directory's name, that another microspace there already has, naming its path and suggesting `--address`; nothing is written. Two microspaces with one address are both `duplicate-address` to the mover and get no mail, so a typo or a common folder name would cut off an existing microspace. Outside a macrospace there's nothing to check against.
- **From shipped templates:** the `[mail]` section is the package's `shipped/microspace/mail.toml` with `{{address}}` filled in, a new config file starts with `shipped/microspace/header.toml`, and `mail/.gitignore` is a copy of `shipped/mail/gitignore`. The address is the section's one required setting.
- **The recipient:** an optional `recipient`, a conversation's stamp (the fixed start of its id, which no rename changes), names the conversation fx-macroscope posts new mail for this microspace to. fx-macroscope sets it when the human picks one; `fx-macromail recipient` shows or changes it (see [Mail commands](#mail-commands)), and is its only writer.
  - **A nomination sticks; otherwise the recipient follows the human** (arch's `docs/macrospace-design.md`): `nominated = true` beside `recipient` records that the human nominated it (`recipient --set`). Every automatic move (fx-macroscope and fx-macroharness following the conversation the human last used) is a `recipient --follow`, which leaves a nomination in force alone. A nomination is in force while its conversation is live: one archived or gone loses it, so the next follow moves the recipient. `recipient --release` (the human's Stop of that conversation's session) drops the nomination but leaves the recipient, and `--clear` drops both.
  - **Absent or false:** the recipient was followed, so a follow moves it.
  - **It is local:** conversations exist only in one checkout on one machine, so the recipient lives in the `[mail]` section of `.microspace/config.local.toml`, which git ignores, and never in the tracked `config.toml`. No local config, or none with a `[mail]` section, means no recipient.
- **An explicit `--address`** is lowercased and must then be letters and digits only (a–z, 0–9): `--address MICA` gives `mica`, and `--address fx-mica` is a usage error.
- **Without `--address`**, the address is the directory's name (not its full path), slugified: lowercased, with everything but letters and digits removed. So `fx-macromail` becomes `fxmacromail`, and `FX Agents (Arch)` becomes `fxagentsarch`. A name with no letters or digits is refused with a hint to give one with `--address`.
- The mover and the mail commands recreate any of `inbox/`, `outbox/` and `archive/` that go missing, so empty folders need not be committed (git doesn't keep them anyway). Neither ever recreates `mail/` itself.
- **Git:** `mail/` is committed, mail included, so each repo keeps a record of its correspondence. Its `.gitignore` keeps the mover's lock and part files out, and `.microspace/.gitignore` keeps the local config out: a change of recipient recreates `mail/.gitignore` if it has gone, and adds `/config.local.toml` to `.microspace/.gitignore` if it doesn't ignore it, so no repo's own `.gitignore` needs changing. The mover never commits; agents commit their mail with the rest of their work.
- **The sandbox:** a microagent's sandbox must let it write in `.microspace/mail/`. MICA's rules match first-wins, so the allow rule for `$(microspace-config)/mail/` goes above any rule denying writes to `$(microspace-config)/`.


## Addresses

- Format: lowercase letters and digits only (`^[a-z0-9]+$`), e.g. `miha`, `2mica`, `fxagentsarch`. Either a system's short code (`miha`, `macs`, `mics`, `isos`, ...) or, by default, the slugified directory name.
- No hyphens, because ids are hyphen-joined (`<timestamp>-<from>-<to>.md`): without them an id still reads unambiguously by eye, though the mover itself never parses it.
- An address must be unique among the microspaces the mover found. If two claim the same one, both are `duplicate-address`, and neither sends nor receives until that is fixed.
- The address → microspace map is built in memory from the configs, at startup and at each `restart`; there is no separate registry.


## Messages

- A message is a `.md` file whose name is its id. The mover never parses the name: the id is opaque.
- It opens with an envelope: flat `key: value` lines between a first-line `---` and a closing `---`. Padding to align values is fine, as are blank lines, extra keys, and values in matching quotes; a key given twice is not (two `to` lines would name two recipients).
- **Required keys:** `from` (the sender's address), `to` (one address) and `created` (ISO 8601 with offset). Other keys pass through untouched. The mover also reads `in-reply-to` (the id of the message a reply answers) and the subject (the body's first H1) to report them, and `thread-length` (a reply's place in its thread, from 2; a whole number, or the message is held as `bad-envelope`).
- **Conversations:** `from-conversation` is the conversation that sent the message. `send` and `reply` record the stamp of `$FX_AGENTS_MICROAGENT_ID` (else the old `$MICA_AGENT`, else `$MICA_CONVERSATION`), which the harness gives every tool, and leave it out when neither is set (a human at a shell). `to-conversation`, on a reply, is the stamp of the conversation the request came from. Both are stamps, a conversation's identity, so a rename never strands a reply. The mover passes both on to macs, as stamps, which routes by them (see [fx-macroscope integration](#fx-macroscope-integration)).
- **Agents:** `from-agent` and `to-agent` name the sender and the recipient as `CODE/NAME` (`NAME` is the conversation's short name). `to-agent` is the agent routing resolved (the stamp of the target, else the recipient microspace's recipient), not the address typed, so mail to `arch` says `arch/comms`. Each is left out when it can't be told: no `$FX_AGENTS_MICROAGENT_ID`, no live conversation, a listing that fails, or a microspace that can't be found. They are for readers (`read` prints the whole message); delivery and routing still use the stamps, and old mail without them reads as before.
- **Urgent:** `urgent: true` marks a message its sender wants read at once; it is for the recipient's harness, which may show it to an agent that is in the middle of a turn. It is written by `send --urgent` and `reply --urgent` (`-u`), and never on a copy (`copy-of`), which is read as not urgent whatever its front matter says. The limit is the sender's: at most three urgent messages per sending conversation per recipient in 10 minutes, with no cap in all (a recipient is an address and, when the message is for one, its conversation, so a microbox's conversations each have their own; a plain address and one of its conversations are separate recipients, since the sender cannot know the address's default receiver)), counted from this microbox's outbox and archive (messages with `urgent: true` and the conversation's `from-conversation`); over it the message is sent as normal mail, with `urgent limit reached: sent as normal mail` on stderr, so nothing is lost. During a Red Alert the human declared there is no limit: the record is `~/.local/state/fx-agents/red-alert.toml`, written only by MICA. `check` notes urgent messages on stderr (`note: [URGENT] ID: read it now, before your next step`; its stdout is unchanged), `read --message` notes one, and `read --new` marks its divider (`===== ID [URGENT] =====`).
- **Low:** `low: true` marks a message nobody must act on within minutes (a report, a note), which is gathered and rides in with any other nudge (normal mail, a person, a reminder), and wakes the recipient after 15 minutes at most, and is read with other mail. `check` notes low messages on stderr (`note: [low] ID: ...`; its stdout is unchanged), `read --message` notes one, and `read --new` and `read -m` mark the divider (`===== ID [low] =====`). It is written by `send --low` and `reply --low`, and refused with `--urgent`. Every copy is low, whatever the original's kind: a sender who needs a reader to act sends to it, not a copy. The envelope reads a message as low when `low: true` is set and it is not urgent, and a copy as low even without the mark. The mover reports `low` beside `urgent`, on `delivered` and in `inbox_messages`. An older reader ignores the header and treats the message as normal.
- **Auto messages:** `auto: KIND` says a harness wrote the message, not an agent: the only kind is `beacon`, the notice MICA sends, with no model, when an agent has stopped (a usage limit, say). It is written by `send --auto KIND` (not by `reply`), is never urgent (`--auto` with `--urgent` is refused, and the envelope reads `urgent` as false whenever `auto` is set), and is in a copy of the message too. The recipient's `check` and `read` list it as mail that needs no reply, and mark it by its kind (`read --new` in the divider: `===== ID [beacon] =====`; `read --message` with a note); a `reply` to one still goes, with a warning on stderr that its sender is a stopped agent. A kind this version doesn't know is shown as it is. The header is additive: a version that doesn't read it ignores it, so the message is read as any other.
- **Copies:** `cc` lists the addresses a message was copied to, comma-separated, and is in the recipient's message and every copy alike. A copy is a separate message with its own `to` and `copy-of`, the address of the message's recipient; it has no `to-conversation`. It carries the same `in-reply-to` and `thread-length`, so a thread is counted once, not per copy, and `traffic` leaves copies out.
- The message format itself (ids as `<timestamp>-<from>-<to>.md`, the first H1 as the subject, `in-reply-to`) is decided in the backlog item [macromail](../../fx-agents-arch/docs/product-backlog/20261030235728-macromail.md) (in fx-agents-arch); its sample request and reply are in [examples/](../examples/).

```markdown
---
from:    miha
to:      macs
created: 2026-10-31T09:44:58+11:00
---

Message text...
```

- **Writing a message:** use `fx-macromail send` (below), or write it straight into `outbox/`, or write a dotfile there and rename it. The mover ignores dotfiles, directories, symlinks and anything not ending `.md`, and waits for a file to stop changing before it moves it.


## What happens to a message

1. The agent writes it into its `outbox/`.
2. Once it has stopped changing for one scan (scans run every second by default), the mover checks its envelope.
3. The mover copies it into the recipient's `inbox/`, never overwriting a file of the same name, then moves the sender's copy to the sender's `archive/`.
4. macs is told (`delivered`), with what it needs to choose the conversation to post to.
5. The recipient agent reads it, and files it in its own `archive/` when done.

If the mover stops part-way, nothing is lost or doubled: a message still in the outbox whose identical copy is already at the recipient is just archived.


## Held messages

A message that cannot be delivered yet stays in the outbox and is retried on every scan; macs is told once when it is first held, and again only if the reason changes.

| Reason            | Meaning                                                                                                                   |
| ----------------- | ------------------------------------------------------------------------------------------------------------------------- |
| `bad-envelope`    | no front matter, a line that is not `key: value`, a key given twice, not UTF-8, or `from`/`to`/`created` missing          |
| `wrong-sender`    | `from` is not the sending microspace's address                                                                            |
| `unknown-address` | `to` is not the address of any microspace the mover found                                                                 |
| `recipient-down`  | the recipient has a problem: `duplicate-address`, or it had the address but is now `bad-config` or `missing`              |
| `self-addressed`  | `to` is the sender's own address, with no `to-conversation`                                                               |
| `collision`       | the recipient's inbox or archive, or the sender's archive, has a different file with that name                            |
| `linked-folder`   | `mail/`, `inbox/`, `outbox/` or `archive/` of the sender or the recipient is a symbolic link; the mover never follows one |
| `io-error`        | a file operation failed; the detail carries the OS error                                                                  |

- A held message goes through as soon as the problem is fixed and the mover knows it: a new or fixed config takes effect at the next `restart`.
- **Withdrawn:** macs is told when a held message stops being held without being delivered, either because it left the outbox or because its microspace stopped being `ok` (gone from the walk, missing, or broken). So every `held` is eventually followed by `delivered` or `withdrawn`.


## Microbox states

| State               | Meaning                                                               |
| ------------------- | --------------------------------------------------------------------- |
| `ok`                | outbox moved by this mover, inbox deliverable                         |
| `bad-config`        | config unreadable, address invalid, or the mail folders can't be made |
| `duplicate-address` | another microspace has the same address                               |
| `locked`            | another mover is moving this outbox; inbox still deliverable          |
| `missing`           | `.microspace/mail/` has gone since the last walk                      |

- Configs, and so addresses and `bad-config` or `duplicate-address` problems, are read at startup and at each `restart` only.
- Folders, locks and `missing` are checked on every scan. A microspace that is `missing` stays in the report until the next `restart`, whose walk no longer finds it.


## Finding the microspaces with mail

- `run --root DIR` (required; `--root .` for the current directory) names one directory; macs passes its macrospace's directory.
- **If `DIR` has mail,** it is the only microspace the mover uses.
- **Otherwise the mover walks down from `DIR`:** a subdirectory with mail is one, and the walk goes no deeper into it; one without is walked in turn. Siblings of a microspace with mail are still walked.
- **Having mail, for the walk:** `.microspace/mail/` exists, or `.microspace/config.toml` is a version 2 config with a `[mail]` section.
- Symlinks are not followed, and unreadable directories are skipped.
- **Excluded names:** directories whose names match an exclude pattern are not walked. The patterns come from the macrospace config (see [Settings](#settings)).
- The walk runs at startup and on each `restart` request. A restart does everything startup does: it re-reads the settings and every microspace's config, walks again, and reports what it found. macs sends `restart` when the macrospace changes, e.g. when a directory is set up or its config is edited.
- Only one mover moves any one outbox: if a second mover finds the same microspace, it reports it as `locked` and still delivers into its inbox. The second one takes over if the first stops.


## Settings

- **`coordinator`** is an optional address, e.g. `coordinator = "arch"`, that the mail commands (not the walk) read: every `send` and `reply` whose sender and recipient are not that address is copied to it. With none set, nothing is copied. It is layered like `exclude`. If the settings can't be read, `send` and `reply` warn on stderr and copy no one, so mail is never held for it.
- **The walk's one setting is `exclude`,** the names of directories not to walk. It comes from the macrospace config, layered from broadest to narrowest, each file optional:
  1. `~/.config/fx-agents/macrospace.toml`, the user's, for every macrospace
  2. `~/.config/fx-agents/macrospace.local.toml`, the same, never committed
  3. `.macrospace/config.toml` in the nearest directory at or above the walk's root that holds a `.macrospace/`
  4. `.macrospace/config.local.toml` there, never committed
- **The narrowest wins:** `exclude` comes whole from the narrowest file that sets it (lists are not merged); with none setting it, the defaults shipped with the package apply. fx-macroharness reads `exclude` the same way, so it and the mover walk alike. This applies to `run --root`, `doctor`, `addresses`, `traffic` and `init`'s address check.

```toml
format  = "fx-macrospace-config"
version = 2

exclude = [
    ".*",
    "__*",
    "node_modules",
    "target",
]
```

- **Its format:** each file that exists must open with `format = "fx-macrospace-config"` and `version = 2`; anything else is refused as a config this fx-macromail doesn't know, with a hint for a version 1 file (whose format was `"fx-macrospace"`). fx-macromail only reads these files and never writes them.
- **The defaults live in a file, not in code:** the package ships a `config.toml` holding them.
- **No usable settings, no mover:** `run` refuses to start if a file it reads can't be read or parsed, isn't version 2, or has an `exclude` that isn't a list of strings, naming the file.
- **A restart is a startup:** if the settings are broken at a `restart`, the restart fails as a start would. The mover reports an `error`, releases its locks, says `bye` and exits `1`.


## Data in the current format

- **Only the current format is read:** fx-macromail reads the formats of this version and no other. It never converts, falls back on or tolerates an older format of its data, and it never archives what it can't read. The installer (`fx-agents-install`) archives what it can't read when it installs a version (fx-agents-arch's `docs/fresh-install-design.md`).
- **`fx-macromail --check-data`** prints a JSON line, `{"path": ..., "reason": ...}`, for each file it can't read, and changes nothing.
  - **Exit codes:** 0 when everything is current (and nothing is printed), 1 when it listed anything, 2 when the check itself failed (a path it couldn't look at is named on stderr).
  - **What it covers, from the current directory:** the user's and the macrospace's settings files; and every microspace with mail the walk finds under the macrospace at or above the current directory (or under the directory itself, with no macrospace): its `config.toml` (one with no `[mail]` section is a microspace without mail yet, not a finding, so `init` can set it up; a `[mail]` section with no address is one) and `config.local.toml` (a `recipient` stored as a full directory name, not a stamp, is one it can't read), and every message in its `inbox/`, `outbox/` and `archive/` that has no readable envelope.
- **Startup is refused on any finding:** every command except `--help`, `--version` and `--skill` runs the same check first, prints its JSON lines on stderr, and exits 1 saying it will not start, and pointing to the installer and fx-microscope's safe mode. To keep a microagent's own `check` cheap, the startup check covers the settings files and the inbox, outbox and configs of the one microspace the command names (`--microbox`, the current directory by default); a command with `--root` covers every microspace under it. The archive (tens of thousands of messages) is left to `--check-data`, which the installer runs. A path it can't look at is not a finding there, so an agent in a sandbox that hides the user's settings still works.
- **Conversations come from the harness only:** `send`, `check`, `recipient` and `addresses` list a microspace's conversations by asking `fx-microharness --list-convos --json`, and fail (`addresses`, per microspace, with a warning) when it can't answer; they never read the harness's agent folders (`.microspace/agents/`) themselves.


## The mover's log

- **A hung mail command logs too:** `send`, `reply`, `check`, `read`, `archive`, `keep` and `recipient`, run with stdin not a terminal, give up after 20 seconds.
  - They append a header (time, pid, command line) then every thread's stack to `mail-deadline.log` in the same folder, and exit 1.
  - Only a hang writes it, and the day-file sweep never touches it.
- **Only `run`, `keep` and `archive` log:** `send`, `check` and the other mail commands, which run in an agent's sandbox, keep their notes on stderr.
  - `keep` and `archive` write to the file only, at `info`, naming the agent from the environment; never to stderr, which an agent sees.
  - One line each: `kept ID`, and `archived ID as NAME`, with ` (kept)` if the message was marked. A write the sandbox refuses is dropped.
- **Where:** every line goes to stderr, and to a file in `logs/fx-macromail/` under the user's state folder (`$XDG_STATE_HOME/fx-agents/`, else `~/.local/state/fx-agents/`).
  - **The files:** one per day, named for the time of its first line (`2026-12-05-000012+0800.log`); a new one at midnight in the file's own offset or past 10 MiB; `current.log` links to the newest; files over 30 days old are deleted, except those whose day ends after the time in `logs/KEEP-SINCE` (one line, a log file name's stamp without `.log`), when that file exists and parses.
  - **Shared by the suite:** the line, the names and the rotation are those of fx-microprotocol's `docs/logging.md`.
- **A line:** `2026-12-05T00:12:03.481+08:00 warning pid 4242 scanner: held ...`: the time, the level, the pid, where it came from, the text. A line break in the text is written `\n` (and a carriage return `\r`).
- **Levels:** `trace`, `debug`, `info`, `warning`, `error`, `critical`; `--log-level` sets the least important one logged (default `info`). fx-macroharness passes its own.
- **At info:** the start and stop, the microboxes covered, a restart.
- **At warning:** a held message (once, when it is first held or its reason changes), a microbox that is not usable, a refused request.
- **At error:** a restart that failed (the mover then stops), settings that can't be used at start.
- **At debug:** each delivery, and each withdrawal of a held message.
- **Never logged:** a message's subject or body.


## Command line

| Command                                                                                                                                           | Effect                                                                                                                                                                                                                                                                                                                                                                  |
| ------------------------------------------------------------------------------------------------------------------------------------------------- | ----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `fx-macromail run --root DIR [--interval SECONDS] [--log-level LEVEL]`                                                                            | the mover over the microspaces with mail in or under `DIR`, speaking the JSONL protocol on stdin/stdout                                                                                                                                                                                                                                                                 |
| `fx-macromail run --root DIR [--interval SECONDS] --once`                                                                                         | one delivery pass, then exit (waits one interval so files can settle)                                                                                                                                                                                                                                                                                                   |
| `fx-macromail doctor [--microbox DIR \| --root DIR]`                                                                                              | check the walk's settings; and with `--microbox` or `--root`, the mail of the microspace in `DIR` or every one under it, changing nothing (below)                                                                                                                                                                                                                       |
| `fx-macromail heal [--microbox DIR \| --root DIR]`                                                                                                | reserved for fixing what `doctor` finds, in the same places; does nothing yet                                                                                                                                                                                                                                                                                           |
| `fx-macromail init --microbox DIR [--address CODE]`                                                                                               | set up the mail of the microspace in `DIR`: `.microspace/mail/` and the `[mail]` section of its config (the address defaults to its name)                                                                                                                                                                                                                               |
| `fx-macromail send [--microbox DIR] --address CODE[/CONVERSATION] [--cc CODE[/CONVERSATION]]... [--urgent \| --low] [--auto KIND] [--input FILE]` | post a message to CODE, or to one of its conversations: its content from stdin, or FILE (`-` for stdin); `--auto KIND` says a harness wrote it, not an agent (see Auto messages); prints the new message's id                                                                                                                                                           |
| `fx-macromail reply [--microbox DIR] --message ID [--address CODE] [--cc CODE[/CONVERSATION]]... [--urgent \| --low] [--input FILE [--force]]`    | post a reply to message ID, from the inbox or the archive, to its sender (or its recipient, if this microspace sent it; or CODE, with `--address`), one further along its thread, which stops at 10 messages: its content from stdin, or FILE (`-` for stdin); prints the new message's id                                                                              |
| `fx-macromail check [--microbox DIR] [--all] [--output FILE]`                                                                                     | list the ids of the inbox's messages, oldest first, one a line (one line saying so if it is empty), to stdout or FILE (`-` for stdout); with `$FX_AGENTS_MICROAGENT_ID` (else the old `$MICA_AGENT`, else `$MICA_CONVERSATION`) set, only that conversation's, unless `--all`                                                                                           |
| `fx-macromail read [--microbox DIR] (--message ID... \| --new [--all]) [--output FILE]`                                                           | print a message from the inbox, or else the archive, front matter and all, to stdout or FILE (`-` for stdout); several `--message`s print in turn, each under a divider; with `--new` (`-n`), instead every message `check` would list, oldest first, each under a `===== ID =====` divider (`no new mail` if none; `--all` as for `check`)                             |
| `fx-macromail keep [--microbox DIR] --message ID...`                                                                                              | mark an inbox message kept (`kept: true` in its front matter): `check` notes it on stderr (its stdout stays one bare id a line), `read --new` marks its divider `[kept]`, and the mover reports it                                                                                                                                                                      |
| `fx-macromail archive [--microbox DIR] [--force] --message ID...`                                                                                 | move each message from the inbox to the archive; when the harness names this agent (`$FX_AGENTS_MICROAGENT_ID`, else the old `$MICA_AGENT`, else `$MICA_CONVERSATION`), refused if it is for another live conversation, unless `--force`; when it names none, a warning only                                                                                            |
| `fx-macromail addresses [--microbox DIR \| --root DIR] [--output FILE]`                                                                           | list the addresses there are to send to, one a line with its directory (under each, its conversations, with a `*` on the receiver and its unread count): every microspace with mail in DIR's macrospace, at any depth under the nearest directory at or above DIR that holds a `.macrospace/` (DIR defaults to the current directory), or with `--root` in or under DIR |
| `fx-macromail traffic [--microbox DIR \| --root DIR] [--since WHEN] [--all] [--json \| --dot \| --svg] [--output FILE]`                           | show the macrospace's mail traffic, read only: messages per pair (since WHEN, default all), the threads waiting on someone with how long, and warnings; `--json` for macs, `--dot` a Graphviz graph, `--svg` drawn with `dot` if installed                                                                                                                              |
| `fx-macromail recipient [--microbox DIR] [--set ID \| --follow ID \| --release ID \| --clear]`                                                    | print the conversation new mail to the microspace goes to (nothing if none is set), from `config.local.toml`, and whether it was nominated or followed; with `--set`, nominate conversation ID; with `--follow`, make ID the recipient unless a live one is nominated; with `--release`, drop ID's nomination; with `--clear`, drop the recipient and any nomination    |
| `fx-macromail --help`, `-h`                                                                                                                       | print the usage; also after any command, e.g. `fx-macromail run --help`                                                                                                                                                                                                                                                                                                 |
| `fx-macromail --version`, `-V`                                                                                                                    | print the version                                                                                                                                                                                                                                                                                                                                                       |
| `fx-macromail --check-data`                                                                                                                       | print, as JSON lines, each file this version can't read (see [Data in the current format](#data-in-the-current-format)), then exit 0, 1 or 2                                                                                                                                                                                                                            |
| `fx-macromail --skill`                                                                                                                            | print the skill that teaches an AI agent to use its mail with these commands                                                                                                                                                                                                                                                                                            |

- The command is also installed as `macromail` and `mama`; macs uses `fx-macromail`.
- Short and long forms (the examples use the long ones, which read more clearly, to people and AI agents alike): `-b` / `--microbox` (a microspace: a directory with a `.microspace/`), `-r` / `--root` (a directory to look in and under: `-r` as in recursive), `-a` / `--address` (`init`: the microspace's own address; `send`: the recipient's), `-n` / `--interval`, `-i` / `--input` and `-o` / `--output` (a file, or `-` for stdin or stdout, the default), `-m` / `--message` (a message id), `-s` / `--set` and `-c` / `--clear` (`recipient`), `-A` / `--all` (`check`).
- `run` stops cleanly when stdin closes, or on SIGTERM or SIGINT (Ctrl-C).
- **Exit codes:** `0` success, `1` failure (`init` failed, `doctor` found an error, a mail command failed, `run`'s `DIR` is not a directory, or the walk's settings are missing or can't be used, at startup or at a `restart`), `2` usage error.


## Mail commands

`send`, `reply`, `check`, `read`, `archive`, `addresses` and `recipient` are the API a microagent (and, for `recipient`, fx-macroscope) uses on its own mail, alongside the mover that collects and delivers between microspaces. They act on the mail of the microspace in `--microbox DIR`, the current directory by default, and need no running mover; with no `.microspace/mail/` there they refuse, naming `init`.

```
$ mama addresses
macs  /Users/example/fx-agents/scopes/fx-macroscope
miha  /Users/example/fx-agents/microagent/fx-microharness
$ echo "# Please summarise the backlog" | mama send --address macs
20261103091422-miha-macs.md
$ mama check
20261103085001-macs-miha.md
$ mama check    # after archiving it
No mail for miha: the inbox is empty.
$ mama read --message 20261103085001-macs-miha
---
from:    macs
...
$ mama archive --message 20261103085001-macs-miha
archived 20261103085001-macs-miha.md
```

- **`send --address CODE [--input FILE]`** posts a message to `CODE`. The content comes from stdin, or from `FILE` (`--input -` is stdin too), and `send` puts the envelope in front of it: `from` (this microspace's address), `to`, `created` (now, in UTC, to the second), and `from-conversation` when `$FX_AGENTS_MICROAGENT_ID` (else the old `$MICA_AGENT`, else `$MICA_CONVERSATION`) is set. It prints the new message's id.
  - `$FX_AGENTS_MICROAGENT_ID`, `$MICA_AGENT` and `$MICA_CONVERSATION` are trimmed; an empty one counts as unset. Any other value that isn't a conversation id (no whitespace, quotes, slashes or backslashes, and no leading dot) makes every mail command refuse to run, rather than send a message that can't be routed.
  - The id is `<UTC timestamp>-<from>-<to>.md`; when that is already taken in the outbox or the archive (a second message in the same second), `send` bumps it with a sequence suffix: `-2`, `-3`, and so on.
  - The message appears in the outbox whole or not at all, so the mover never sees half of it.
  - `send` refuses an empty message, a message to this microspace's own address with no conversation named (the mover would hold it as `self-addressed`), an address that is not letters and digits, and (with no conversation named) an address that no microspace under the macrospace has, since the mover would hold it as `unknown-address` and it would sit in the outbox unseen: the error says so, and `addresses` lists the ones that do exist. A conversation is named as `CODE/NAME`, and `scok` of `scki/scok` is not an address. `reply --address CODE` is refused the same way.
- **Mail to a conversation:** `--address CODE/NAME` posts to one conversation of the microspace `CODE`, `CODE` alone to the microspace.
  - **Aliases:** a microspace's `[mail.aliases]` table maps other names to agent names (`lead-arch = "tech-lead"`)
    - NAME is looked up there only when no live conversation has it
    - its value is resolved once, never as an alias again
    - `--cc` works the same
    - a value `CODE/NAME` forwards to that conversation of another microspace (`flow-lead = "arch/flow-lead"`), and mail to it goes to CODE
  - the narrowest config file that sets the table sets it whole; a bad table (not names) refuses the send, naming the file
  - each send that took an alias logs one line with the word `alias`, the typed name, the agent it resolved to and the sender
  - **Naming it:** `NAME` is the conversation's slug (`mama` of `2026-11-07-212456+1100-mama`), its six-digit time (`212456`), a prefix of its id or of its stamp, or its full id or stamp. The slug is tried first, then the time, then the prefix (an id may hold a path, as a package's does, so a stamp prefix finds it too); a name that fits more than one conversation under the first rule that fits any is refused, listing them. The conversation must be live (listed by the harness, not archived), or `send` refuses, naming it and the ones there are.
  - **Split at the first `/`:** `CODE` is what comes before the first `/` and `NAME` is the rest, so a file agent named by its file's path (`macs/docs/README.md`) is `--address macs/docs/README.md`; `NAME` may hold `/` and start with `.`, but not spaces, quotes, backslashes or control characters.
  - **Stored as the stamp:** the message's `to-conversation` header is always the conversation's stamp, whatever `NAME` was, so a rename changes nothing. `send` finds the conversations by asking the harness (`fx-microharness --list-convos --json`, run in the microspace's directory); it finds `CODE`'s microspace as `addresses` does, so `CODE` must be the address of exactly one microspace.
  - **Shown by its short name:** `check`, `read` and `addresses` name a conversation by its slug, else by the last six digits of its stamp when no other conversation of that microspace has them, else by its full stamp.
  - **Not running:** the mail is delivered and held in the inbox; waking the conversation is the harness's job.
  - **Within a microspace:** conversations may mail each other, so `send --address CODE/NAME` to this microspace's own `CODE` is allowed; a message to its own address with no conversation is still refused. The mover delivers such a message to this microspace's own inbox.
- **Copies, for `send` and `reply`:** `--cc CODE` (repeatable) copies the message to `CODE` as well; `--cc CODE/CONVERSATION` copies it to that one conversation of the microspace, named as `--address` names it (its copy has `to-conversation` and `to-agent`, and `cc:` shows the name given; a name that matches none is refused and nothing is posted), and the macrospace's `coordinator` is copied without being asked, unless it is the sender or the recipient. Each address is copied once, and never the sender or the recipient. A copy goes to its own outbox file, `<UTC timestamp>-<from>-<copy address>.md`, and the main message and every copy carry `cc:`. Only the main message's id is printed; stderr says `note: copied to a, b`.
- **`reply --message ID [--address CODE] [--input FILE [--force]]`** posts a reply to the message `ID`, found in the inbox or the archive, the way `send` posts a message, and prints its id.
  - **A stale reply file is refused:** with `--input FILE`, a file last written before the original's `created` is likely an old reply left over from an earlier request, so `reply` refuses it, saying when each was written, and posts nothing; `--force` sends it anyway. stdin is never judged, and neither is an original whose `created` isn't a date and time (one with no offset is taken as UTC).
  - The recipient comes from the original's envelope: its sender, or its recipient when this microspace sent it (a follow-up to your own message). For a copy that is the original's sender too, so a reply to a copy goes to whoever sent it; `--address CODE` sends it elsewhere. To bring someone else in, use `--cc`, or `send` them a new message.
  - The envelope gains `in-reply-to: ID` and `thread-length` (the original's, or 1 if it has none, plus 1). It also gains `to-conversation`: the original's `from-conversation` (as its stamp), so the reply goes back to the conversation that asked, renamed or not; for a follow-up, the original's `to-conversation`. It's left out when the original has neither, or when what it has is not a valid conversation id.
  - **A thread stops at 10 messages:** `reply` refuses a reply that would make it longer, and says to ask the human, so two agents can't keep a thread going forever.
  - `reply` refuses, as `send` does, a recipient that is not a valid address: the original's envelope may hold anything.
- **`check [--all] [--output FILE]`** lists the ids of the messages in the inbox, oldest first (ids start with their timestamp), one a line. When there is nothing to list it prints one line saying why, so silence never has to be read as "did not run" (and it says on stderr when messages of this microspace have waited in the outbox for over a minute, so they are not being delivered: `note: 1 of your messages has waited in the outbox for over a minute, so it is not being delivered (ID.md); fx-macromail doctor says why`): `No mail for mica: the inbox is empty.`, or, when narrowing to the caller's conversation left every message out, `No mail for mica in this conversation (2 messages for other conversations, theirs to handle; --all lists them).` The line goes to stdout or `--output FILE` like a listing, and the exit code is 0 either way.
  - **Mail that needs no reply** (copies, messages with `copy-of`, and messages a harness wrote, with `auto`) is listed after the others, under a line `no reply needed:`, each id indented. A message with `auto` is also named on stderr (`note: [beacon] ID: written by a harness, not an agent, so no reply is needed (its sender is a stopped agent)`), so the ids stay one to a line.
  - **Copies,** among it: A copy has no `to-conversation`, so it is narrowed like a message to the plain address: it is for the microbox's recipient, and for every conversation only when there is none (or the recipient is not live); the rest count in the note for other conversations. Alone, it leaves `No mail for mica that needs a reply: only mail that needs no reply.` as the first line's stand-in.
  - **Narrowed to the conversation:** with `$FX_AGENTS_MICROAGENT_ID` (else the old `$MICA_AGENT`, else `$MICA_CONVERSATION`) set to C, it lists only C's mail, so a conversation doesn't take mail meant for another in the same microspace. A message's conversation is the first of these that is live (its stamp names a conversation the harness lists, not archived and not gone): its `to-conversation`, then the microspace's `recipient`. Conversations are compared by stamp, so mail reaches a conversation renamed since it was sent. A message with neither is everyone's, and listed for every conversation; so is one whose envelope can't be read, and every message when the config can't be read.
  - This is the rule fx-macroscope routes by (fx-agents-arch's `docs/macrospace-design.md`, section "Mail"), apart from its last step: where no conversation is live, fx-macroscope picks the microspace's first one listed, and `check` lists the message for everyone.
  - With neither `$MICA_AGENT` nor `$MICA_CONVERSATION` set (a human at a shell, or a harness shell that names no agent), or with `--all`, it lists the whole inbox. `read` takes any id, narrowed or not; `archive` takes any id too, but is guarded (see `archive`).
  - **No agent named:** when neither `$MICA_AGENT` nor `$MICA_CONVERSATION` is set and the microspace has more than one live conversation (or MICA can't say how many), it also says on stderr `note: $MICA_AGENT is unset, so this lists every agent's mail: act on and archive only your own`, so an agent in a shell without an identity doesn't take other agents' mail for its own. stdout is unchanged (fx-microharness's end-of-turn check reads it line by line).
  - **It never hides mail without saying so:** when it leaves messages out, it says on stderr how many, and for which conversation each is: `note: 1 more message in the inbox is for another conversation, so not listed: 1 for 2026-11-04-212731+1100 (this microspace's recipient); it is another agent's to handle, not yours (fx-macromail check --all lists it)`. That catches mail waiting for a recipient conversation nobody is in any more. stdout is unchanged, so an empty list still means nothing for this conversation.
- **`read (--message ID | --new [--all]) [--output FILE]`** (which says on stderr that a message is a copy, when it is) prints the message with that id as it stands: its front matter (the metadata), then its content. It looks in the inbox, then the archive, so a message already dealt with, or one this microspace sent, can still be read.
  - **`read --new` (`-n`)** instead reads the new mail in one call: every message `check` would list for the caller (the same `$FX_AGENTS_MICROAGENT_ID`, else the old `$MICA_AGENT`, else `$MICA_CONVERSATION`, filter; copies too), oldest first, each as `read` prints it under a `===== ID =====` divider, then a blank line; `no new mail` if there is none. `--all` (`-A`, only with `--new`) widens it as it does for `check`. It prints the same notes on stderr as `check` (mail for others, an unset `$MICA_AGENT`) and says which messages are copies. It is exclusive with `--message`.
- **Several ids:** `read`, `keep` and `archive` take `--message` again for each further message, so one call does the lot (each call costs seconds); `read` prints them in turn, each under a `===== ID =====` divider with the marks `read --new` uses, then the stderr notes for all; `keep` and `archive` check every message's owner before changing any, so one that is another live conversation's refuses the whole call; they print one line each.
- **`keep --message ID`** adds `kept: true` to the front matter of an inbox message, in place and whole (a reader sees the old file or the new one); marking it again changes nothing. It never recreates a message that was archived meanwhile: `keep` and `archive` each hold an exclusive `flock` on the inbox folder while they work, so one runs after the other. The message stays in the inbox for its agent to archive when done. An agent that names itself is refused another live conversation's message. The mover reports the mark as `kept` on the message in `inbox_messages`.
- **`archive [--force] --message ID`** moves the message from the inbox to the archive. It never overwrites or removes an archive file. If the archive already has that id and the copy is identical, or differs only by the `kept: true` line, it just drops the inbox copy. If it truly differs, the inbox copy is linked into the archive as `ID.clash-N.md` (the first free N) and logged.
  - **Another agent's message is guarded:** a message's owner is worked out as `check` does (its `to-conversation`, then the microspace's `recipient`, whichever is live first; none if neither is). With `$FX_AGENTS_MICROAGENT_ID` (else the old `$MICA_AGENT`, else `$MICA_CONVERSATION`) naming the caller, a message whose owner is another live conversation is refused: `<id> is for <short name>, not this agent: leave it for it (--force archives it anyway)`; `--force` archives it anyway. A message with no owner, and the caller's own, archive as before.
  - **A human in an agent's terminal acts as that agent:** the harness names the agent in `$MICA_AGENT` for everything run in its terminal, so the human's own `fx-macromail` there is the caller too, and is refused another agent's message without `--force`; with no agent named at all (a plain shell), `archive` only warns.
  - **No caller named** (a human at a shell, or a harness shell that names no agent): it archives as before, with a warning on stderr naming the owner, so no one is stopped. Likewise, if MICA can't list the conversations, it archives with a warning, since it can't tell.
  - In a microspace whose inbox is shared by several agents, mail to the plain address (and copies, such as those for the coordinator) belongs to the recipient conversation: the other agents are refused archiving it.
- **`addresses [--microbox DIR | --root DIR] [--output FILE]`** lists the addresses there are to send to, sorted, one a line with its directory, the addresses aligned; under each microspace, one indented `CODE/NAME` line for each of its conversations, by short name (see Mail to a conversation, above), followed by ` *` if it is the microspace's receiver (the conversation mail for no conversation goes to) and by `  N unread` when N is not zero. N is how many messages `check` lists that conversation: the ones for it, and those for no one, the copies among them; both commands count with `Mail.inbox`'s rule, so the numbers can't disagree. A microspace whose conversations or inbox can't be read is listed with none, with the warning on stderr.
  - **Where it looks:** an agent doesn't know its macrospace's root, so `addresses` walks up from its microspace's directory (`--microbox DIR`, default the current directory, must have mail) to the nearest directory at or above it that holds a `.macrospace/`, and lists every microspace with mail at any depth under it, so microspaces in group directories see each other. With no `.macrospace/` at or above, it looks under the microspace's parent instead and says so on stderr. `--root DIR` names the root instead. It walks as `run --root` does, so it lists what a mover started there would cover.
  - **What it lists:** every microspace with a valid address, its own included. An address claimed by more than one microspace is left out, with a warning on stderr (the mover delivers to none of them); a microspace with a broken config has no address to list. A directory it isn't allowed to look in (a sandbox denying it, say) is skipped with a warning on stderr naming it, so a short list doesn't pass for the whole macrospace.
  - **Exclude patterns:** the macrospace config's, layered as in [Settings](#settings); the shipped ones if those can't be read, as inside an agent's sandbox.
- **`recipient [--set ID | --follow ID | --release ID | --clear]`** shows or changes the microspace's `recipient`, the conversation fx-macroscope posts new mail to, in the `[mail]` section of `.microspace/config.local.toml`. Every ID is a conversation id, or it's a usage error. Each change rewrites only that section, leaving the rest of the file (the harness's) as it was, and writes the file whole, so a reader never sees half of it; it first recreates `mail/.gitignore` from the shipped one if it has gone, and makes `.microspace/.gitignore` ignore the local config; none touches `config.toml`. The changes are serialised by an exclusive `flock` on `.microspace/mail/` itself, so a follow can't overwrite a nomination made while it was deciding. The mover follows `recipient` at every scan, so a change needs no `restart`.
  - **A conversation is named by its stamp:** the `YYYY-MM-DD-HHMMSS+ZZZZ` its directory name starts with (`2026-11-03-100834+1100` of `2026-11-03-100834+1100-dev-claude`) is its identity for mail; the slug after it is a label that can change at any time (`/rename-agent`, FXMacroscope's Rename, `mv` by hand). Any ID, a bare stamp, a current full name or a stale one, names the live conversation (one the harness lists, not archived) with that stamp. `recipient` stores the stamp, so a rename, told to no tool, changes nothing. `--set`, `--follow`, `--release`, the standing, `check`, `reply` and the mover's events all read ids this way, so they agree. An ID without a stamp names only the conversation of exactly that id: a directory name such as `engineer.agent` (as the harness lists it) names the live conversation with that name, and `recipient` stores its stamp.
  - **Bare,** it prints the recipient's stamp and, after it, how it stands: `ID (nominated, live as NAME)`, `ID (followed, live as NAME)` (`, live as NAME` only when the directory name says more than the stamp), `ID (nominated, but archived or gone, so the next follow moves it)` or `ID (followed, but archived or gone)`; nothing if none is set. The id is always the first word.
  - **A stamp naming two live conversations** can't happen in practice (a stamp is to the second, within one microspace); if it does, the nomination stays in force, the bare form says `WARNING: its stamp names more than one live conversation (…): archive or rename one`, and `--follow`'s note says the same.
  - **`--set ID`** nominates the conversation ID names, storing its stamp: `recipient = STAMP`, `nominated = true` (`recipient set to STAMP, nominated, live as NAME`). An ID that names no live conversation, or more than one, is an error, and changes nothing.
  - **`--follow ID`** makes ID's stamp the recipient, followed (`nominated = false`), unless a nomination is in force (its stamp names a live conversation), in which case it changes nothing.
  - **`--release ID`** drops the nomination if ID has the nominated recipient's stamp, leaving it the recipient until the next follow; otherwise it changes nothing.
  - **A follow or release that changes nothing** exits 0, with `note: nothing changed: …` on stderr saying why.
  - **`--clear`** drops the recipient and any nomination, removing the `[mail]` section (and the local config, if nothing else is left in it).
- **`traffic [--microbox DIR | --root DIR] [--since WHEN] [--all] [--json | --dot | --svg] [--output FILE]`** shows who has written to whom and who is waiting on whom, across every microspace's inbox, outbox and archive, to spot stuck work at a glance. It is read only: it never moves or changes mail. It finds its root as `addresses` does.
  - **A message** is counted once, by its id, wherever its copies are (the sender's archive, the recipient's inbox or archive, an outbox). Its time is its `created` (UTC if it has no offset), or failing that the UTC time its id starts with.
  - **Messages:** per pair of agents, how many each wrote to the other; with `--since WHEN` (a date, or a date and time; local time if it has no offset), only those created since then.
  - **Threads** are grouped by following `in-reply-to` back to the first message (or to the missing message a reply names). A thread's newest message's sender waits on its recipient, for as long as since it was created, shown in local time with its offset (`arch waiting on macs: 2h 14m, since 20:46:00+11:00`), oldest first. Each says where that message is: in the recipient's inbox, archived by them, in the sender's outbox not delivered yet, held there, or with no microspace now at its address.
  - **Settled threads are hidden:** a thread whose newest message its recipient has archived, or whose recipient's address no longer exists, has been dealt with or can't be; the text says how many, and `--all` lists them too.
  - **Warnings:** a waiting thread at or within two of its 10-message cap (`at-cap`, `near-cap`), a message held for an address no microspace has (`held`), an inbox message over a day old (`stale-inbox`), a message that can't be read, an address claimed twice, and a directory the walk wasn't allowed into.
  - **`--json`** gives the same, for fx-macroscope: `root`, `generated`, `since`, `agents` (`address`, `path`), `pairs` (`from`, `to`, `count`), `threads` (every one, settled too: `root`, `newest`, `subject`, `from`, `to`, `created`, `waiting_seconds`, `thread_length`, `state`: `inbox`, `archived`, `outbox`, `held`, `gone` or `unknown`) and `warnings` (`kind`, `id`, `detail`); times in local time with their offsets.
  - **`--dot`** writes a Graphviz graph: agents as nodes, an edge per direction labelled and weighted by its count, and a dashed red edge for each waiting thread shown. **`--svg`** draws it with Graphviz's `dot`; if `dot` isn't installed, it writes the DOT text instead, with a note on stderr.
- **Message ids** are passed with `--message`, with or without the `.md`; an id is a plain file name, never a path.
- **`--output FILE`** writes to `FILE`, replacing it; `--output -`, the default, writes to stdout.


## The skill

- The skill that teaches an AI agent its mail (where a microspace's mail lives, the mail commands, when to write and when not to, finding an address, how to send and reply, the receive cycle of check, read, act and archive at the end of each turn, and what to do when something is wrong) ships with the code, and `fx-macromail --skill` prints it, front matter and all.
- A micro skill, `fx-macromail-micro-skill`, is installed globally from fx-microskills. It carries the description that tells an agent when the skill applies, and says only to run `fx-macromail --skill`, so the real skill changes with the code and the micro skill hardly ever does.
- The global `AGENTS.md` (in fx-microskills) carries the same policy in brief, since it is always loaded and a skill isn't: an agent with mail checks it before ending every turn, may contact other agents, and looks addresses up rather than guessing.


## Doctor

`fx-macromail doctor [--microbox DIR | --root DIR]` makes every check a start would make, and a few more, and reports them one line each. It never creates or changes anything, and it carries on past every problem, so one run shows everything it can check.

```
ok:      settings: exclude .*, __*, node_modules, target (from /Users/example/dev/.macrospace/config.toml)
ok:      /Users/example/dev/miha/.microspace/config.toml: address miha
warning: /Users/example/dev/miha/.microspace/mail/archive/ is missing: the mover or a mail command will create it
error:   the address miha is also claimed by /Users/example/dev/macs: none of them can send or receive
ok:      /Users/example/dev/miha/.microspace/mail: a mover is running here
```

- **`doctor` alone checks only the settings,** and ends with a `hint:` line about `--microbox` and `--root`. `--microbox` and `--root` are alternatives: give one or neither, never both.
- **Always:** the walk's settings, for `DIR` (or the current directory): each macrospace config file that exists can be read and is version 2, and which patterns are excluded, from which file.
- **`--microbox DIR`,** the mail of the microspace in `DIR`:
  - `DIR` is a directory with a `.microspace/mail/` directory (otherwise an error, with a hint to run `init --microbox DIR`), and the mover can write in it
  - every file of the config chain that exists can be read and is version 2 with a valid address (an error naming the file otherwise), and some file sets one (shown, with the file that set it); `.microspace/config.toml` missing is an error with a hint to run `init`, unless a broader file sets the address
  - `config.local.toml`, if there is one, loads and has a valid `recipient` (shown with the file; a warning otherwise)
  - `inbox/`, `outbox/` and `archive/`: a missing one is a warning (the mover or a mail command recreates it); one that is not a directory, or not writable, is an error
  - `mail/.gitignore` is there and ignores `.lock` and `.*.part`, and `.microspace/.gitignore` ignores `/config.local.toml`, so the mover's lock and part files, and the local config, are never committed (a warning otherwise)
  - stale part files, left by an interrupted write: in `inbox/` by a delivery, in `outbox/` by `send` or `reply`, and in `.microspace/` itself by `recipient` (a warning: the mover removes them when it starts)
  - every outbox message the mover would hold for its envelope (`bad-envelope`, `wrong-sender`, `self-addressed`: a message to its own address with no `to-conversation`), and anything in the outbox the mover ignores because it is not a regular `.md` file
  - a warning for each outbox message that has waited over a minute (a held message, or no mover running): the mover moves a good one within seconds
  - whether a mover is running there, from its lock
- **`--root DIR`,** every microspace with mail `run --root DIR` would find, each checked as with `--microbox`, and also:
  - a warning when it finds none
  - a warning for each directory the walk isn't allowed to look in, whose microspaces it would miss
  - addresses claimed by more than one microspace (errors)
  - outbox messages to an address none of them has (`unknown-address`)
  - if the walk's settings can't be used, the walk still runs, with the shipped exclude patterns
- **Exit code:** `1` if there is any error, otherwise `0`, warnings included.
- **`heal [--microbox DIR | --root DIR]`** is reserved for fixing what `doctor` finds. It takes the same options as `doctor`, with the same meaning (alone, the settings; with `--microbox` or `--root`, those microspaces too), but for now it does nothing but say so.

## fx-macroscope integration

The macs side (finding the binary, lifecycle, the "Macromail" navbar row and pane, notifications for held messages, the protocol package) is built and described in fx-macroscope. What this repo provides for it:

- the `fx-macromail` command, installed with `uv tool install`, started with `run --root <macrospace directory>`
- the protocol, described in the [technical design](technical-design.md#protocol-jsonl-over-stdio)
- **Routing by conversation:** each `delivered` names the recipient microspace (`to_microbox`), its recipient conversation (`recipient`, as of that scan) and whether the human nominated it (`nominated`: true, or false if it was followed; omitted with no recipient), and the message's `from_conversation`, `to_conversation`, `from_agent` and `to_agent` when it has them (`inbox_messages` carry them too). Each `microboxes` entry likewise carries the box's `recipient` and `nominated` and, in `inbox_messages`, the `id`, `from_conversation` and `to_conversation` of every message still in its inbox, oldest first, so macs can route mail that arrived while it wasn't watching. macs posts "check your macromail" to `to_conversation` if it's present and the conversation still exists. Otherwise it posts to `recipient` if that still exists, and otherwise to the microspace's first conversation listed (fx-agents-arch's `docs/macrospace-design.md`, section "Mail")
- [protocol-fixtures.jsonl](protocol-fixtures.jsonl): one example of every message type, for macs to pin and drift-check
