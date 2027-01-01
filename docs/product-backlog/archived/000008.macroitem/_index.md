---
created: 2027-01-02 00:49:15+11:00
prio: top
type: enh
rels:
  prereqs: [000003]
---

# logs-and-deadline

Logs move to XDG_STATE_HOME/fx-macromail/logs; log-keep-days and deadline come from the settings; the agent field is the caller's address or -. Design: docs/functional-design.md and docs/technical-design.md (247df9a).


## Plan

- 2027-01-02 08:55:44+11:00: Done: logs and deadline (592c0af; echo fix 64fc92f, 01c5579) on branch standalone (not yet merged or released: that is 000010); code and test reviews passed (reviewer, crude mail), human review not needed (Felix); build and smoke test of the installed wheel passed 2027-01-02, watch included
