# fx-macromail technical design

How standalone fx-macromail works inside.

- **What it does** is in the [functional design](functional-design.md); this document links to it rather than repeating it
- **Status:** the design (backlog macroitem 000002), which the code follows
- **The previous design,** tied to MICA's microspaces, is in git history up to commit `2040f6e`


## Language and dependencies

- **Python 3.14, standard library only** (`tomllib`, `pathlib`, `os`, `fcntl`, `fnmatch`, `secrets`, `shlex`, `subprocess`, `signal`)
- **No third-party runtime dependencies**
- **No file system events:** `watch` polls, since the standard library has no watcher
  - listing a few hundred inboxes once a second costs almost nothing
- **Built with hatchling and hatch-vcs:** the version comes from the git tag, written to `src/fx_macromail/_version.py` (git-ignored)


## Modules

| Module          | Responsibility                                                                                                                               | From the old code                           |
| --------------- | -------------------------------------------------------------------------------------------------------------------------------------------- | ------------------------------------------- |
| `__main__.py`   | the CLI: parsing, the startup data check, exit codes                                                                                         | rewritten                                   |
| `deadline.py`   | the one-shot commands' deadline: the timer, and the stacks written to `deadline.log` on expiry                                               | moved out of `__main__.py`                  |
| `postoffice.py` | `PostOffice`: finding it (`--post-office`, the identity file, the XDG default), `init`, its settings, mailboxes by address, the mailbox walk | new                                         |
| `config.py`     | the file formats: the post office's settings, the user's log settings, `mailbox.toml`, the identity file; reading and checking each          | rewritten                                   |
| `install.py`    | making a config file from its shipped copy, or appending the settings it lacks: the post office's and the user's alike                       | new, moved out of `postoffice.py`           |
| `userconfig.py` | the user's `config.toml`: its log settings, the shipped ones, and `init` making or upgrading it                                              | new                                         |
| `address.py`    | validating an address, its folder path, reserved parts, shell-style matching                                                                 | new, replacing `addresses.py`               |
| `identity.py`   | `Identity`: reading, writing and finding the identity file                                                                                   | new                                         |
| `mailbox.py`    | `Mailbox`: registration, aliases, its folders, the inbox lock                                                                                | new, replacing `microbox.py`                |
| `mail.py`       | `send`, `reply`, `check`, `read`, `keep`, `archive`; message ids and texts                                                                   | rewritten                                   |
| `envelope.py`   | the flat front matter parser, with the new keys                                                                                              | kept, keys changed                          |
| `presence.py`   | `Presence`: reading, writing and expiry, the note after a send                                                                               | new                                         |
| `times.py`      | parsing WHEN (a date-time with offset, or a duration) and showing a time in local time                                                       | new                                         |
| `watch.py`      | `Watcher`: the polling loop, new-message detection, running the command                                                                      | new, replacing `scanner.py` and `runner.py` |
| `traffic.py`    | the traffic report, reading the mailboxes                                                                                                    | kept, its source changed                    |
| `doctor.py`     | the `doctor` checks over the post office                                                                                                     | rewritten                                   |
| `datacheck.py`  | `--check-data` and the startup refusal                                                                                                       | rewritten                                   |
| `files.py`      | `link_new()` (written whole, never overwritten), `replace_whole()`, `is_message()`                                                           | kept                                        |
| `log.py`        | macromail's plain log                                                                                                                        | kept, its folder and settings changed       |
| `templates.py`  | reading shipped files and filling placeholders                                                                                               | kept                                        |
| `skill.py`      | `get_skill()`: the macroskill that `--skill` prints                                                                                          | new                                         |
| `shipped/`      | `config.toml` (the post office's settings), `user-config.toml` (the user's), `skills/fx-macromail-macroskill/`                               | rewritten                                   |

- **Removed:** `settings.py`, `macrospace.py`, `discovery.py`, `microbox.py`, `box.py`, `routing.py`, `deliverer.py`, `scanner.py`, `runner.py`, `protocol.py`, `confined.py`, `tomltext.py`, `addresses.py`
- **Also removed:** `docs/protocol-fixtures.jsonl` and `examples/`, which are in the old format


## Files on disk

- **Every file macromail owns opens with `format` and `version`**
- **Any other format or version is refused,** and `--check-data` lists it

| File                     | `format`                  | Other keys                                                                        |
| ------------------------ | ------------------------- | --------------------------------------------------------------------------------- |
| `postoffice/config.toml` | `fx-macromail-postoffice` | the settings in the functional design's [Settings](functional-design.md#settings) |
| the user's `config.toml` | `fx-macromail-user`       | the settings in the functional design's [Settings](functional-design.md#settings) |
| `mailbox.toml`           | `fx-macromail-mailbox`    | `address`, `registered` (date-time with offset), `alias-of` (only on an alias)    |
| `presence.toml`          | `fx-macromail-presence`   | `state`, `since`, `until` (date-times with offset)                                |
| the identity file        | `fx-macromail-identity`   | `address`, `post-office` (optional, an absolute path)                             |

- **All are version 1**
- **The settings are all required:** `config.load()` raises a `ConfigError` naming the missing key and the file
- **The code has no defaults:** `init` loads each shipped file through the same reader, before it copies it
- **`log-keep-since` is optional,** not defaulted: left out, no files are held past `log-keep-days`
- **`files.link_new()`** writes a file that must not exist yet: `mailbox.toml`, the identity file, messages
- **`files.replace_whole()`** writes one that replaces an old one: `presence.toml`, a message marked kept
- **Both** write a dot-named part file, `fsync` it, then link or rename it into place


## The post office

- **Which one:** the order is in the functional design's [The post office](functional-design.md#the-post-office)
  - an `XDG_DATA_HOME` that is not absolute counts as unset
- **A post office** is a folder holding `config.toml` of the right format and `mailboxes/`
  - anything else is a `PostOfficeError` naming `init`
- **`init` on a new folder** makes it and `mailboxes/`, then links the shipped `config.toml` in with `link_new()`
- **`init` on an existing post office** adds each setting the shipped `config.toml` has and the post office's lacks
  - it appends the shipped line, as text, since the standard library can't write TOML
  - it reports each on stderr and changes nothing else
  - so the installer only ever runs `init`, for a new install or an upgrade
- **`init` does the same for the user's `config.toml`,** through the same `install.install()`
  - an XDG_CONFIG_HOME that is not absolute counts as unset
  - a commented line in a shipped file is no setting, so the optional `log-keep-since` is never appended
- **`watch.lock`** in the post office is held by the running `watch` (see [Watching](#watching))


## Addresses and mailboxes

- **`address.validate()`:** parts split on `/`, each matching `[a-z0-9][a-z0-9-]*`
  - no part is `inbox`, `sent` or `archive`, and none is empty
- **`address.folder(postoffice, address)`** is `mailboxes/` joined with the parts
  - a valid address has no `.`, so it can't leave `mailboxes/`
- **Registering** makes the mailbox first and claims it last, so a half-made mailbox is never registered:
  1. refuse if the identity file already exists (and, as an early, friendlier error, if `os.access` says its folder can't be written)
  2. make the mailbox's folder and its `inbox/`, `sent/` and `archive/` with `os.makedirs(exist_ok=True)`
     - a folder that already exists, as the parent of other mailboxes or from a failed register, is fine
  3. claim the name: link `mailbox.toml` in with `link_new()`
     - if the name is taken, it fails with `FileExistsError`, reported as "taken"
     - so when two register one name at once, exactly one wins
  4. write the identity file with `link_new()`
     - if that fails, unlink the `mailbox.toml` just claimed, so the name is free again
     - the folders stay, with any mail that reached them
- **An alias** has its own steps:
  1. load the caller's identity: `alias-of` is always the caller's own address, registered and not an alias
  2. validate ALIAS and make its folder with `os.makedirs(exist_ok=True)`
  3. claim it: link a `mailbox.toml` with `alias-of` in with `link_new()`
  - an alias has no mail folders and no identity file
- **The mailbox walk** (`PostOffice.all_mailboxes()`): `os.walk` over `mailboxes/`, not following links
  - it yields a `Mailbox` for each folder holding a `mailbox.toml` that is not a link
  - `mailbox.registration()` says whether it is an alias
  - it doesn't enter `inbox`, `sent` or `archive` folders
  - `watch`, `check`, `traffic` and `doctor`'s folder checks skip aliases
- **Matching:** `fnmatch.fnmatchcase(address, pattern)`, whose `*` also matches `/`
- **Links:** a mailbox folder or mail folder that is a symbolic link is refused (`os.lstat`), and `doctor` reports it
  - agents can't write the post office, so this guards against accidents, not attacks


## Identity

- **`identity.find(start)`** walks up from `start` to `/`, returning the first `.macromail` that is a regular file
- **`--identity FILE`** skips the walk
- **The mail commands check** that the identity's address is registered and not an alias before acting


## Messages

- **One `datetime.now(UTC)`** makes both the id's time and `created`, so they always agree
- **The id:** that time as `%Y%m%dT%H%M%SZ`, `-`, and `secrets.token_hex(2)`
- **Name order is time order, to the second:** messages sent in the same second sort in no set order, which is accepted
  - `traffic` orders them by `created`, then `thread-length`, so a reply sent in its parent's second is still the later
- **A message and its copies share one id,** each in its own mailbox, so `traffic` counts it once
- **Choosing the id:** one free in every target inbox and archive and in the sender's `sent/`
  - a race that takes it in the recipient's inbox, before anything is written, makes `send` choose again
  - one that takes it later fails only that delivery, reported as not made
- **The envelope:** `message_text()` writes the keys in a fixed order, each only when it applies, aligned at the longest key
  - the order: `from`, `to`, `created`, `priority` (when not normal), `no-reply-needed`, `cc`, `copy-of`, `in-reply-to`, `thread-length`, then the `--header` keys
  - then the content, ending in a newline
- **`--header`:** its rules are in the functional design's [Messages](functional-design.md#messages)
- **`Envelope`** reads `priority`, `no-reply-needed`, `kept`, `cc`, `copy-of`, `in-reply-to`, `thread-length` and the subject
  - a `priority` other than `critical` or `urgent` is normal
  - the old keys (`urgent`, `low`, `auto`, the conversation and agent keys) are plain extra keys now


## Sending

1. load the caller's identity and mailbox, and the target mailbox (an alias resolved once, with a note)
2. build the copy list: each `--cc` once, aliases resolved, the recipient dropped; your own address is refused
3. check it all before writing anything: the content is not empty, and every target is registered, not an alias-only name, and not the caller
4. choose the id, as above
5. `link_new()` into the recipient's inbox, then each copy into its inbox, then the message into the sender's `sent/`
6. read the recipient's presence and print the note when it applies

- **The content** is read from `--input FILE`, or stdin when it is absent or `-`, for `send` and `reply` alike
- **If the first write fails** (the recipient's inbox): nothing is delivered, nothing goes in `sent/`, and `send` exits 1
- **If a later write fails:** what was written stays, `sent/` is still written, stderr names what was delivered and what wasn't, and `send` exits 1
- **`reply`:**
  1. finds the original in the inbox, then the archive, then `sent/`
  2. works out the recipient and the thread length
  3. refuses past `thread-limit`, counted from the message replied to (a reply to an earlier message of a thread counts from there)
  4. unless `--force`, refuses an `--input` file whose mtime is before the original's `created`
  5. sends as above


## Reading and filing

- **`check`** lists the inbox with `files.is_message()`, sorted by name, and reads each envelope
  - it puts `no-reply-needed` messages last
  - it notes critical and urgent ones on stderr
  - an unreadable envelope is listed with the others
- **`read`** looks in the inbox, then the archive, then `sent/`, and prints the file as UTF-8
- **`keep` and `archive`** hold an exclusive `flock` on the inbox folder while they work, so neither recreates a message the other moved
- **`keep`** rewrites the message with `kept: true` through `replace_whole()`
- **`archive`** links `inbox/ID` into `archive/`, then unlinks the inbox copy
  - an archive file already there that is identical, or differs only by `kept`, just drops the inbox copy
  - a different one gets the inbox copy linked as `ID.clash-N.md`


## Presence

- **`presence set`** parses `--until` as described in the functional design's [Times](functional-design.md#times)
- **`since`** is kept from the old file when the state is the same, else now
- **`Presence.known(now)`** is false once `now` is past `until`
  - readers then show the last state and `until`
- **An unreadable presence file** is treated as no presence, and `doctor` reports it


## Watching

- **One watcher per post office:** `watch` holds an exclusive `flock` on `watch.lock` in the post office
  - a second one exits 1, saying another is running
- **`Watcher`** runs until SIGTERM or SIGINT
- **Every `watch-interval` seconds** it walks the mailboxes and lists each inbox with `files.is_message()`, so part files are never new
- **New means not seen:** it keeps, per mailbox, the ids seen in the last pass
  - an id present now and not then is new
  - its first pass sees nothing, so every message already waiting is new
  - a message marked `kept` is never run, and one gone before it is read is skipped
  - an inbox that can't be listed keeps its ids from the last pass, so its old mail isn't new when it can be listed again
  - it is warned once when it starts failing, and logged at info when it recovers
- **The command:** `shlex.split(COMMAND)` plus the address, the id, the priority and the message's path
  - run with `subprocess.Popen` in a session of its own, stdin `/dev/null`, one at a time
  - past `watch-timeout`, its whole process group is killed, so what it started stops too
  - an empty COMMAND is refused
  - a stop waits for the command in hand, then ends the pass
  - within a pass, critical messages first, then urgent, then normal, oldest first within each
  - a message whose envelope can't be read is run as normal, and logged
- **A command that fails or times out** is logged at warning
  - the message isn't retried, since the agent will find it at its next check
- **A mailbox registered while it runs** is found at the next pass; one that goes away is forgotten


## Logging

- **`log.py` is macromail's own:** its line format, file names and rotation started as the suite's (fx-microprotocol's `docs/logging.md`), and no longer track it
  - the line: local time with offset, level, `pid N`, `agent ADDRESS` when known, the module, then the text; a line over 64 KiB is cut
  - the files: one per day, named for its first line's time, a new one at local midnight or 10 MiB, with `current.log` linked to the newest
  - writers share the folder under a lock file, so `watch` and one-shot commands write the same files
  - `tests/fixtures/log/` holds the examples the tests check against
- **Old files:** the writer that starts a new file deletes those older than `log-keep-days`, unless their day ends after `log-keep-since`
  - both come from the user's `config.toml`, read once at the start
- **The folder:** in the functional design's [Logs](functional-design.md#logs)
- **Every command logs,** since under MICA they run through safe scripts outside the sandbox
  - the line's agent field is the caller's address
  - a command with no identity (`init`, `register`) leaves the field out, as the shared format does
  - a write that fails is dropped, never an error
  - only `watch` passes `echo`, so a one-shot command's stderr holds only what agents need to read
- **The deadline:** every command but `watch`, with stdin not a terminal, arms a timer of `deadline` seconds
  - on expiry it appends every thread's stack to `deadline.log` in the log folder and exits 1
  - if that can't be opened, the stacks go to stderr
  - a failure to record still exits 1
- **Whose settings:** `init`, `doctor` and `--check-data` take the log settings from the shipped `user-config.toml` and the deadline from the shipped `config.toml`
  - the files may not exist, or may be what is being checked
  - every other command takes the user's log settings and the post office's deadline


## Traffic

- **`Traffic.from_office()`** reads every non-alias mailbox's inbox, sent and archive, keyed by sender and id, since two senders may share an id
  - a `copy-of` copy is no traffic of its own
  - an unreadable registration or message is a warning, never a failure
- **A reply's parent** is the message of that id its sender was party to (sent, received or copied), preferring one its recipient was party to too
  - a parent no mailbox holds still names the thread
  - a loop is named by its lowest key
- **`--match`** narrows the messages and the addresses shown, never the registered addresses a thread's state is judged against
- **A thread's state** comes from where the newest message's recipient holds it: inbox, archive, no mailbox now, or not found
- **`--svg`** pipes the DOT text through Graphviz's `dot -Tsvg`; with no `dot` on the PATH it prints the DOT text and a note


## Doctor

- **Each check carries on** past what it finds, so one run reports everything; nothing is created or changed
- **Strays:** an `os.walk` over `mailboxes/`, entering only mailboxes and the folders on the way to one
  - any other folder is a stray, and so is a reserved name outside a mailbox
  - a symbolic link is reported and not entered
  - so is a folder whose `mailbox.toml` is a symbolic link
- **Part files:** dot-named `.part` files in the post office's root, each mailbox folder and each mail folder
- **What the start-up check refuses is an error:** an unreadable message, and a presence file in another format
- **A presence file that can't be opened** is a warning, since the start-up check leaves it to the command
- **A message filed away** between listing its folder and reading it is no finding, here or in `--check-data`


## Data checks

- **`--check-data`** reads the user's `config.toml`, the post office's, every `mailbox.toml` and `presence.toml`, the identity file in use, and every message's envelope
  - it prints a JSON line for each in another format, and exits 2 if it couldn't open one
  - each file is opened before it is parsed, so one it can't open is told apart from one in another format
- **`doctor` and `--check-data`** start on neither the identity file nor the settings, which are what they check
  - the identity file is found as usual, and its `post-office` used only if it can be read
  - the log and the deadline take the shipped settings, as in [Logging](#logging)
- **The start-up check:** every other command parses the settings and the identity file, and stops on either
  - the mail commands also check the caller's `mailbox.toml`, `presence.toml` and inbox, and refuse to start on a file in another format
  - what can't be opened is left to the command itself
  - so a `check` stays cheap; sent and the archives are left to `--check-data`


## AI skill

- **Built like macrolog's:** the same names, layout and output, so the two tools' skills install and read alike
- **The macroskill** (`fx-macromail-macroskill`, the full skill) **ships inside the package,** under `shipped/skills/`, so it always matches the installed version
- **`--skill`** prints it and exits `0`, before any post office, identity or settings are read
- **`get_skill()`** reads the skill folder with `importlib.resources`, `SKILL.md` first, then any other files in sorted order, each under a divider naming the file
- **`docs/fx-macromail-microskill/SKILL.md`** is the microskill: the stub installed into an agent's skills, telling it to run `macromail --skill`


## Changing over

- **The new version drops the mover and its feed,** which FXMacroscope and every agent's current `fx-macromail` use
- **So the order is:**
  1. FXMacroscope's watcher task and the MICA safe scripts are ready first (000001's "Needs other repos")
  2. then this release, the installer's `init`, and the archiving of the old `.microspace/mail/` folders, all in one install


## Tests

- **Hermetic:** each test gets its own post office under a temporary folder, through `--post-office`, and its own identity files
  - `HOME` is a temporary folder with no XDG variables set, and holds the shipped user config
- **Gated at 100% coverage,** as today
- **The harness patch** in `tests/conftest.py` (`routing.ask_mica`) goes with `routing.py`
