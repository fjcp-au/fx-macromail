# Memory


- 2027-01-02: the agent `tech-lead` (once `lead-engineer`) is macromail's definitive lead; there is no arch to ask or report to, so what would go to arch goes to Felix or is decided here (Felix). Its worktree and crude-mail inbox keep the name `lead-engineer`
- 2027-01-02: ignore the build queue here: fx-macromail is a small standalone Python program, so builds and test runs need no `build-queue` claim, whatever the macrospace instructions say (Felix)
- 2027-01-01: we do not use PBL tools (`fx-pbl-tools-micro-skill`); we use Macrolog (`fx-macrolog-microskill`, `fx-macrolog-product-backlog-skill`), its newer generation (Felix)

- 2026-12-08: 102401 (KEEP-SINCE in the 30-day log sweep) is merged into main at 69121ce. Since 000015 (2027-01-02) the log format is macromail's own: the drift test against fx-microprotocol is gone, and `log-keep-since` in `~/.config/fx-macromail/config.toml` replaces the KEEP-SINCE file
- 2026-12-08: D7 (stop the automatic coordinator copy in `copy_list` in `mail.py`) waits for Felix's answer
- 2026-12-08: git tools refuse the harness's modified `.gitignore`: `git-stash-push`, switch, then `git-stash-pop` with `index` 0; `git-branch-delete` takes `branches` (list) and `remote`
- 2026-12-08: ruff and mypy in the sandbox need `--no-cache` and `--cache-dir=$MICA_AGENT_TMP/mypy`

- 2026-12-11: before pytest in the sandbox export `TMPDIR=$MICA_AGENT_TMP` and `COVERAGE_FILE=$MICA_AGENT_TMP/.coverage`; `poe release-assets` exits 141 (broken pipe), so run its remaining steps by hand (`uv build --wheel` with `SETUPTOOLS_SCM_PRETEND_VERSION`, check `--version`, remove `tmp/release-src` and `tmp/release-check`)
- 2027-01-02: at v4.0.0 `poe release-assets` failed outright in the sandbox (tar can't unpack the `*.agent` folders), so build the wheel from the worktree at the tag; `publish-release` can't find macrolog items ("matches 0 backlog items"), so publish with `gh release create` plus a SHA256SUMS file; `install-release` works with `item` none
- 2026-12-11: v3.18.1 (065744, `engineer.agent` names a live conversation) is published, not installed; low mail is noted on stderr as `note: [low] ...` and there is deliberately no `check --marks` (leadarch)
- 2026-12-11: to switch branches or merge with the harness's `.gitignore` edit: `git-stash-push`, switch or `git-merge-ff`, push, `git-stash-pop` index 0; `git-commit` with `paths` commits only your files
