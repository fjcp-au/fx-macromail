---
created: 2027-01-02 00:49:15+11:00
prio: top
type: tidy
rels:
  prereqs: [000004, 000006]
---

# remove-harness-ties

Remove the mover and everything tied to MICA and microspaces: settings, macrospace, discovery, microbox, box, routing, deliverer, scanner, runner, protocol, confined, tomltext, addresses, the protocol fixtures and examples, the conftest harness patch. Design: docs/functional-design.md and docs/technical-design.md (247df9a).


## Plan

- 2027-01-02 08:55:45+11:00: Done: harness ties removed (9888211, 5688ef0, a13b25e) on branch standalone (not yet merged or released: that is 000010); code and test reviews passed (reviewer, crude mail), human review not needed (Felix); build and smoke test of the installed wheel passed 2027-01-02, watch included
