---
created: 2027-01-02 10:52:21+11:00
prio: none
type: enh
---

# homebrew-install

Felix 2027-01-02 10:51: install macromail with Homebrew, consistent with macrolog: a formula in the private tap fjcp-au/homebrew-tap (the release wheel in a virtualenv of Homebrew's python@3.14), the README's Install section as macrolog's, and the releasing docs to match. requires-python must widen from ==3.14.3 to >=3.14,<3.15 (Homebrew's is 3.14.11), so it needs a release, 4.0.1.


## Plan

- 2027-01-02 11:00:39+11:00: Shipped 2027-01-02: v4.0.1 published, fx-macromail formula in fjcp-au/homebrew-tap (4a578c3), uv install removed, brew-installed; code and test reviews passed. fx-microskills' fx-agents-install still installs macromail with uv: told Felix
