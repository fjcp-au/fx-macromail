# fx-macromail technical design

How standalone fx-macromail works inside. What it does is in the [functional design](functional-design.md).

- **Status:** the target design (backlog macroitem 000002); the code still follows the previous design, as it stood at commit `2040f6e`, until the implementation macroitems land


## Language and dependencies

- **Python 3.14, standard library only** (`tomllib`, `pathlib`, `os`, `fcntl`, `fnmatch`, `secrets`, `shlex`, `subprocess`, `signal`): no third-party runtime dependencies
- **No file system events:** `watch` polls, since the standard library has no watcher; listing a few hundred inboxes once a second costs almost nothing
- **Built with hatchling and hatch-vcs:** the version comes from the git tag, written to `src/fx_macromail/_version.py` (git-ignored)


## Modules

| Module          | Responsibility                                                                                                                               | From the old code                           |
| --------------- | -------------------------------------------------------------------------------------------------------------------------------------------- | ------------------------------------------- |
| `__main__.py`   | the CLI: parsing, the startup data check, the deadline, exit codes                                                                           | rewritten                                   |
| `postoffice.py` | `PostOffice`: finding it (`--post-office`, the identity file, the XDG default), `init`, its settings, mailboxes by address, the mailbox walk | new                                         |
| `config.py`     | the file formats: the post office's settings, `mailbox.toml`, `presence.toml`, the identity file; reading and checking each                  | rewritten                                   |
| `address.py`    | validating an address, its folder path, reserved parts, shell-style matching                                                                 | new, replacing `addresses.py`               |
| `identity.py`   | `Identity`: reading, writing and finding the identity file                                                                                   | new                                         |
| `mailbox.py`    | `Mailbox`: registration, aliases, its folders, the inbox lock                                                                                | new, replacing `microbox.py`                |
| `mail.py`       | `send`, `reply`, `check`, `read`, `keep`, `archive`; message ids and texts                                                                   | rewritten                                   |
| `envelope.py`   | the flat front matter parser, with the new keys                                                                                              | kept, keys changed                          |
| `presence.py`   | `Presence`: reading, writing and expiry                                                                                                      | new                                         |
| `watch.py`      | `Watcher`: the polling loop, new-message detection, running the command                                                                      | new, replacing `scanner.py` and `runner.py` |
| `traffic.py`    | the traffic report, reading the mailboxes                                                                                                    | kept, its source changed                    |
| `doctor.py`     | the `doctor` checks over the post office                                                                                                     | rewritten                                   |
| `datacheck.py`  | `--check-data` and the startup refusal                                                                                                       | rewritten                                   |
| `files.py`      | `link_new()` (written whole, never overwritten), `replace_whole()`, `is_message()`                                                           | kept                                        |
| `log.py`        | the suite's plain log                                                                                                                        | kept, its folder changed                    |
| `templates.py`  | reading shipped files and filling placeholders                                                                                               | kept                                        |
| `shipped/`      | `config.toml` (the post office's settings), `skill/SKILL.md`                                                                                 | rewritten                                   |

- **Removed:** `settings.py`, `macrospace.py`, `discovery.py`, `microbox.py`, `box.py`, `routing.py`, `deliverer.py`, `scanner.py`, `runner.py`, `protocol.py`, `confined.py`, `tomltext.py`, `addresses.py`; `docs/protocol-fixtures.jsonl` and `examples/`, which are in the old format


## Files on disk

- **Every file macromail owns opens with `format` and `version`;** any other format or version is refused, and `--check-data` lists it

| File                     | `format`                  | Other keys                                                                        |
| ------------------------ | ------------------------- | --------------------------------------------------------------------------------- |
| `postoffice/config.toml` | `fx-macromail-postoffice` | the settings in the functional design's [Settings](functional-design.md#settings) |
| `mailbox.toml`           | `fx-macromail-mailbox`    | `address`, `registered` (date-time with offset), `alias-of` (only on an alias)    |
| `presence.toml`          | `fx-macromail-presence`   | `state`, `since`, `until` (date-times with offset)                                |
| the identity file        | `fx-macromail-identity`   | `address`, `post-office` (optional, an absolute path)                             |

- **All are version 1**
- **The settings are all required:** `config.load()` raises a `ConfigError` naming the missing key and the file; the code has no defaults
- **`init` loads the shipped `config.toml`** through the same `config.load()`, before the post office exists
- **A file is written** with `files.link_new()` when it must not exist yet (`mailbox.toml`, the identity file, messages), and with `files.replace_whole()` when it replaces an old one (`presence.toml`, a message marked kept): a dot-named part file, `fsync`ed, then linked or renamed into place


## Finding the post office

- **In order:** `--post-office DIR`; else the identity file's `post-office`; else `$XDG_DATA_HOME/fx-macromail/postoffice`, with `~/.local/share` when `XDG_DATA_HOME` is unset or not absolute
- **A post office** is a folder holding `config.toml` of the right format and `mailboxes/`; anything else is a `PostOfficeError` naming `init`
- **`init`** makes the folder and `mailboxes/`, then links the shipped `config.toml` in with `link_new()`; an existing post office is left as it is, with a note


## Addresses and mailboxes

- **`address.validate()`:** parts split on `/`, each matching `[a-z0-9][a-z0-9-]*`, none of them `inbox`, `sent` or `archive`, no empty part
- **`address.folder(postoffice, address)`** is `mailboxes/` joined with the parts; a valid address has no `.`, so it can't leave `mailboxes/`
- **Registering is claiming `mailbox.toml`:**
  1. refuse if the identity file already exists, or its folder can't be written (`os.access`)
  2. make the mailbox's folders with `os.makedirs(exist_ok=True)`: a folder that already exists only as the parent of other mailboxes is fine
  3. link `mailbox.toml` in with `link_new()`; if the name is taken, it fails with `FileExistsError`, reported as "taken", so two agents registering one name at once can't both win
  4. make `inbox/`, `sent/` and `archive/`
  5. write the identity file with `link_new()`
- **An alias** is a `mailbox.toml` with `alias-of` and no mail folders, claimed as above
  - `alias-of` is always the caller's own address, which is registered and not an alias
- **The mailbox walk** (`PostOffice.mailboxes()`): `os.walk` over `mailboxes/`, not following links, yielding each folder holding `mailbox.toml`; `inbox`, `sent` and `archive` folders are not entered
- **Matching:** `fnmatch.fnmatchcase(address, pattern)`, whose `*` also matches `/`
- **Links:** a mailbox folder or mail folder that is a symbolic link is refused (`os.lstat`), and `doctor` reports it; agents can't write the post office, so this guards against accidents, not attacks


## Identity

- **`identity.find(start)`** walks up from `start` to `/`, returning the first `.macromail` that is a regular file; `--identity FILE` skips the walk
- **The identity names an address;** the mail commands check it is registered and not an alias before acting


## Messages

- **The id:** `time.strftime("%Y%m%dT%H%M%SZ")` in UTC, `-`, and `secrets.token_hex(2)`; name order is time order, to the second
- **A message and its copies share one id,** each in its own mailbox, so `traffic` counts it once
- **Choosing the id:** one free in every target inbox and archive and in the sender's `sent/`
  - a race that takes it in the recipient's inbox, before anything is written, makes `send` choose again
  - one that takes it later fails only that delivery, reported as not made
- **The envelope:** `message_text()` writes `from`, `to`, `created`, then `priority` (when not normal), `no-reply-needed`, `cc`, `copy-of`, `in-reply-to`, `thread-length` and the `--header` keys, each only when it applies, aligned at the longest key; then the content, ending in a newline
- **`--header KEY=VALUE`:** KEY must be lowercase letters, digits and `-`, and not a key macromail writes
- **`Envelope`** reads `priority` (anything but `critical` or `urgent` is normal), `no-reply-needed`, `kept`, `cc`, `copy-of`, `in-reply-to`, `thread-length` and the subject; the old keys (`urgent`, `low`, `auto`, the conversation and agent keys) are plain extra keys now


## Sending

1. load the caller's identity and mailbox, and the target mailbox (an alias resolved once, with a note)
2. build the copy list: each `--cc` once, aliases resolved, never the sender or the recipient
3. check it all before writing anything: the content is not empty, and every target is registered, not an alias-only name, and not the caller
4. choose the id, as above
5. `link_new()` into the recipient's inbox, then each copy into its inbox, then the message into the sender's `sent/`
6. read the recipient's presence and print the note when it applies

- **A failure part-way** leaves what was written, still writes `sent/`, names on stderr what was delivered and what wasn't, and exits 1
- **The content** is read from `--input FILE`, or stdin when it is absent or `-`, for `send` and `reply` alike
- **`reply`** finds the original in the inbox, then the archive, then `sent/`, works out the recipient and the thread length, refuses past `thread-limit`, checks a `--input` file's mtime against the original's `created` unless `--force`, then sends as above


## Reading and filing

- **`check`** lists the inbox with `files.is_message()`, sorted by name, reads each envelope, and puts `no-reply-needed` messages last; critical and urgent ones are noted on stderr; an unreadable envelope is listed with the others
- **`read`** looks in the inbox, then the archive, then `sent/`, and prints the file as UTF-8
- **`keep` and `archive`** hold an exclusive `flock` on the inbox folder while they work, so neither recreates a message the other moved
  - **`keep`** rewrites the message with `kept: true` through `replace_whole()`
  - **`archive`** links `inbox/ID` into `archive/` and then unlinks the inbox copy; an archive file already there that is identical, or differs only by `kept`, just drops the inbox copy; a different one gets the inbox copy linked as `ID.clash-N.md`


## Presence

- **`presence set`** takes `--until` as a date-time with offset, or a duration (`90s`, `5m`, `2h`) from now; a `since` is kept from the old file when the state is the same, else now
- **`Presence.known(now)`** is false once `now` is past `until`; readers then show the last state and `until`
- **An unreadable presence file** is treated as no presence, and `doctor` reports it


## Watching

- **`Watcher`** runs until SIGTERM or SIGINT; every `watch-interval` seconds it walks the mailboxes and lists each inbox
- **New means not seen:** it keeps, per mailbox, the ids seen in the last pass; an id present now and not then is new; its first pass sees nothing, so every message already waiting is new, except those marked `kept`, which the first pass skips
- **The command:** `shlex.split(COMMAND)` plus the address, the id, the priority and the message's path, run with `subprocess.run(timeout=watch-timeout)`, one at a time, oldest first
  - a command that fails or times out is logged at warning; the message isn't retried, since the agent will find it at its next check
- **A mailbox registered while it runs** is found at the next pass; one that goes away is forgotten


## Logging

- **`log.py` is kept,** with the same line format, file names and rotation, taking its days kept from `log-keep-days` (fx-microprotocol's `docs/logging.md`); the fixture copy in `tests/fixtures/log/` stays byte-identical to fx-microprotocol's
- **The folder** is `logs/` under `$XDG_STATE_HOME/fx-macromail/` (else `~/.local/state/fx-macromail/`)
- **Every command logs,** since under MICA they run through safe scripts outside the sandbox; the line's agent field is the caller's address; a write that fails is dropped, never an error
- **The deadline:** every command but `watch`, with stdin not a terminal, arms a timer of `deadline` seconds; on expiry it appends every thread's stack to `deadline.log` and exits 1, as today


## Data checks

- **`--check-data`** reads the post office's `config.toml`, every `mailbox.toml` and `presence.toml`, the identity file in use, and every message's envelope, printing a JSON line for each it can't read
- **The startup check** of every other command covers only the settings, the caller's identity file and mailbox registration, and its inbox, so a `check` stays cheap; the archives are left to `--check-data`


## Tests

- **Hermetic:** each test gets its own post office under a temporary folder, through `--post-office`, and its own identity files; `XDG_DATA_HOME` and `XDG_STATE_HOME` point at temporary folders too
- **Gated at 100% coverage,** as today; the harness patch in `tests/conftest.py` (`routing.ask_mica`) goes with `routing.py`
