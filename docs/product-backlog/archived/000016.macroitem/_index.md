---
created: 2027-01-02 10:40:48+11:00
prio: none
type: imp
---

# skills-like-macrolog

Felix, 2027-01-02 10:40+11:00: "can we get a micro skill and a macro skill consistent with the ones in macro log please and a --skill option if we don't already have it, similar to how macro log has one"

- the macroskill ships in the package under _skills/fx-macromail-macroskill/, printed by --skill the way macrolog prints its own (SKILL.md first, each file under a divider)
- the microskill, docs/fx-macromail-microskill/SKILL.md, is the stub installed into an agent's skills: it says to run macromail --skill
- --skill already exists; it changes only to match macrolog's


## Plan

- 2027-01-02 10:45:17+11:00: Done: a microskill (docs/fx-macromail-microskill) and a macroskill (fx-macromail-macroskill, printed by --skill) like macrolog's (0792a10) on branch standalone (not yet merged or released: that is 000010); code and test reviews passed (reviewer, crude mail), human review not needed; build and test of the installed wheel passed 2027-01-02. Later: the suite's fx-macromail-micro-skill (fx-microskills) overlaps the new microskill once 000010 ships
