---
created: 2027-01-02 00:49:15+11:00
prio: top
type: enh
rels:
  prereqs: [000003, 000004, 000005, 000006, 000007, 000008, 000009, 000011, 000012, 000013]
---

# standalone-release

README, the --skill text, the shipped config.toml, and the release in the changing-over order: only after FXMacroscope's watcher task and the MICA safe scripts are ready. Design: docs/functional-design.md and docs/technical-design.md (247df9a).


## Plan

- 2027-01-02 10:47:50+11:00: Felix 2027-01-02 10:46: ship now (option 1 of 3), knowing agent mail under MICA breaks until 000011-000013 land. main merged into standalone; no src/tests change since the reviewed and tested 0792a10, and 478 tests pass on the merge
- 2027-01-02 10:51:02+11:00: Shipped 2027-01-02: v4.0.0 tagged at 31b549f, origin main fast-forwarded to it, published (wheel and SHA256SUMS, with gh: publish-release can't find macrolog items), installed over 3.21.0. poe release-assets fails in the sandbox (it can't unpack the agent folders), so the wheel was built from the worktree at the tag
