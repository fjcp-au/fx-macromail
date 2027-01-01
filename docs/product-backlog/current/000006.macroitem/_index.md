---
created: 2027-01-02 00:49:15+11:00
prio: top
type: enh
rels:
  prereqs: [000004]
---

# watch-command

macromail watch --run COMMAND: polling every watch-interval, one watcher per post office (watch.lock), the start sweep skipping kept mail, critical then urgent then normal, watch-timeout, no deadline. Design: docs/functional-design.md and docs/technical-design.md (247df9a).


## Plan

- 2027-01-02 08:55:44+11:00: Done: watch command on branch standalone (not yet merged or released: that is 000010); code and test reviews passed (reviewer, crude mail), human review not needed (Felix); build and smoke test of the installed wheel passed 2027-01-02, watch included
