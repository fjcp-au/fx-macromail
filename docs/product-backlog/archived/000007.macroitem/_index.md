---
created: 2027-01-02 00:49:15+11:00
prio: top
type: enh
rels:
  prereqs: [000004]
---

# traffic-doctor-and-data-checks

traffic, doctor and --check-data over the post office instead of microspaces, with doctor's new checks (aliases, stray folders, reserved parts). Design: docs/functional-design.md and docs/technical-design.md (247df9a).


## Plan

- 2027-01-02 08:55:44+11:00: Done: traffic, doctor and --check-data (fixes 95566db) on branch standalone (not yet merged or released: that is 000010); code and test reviews passed (reviewer, crude mail), human review not needed (Felix); build and smoke test of the installed wheel passed 2027-01-02, watch included
