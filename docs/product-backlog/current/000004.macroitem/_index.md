---
created: 2027-01-02 00:49:14+11:00
prio: top
type: enh
rels:
  prereqs: [000003]
---

# send-and-read

Direct delivery and reading: message ids, the envelope and --header, priorities, no-reply-needed, send with its checks before writing and partial-failure report, copies, reply and the thread limit, the old-reply-file guard, check, read, keep, archive. Design: docs/functional-design.md and docs/technical-design.md (247df9a).


## Plan

- 2027-01-02 08:55:44+11:00: Done: send, reply, check, read, keep, archive on branch standalone (not yet merged or released: that is 000010); code and test reviews passed (reviewer, crude mail), human review not needed (Felix); build and smoke test of the installed wheel passed 2027-01-02, watch included
