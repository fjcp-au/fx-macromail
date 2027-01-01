---
created: 2027-01-02 10:16:18+11:00
prio: top
type: imp
---

# log-settings-user-config

- **What:** macromail's log settings move into a user config file, `config.toml` in the XDG config folder's `fx-macromail/` (`~/.config/fx-macromail/config.toml`)
  - the log level and the days to keep logs leave each post office's `config.toml`
  - the log cut-off date (today the `KEEP-SINCE` file beside the logs folder) becomes a setting in the same file
- **Why:** there is one log folder per user, not one per post office, so two post offices could ask for different keep days on the same folder (Felix, 2027-01-02 10:13 to 10:15+11:00: "I'd rather have a config.toml"; yes to moving all the log settings)
- **Also:** the log format is macromail's own now (Felix: "the log format that makes most sense for it"), so the test that it matches fx-microprotocol's copy goes
- **Priority:** top (Felix)


## Plan

- 2027-01-02 10:22:42+11:00: code done: log settings in the user's config.toml, KEEP-SINCE file gone, drift test gone; 474 tests pass, 100% coverage; docs in progress
- 2027-01-02 10:23:39+11:00: code and docs committed on standalone; review asked of the reviewer; human review not needed (Felix)
- 2027-01-02 10:27:51+11:00: review: one finding (folder name typed in three places), fixed in b72bd71; focused re-review asked
- 2027-01-02 10:31:28+11:00: Done: log settings in ~/.config/fx-macromail/config.toml, KEEP-SINCE file and fixture drift test dropped (8f473cd, review fix b72bd71) on branch standalone (not yet merged or released: that is 000010); code and test reviews passed (reviewer, crude mail), human review not needed (Felix); build and smoke test of the installed wheel passed 2027-01-02
