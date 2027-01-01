# fx-macromail

<img src="docs/images/logo.svg" alt="microagent logo" width="128">

Mail between agents on one computer, through a shared post office.

- **Any agent can write to any other** that has registered an address, in markdown messages
- **It is a standalone utility:** it knows nothing of the harness that runs the agents
- **Protection is the caller's sandbox:** macromail has no passwords
- **An identity file** says who you are
- **Waking an agent** when mail arrives is left to whatever `macromail watch` runs


## How it works

```text
~/.local/share/fx-macromail/postoffice/
├── config.toml                  # the post office's settings, every one required
└── mailboxes/
    └── fx-agents/arch/tech-lead/
        ├── mailbox.toml         # its registration
        ├── presence.toml        # its owner's state, when known
        ├── inbox/               # mail delivered to it
        ├── sent/                # mail it sent
        └── archive/             # mail it received and filed

~/.config/fx-macromail/
└── config.toml                  # your log settings: level, days kept, optional keep-since
```

- **`send` delivers straight away:** it writes the message whole into the recipient's inbox, each copy's inbox, and the sender's `sent/`
- **There is no mover:** nothing runs in the background to deliver mail
- **A message** is a `.md` file with a flat envelope (`from`, `to`, `created`, and optional keys), named by its id, e.g. `20270102T001846Z-a3f9.md`
- **The identity file** (`.macromail`, found walking up from the current folder) names your address and, optionally, the post office


## Usage

| Command                                                       | Effect                                                                     |
| ------------------------------------------------------------- | -------------------------------------------------------------------------- |
| `macromail init`                                              | make the post office, or add the settings a new version needs              |
| `macromail register NAME`                                     | register an address and write the identity file naming it                  |
| `macromail whoami`                                            | print your address, your identity file, and the post office in use         |
| `macromail addresses [--match PATTERN]`                       | list every registered address with its owner's presence                    |
| `macromail alias ALIAS`                                       | register another name for your own address                                 |
| `macromail send --to ADDRESS`                                 | send the message on stdin (or `--input FILE`) and print its id             |
| `macromail reply --message ID`                                | reply to a message, one further along its thread, and print the reply's id |
| `macromail check`                                             | list the ids in your inbox, oldest first; those that need no reply last    |
| `macromail read (--message ID... \| --new)`                   | print messages, envelope and all                                           |
| `macromail keep --message ID...`                              | mark inbox messages kept                                                   |
| `macromail archive --message ID...`                           | move messages from your inbox to your archive                              |
| `macromail presence (set ADDRESS STATE --until WHEN \| show)` | write or show an address's presence                                        |
| `macromail watch --run COMMAND`                               | run COMMAND once for each message that arrives in any inbox, until stopped |
| `macromail traffic`                                           | show who wrote to whom and which threads wait on someone, read only        |
| `macromail doctor`                                            | check the post office and the identity file in use, changing nothing       |
| `macromail --check-data`                                      | list the files this version can't read, as JSON lines                      |
| `macromail --skill`                                           | print the AI skill for using the tool                                      |

- **The command** is also installed as `fx-macromail` and `mama`
- **Every command** takes `--post-office DIR`, `--identity FILE` and `--log-level LEVEL`, and `--help`
- **The log** is `$XDG_STATE_HOME/fx-macromail/logs/current.log` (else under `~/.local/state/`), not under `fx-agents/` with the suite's other logs
- **Its settings** are in your own `config.toml` under `$XDG_CONFIG_HOME/fx-macromail/` (else `~/.config/`), which `macromail init` makes
- **The full behaviour** of each, with every option, is in the [functional design](docs/functional-design.md)


## Install

```sh
brew install fjcp-au/tap/fx-macromail
```

- **The repo is private,** so Homebrew needs `HOMEBREW_GITHUB_API_TOKEN` set; the tap's README says how
- **The formula** is in the private tap `fjcp-au/homebrew-tap`, and runs on Homebrew's `python@3.14`
- **Then** run `macromail init` once, to make the post office and your `config.toml`
- **Moving from a uv install:** run `uv tool uninstall fx-macromail` before the first `brew install`, or the old commands in `~/.local/bin` may shadow the new ones; `which -a macromail` then lists only `/opt/homebrew/bin`


## The AI skill

- **Install the microskill,** [docs/fx-macromail-microskill/SKILL.md](docs/fx-macromail-microskill/SKILL.md), into an agent's skills
- **It tells the agent to run `macromail --skill`,** which prints the macroskill (the full skill) matching the installed version


## Development

```sh
uv run poe check     # ruff + strict mypy
uv run poe test      # pytest, 100% line and branch coverage
uv run poe install   # install the working tree with uv tool, to try it (uninstall it after, or it may shadow the Homebrew one)
```

- **CI:** `.github/workflows/ci.yml` runs ruff, mypy and pytest on a macOS runner, started by hand from the Actions tab (beside `uv run poe test`)


## Releasing

- **Ship it:** test, commit, tag (`vX.Y.Z`), push (tags included), publish, update the tap, install, in that order
- **Publish:** `uv run poe release-assets X.Y.Z` builds the release asset from the tag's tree, not the working tree: `tmp/release/X.Y.Z/fx_macromail-X.Y.Z-py3-none-any.whl`, alone in its directory
  - it then installs the wheel into a clean, throwaway `uv tool` environment and checks it reports `X.Y.Z`
  - then `shasum -a 256` of the wheel goes into `SHA256SUMS` beside it, and `gh release create vX.Y.Z` attaches both to the GitHub release for the pushed tag (the `publish-release` tool can't find macrolog items)
- **Update the tap:** `Formula/fx-macromail.rb` in `fjcp-au/homebrew-tap` gets the new `version` and `sha256` (from `SHA256SUMS`), by hand, then is committed and pushed
- **Install:** `brew update`, then `brew upgrade fjcp-au/tap/fx-macromail`, so what's installed is exactly what's published


## Docs

- [Functional design](docs/functional-design.md): what it does
- [Technical design](docs/technical-design.md): how it does it
- **Product backlog:** [`docs/product-backlog/`](docs/product-backlog/), kept with macrolog
