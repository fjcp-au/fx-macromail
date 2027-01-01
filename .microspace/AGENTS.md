# Microspace-level instructions for AI agents


## What this repo is

- `fx-macromail` is macromail, a standalone utility: mail between agents on one computer, through a shared post office
- **Its command** is `macromail`, also installed as `fx-macromail` and `mama` (`register`, `send`, `reply`, `check`, `read`, `archive`, `doctor`, ...)
- **`send` delivers at once:** there is no mover and no background process
- **Design docs:** `README.md`, `docs/functional-design.md`, `docs/technical-design.md`
- **Keep them in sync** with the code


## Working here

- Run Python only through `uv run` (`uv run pytest -p no:cacheprovider`, `uv run ruff check src tests`, `uv run mypy src tests`)
- **The tests are hermetic:** `tests/conftest.py` gives each test a home folder of its own with no XDG folders set, and a post office in a temporary folder
- **The tests are gated at 100% coverage**
- **The version** comes from the git tag (hatchling with hatch-vcs)
- **The release chain:** tag, push, `uv run poe release-assets X.Y.Z`, publish the GitHub release (`gh release create` with the wheel and `SHA256SUMS`), update `Formula/fx-macromail.rb` in the tap, `brew upgrade fjcp-au/tap/fx-macromail`; the README's "Releasing" has the details
- **Fresh-install design:** the program reads only the current format of its data and never migrates
- **`--check-data`** finds what it can't read, and the installer archives it


## Sandbox quirks

- **`git-switch` and `git-merge-ff` refuse a tree** that is dirty only with the untracked inbox dir
  - use `run-shell` with `unsandboxed: true` and git directly when a human can approve it
- **Heredocs are refused:** write temp files with `write-file` under `tmp/`
