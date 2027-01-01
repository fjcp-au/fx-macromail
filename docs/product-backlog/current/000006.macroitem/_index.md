---
created: 2027-01-02 00:49:15+11:00
prio: top
type: enh
rels:
  prereqs: [000004]
---

# watch-command

macromail watch --run COMMAND: polling every watch-interval, one watcher per post office (watch.lock), the start sweep skipping kept mail, critical then urgent then normal, watch-timeout, no deadline. Design: docs/functional-design.md and docs/technical-design.md (247df9a).
