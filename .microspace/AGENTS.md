# Microspace-level instructions for AI agents


## What this repo is

- `fx-macromail` is the mover for macromail: a background process (started by fx-macroscope) that delivers each outbox message to its recipient's inbox; it also provides the `fx-macromail` command agents use (`check`, `read`, `send`, `reply`, `archive`, ...)
- Design docs: `README.md`, `docs/functional-design.md`, `docs/technical-design.md`; keep them in sync with the code


## Working here

- Run Python only through `uv run` (`uv run pytest -p no:cacheprovider`, `uv run ruff check src tests`, `uv run mypy src tests`)
- The tests are hermetic (`tests/conftest.py` patches `routing.ask_mica`) and gated at 100% coverage
- The version comes from the git tag (hatchling with hatch-vcs); release chain: `git-tag`, `git-push`, `uv run poe release-assets X.Y.Z`, `publish-release`, `install-release`
- Fresh-install design: the program reads only the current format of its data and never migrates; `--check-data` finds what it can't read, and the installer archives it
- Conversations come only from `fx-microharness --list-convos --json`


## Sandbox quirks

- `git-switch` and `git-merge-ff` refuse a tree that is dirty only with the untracked inbox dir; use `run-shell` with `unsandboxed: true` and git directly when a human can approve it
- Heredocs are refused; write temp files with `write-file` under `tmp/`
