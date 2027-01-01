---
created: 2027-01-02 00:49:14+11:00
prio: top
type: enh
rels:
  prereqs: [000002]
---

# post-office-and-registration

The post office and who's who: init (new and upgrade, adding missing settings), the settings with no defaults, addresses and their rules, register, the identity file and its lookup, whoami, aliases. Design: docs/functional-design.md and docs/technical-design.md (247df9a).


## Plan

- 2027-01-02 08:55:44+11:00: Done: post office, init, register, identity file on branch standalone (not yet merged or released: that is 000010); code and test reviews passed (reviewer, crude mail), human review not needed (Felix); build and smoke test of the installed wheel passed 2027-01-02, watch included
