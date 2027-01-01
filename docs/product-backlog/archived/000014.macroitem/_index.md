---
created: 2027-01-02 08:50:31+11:00
prio: top
type: bug
---

# traffic-no-reply-needed-waits

- **What:** `macromail traffic` lists a thread as waiting when its newest message is marked `no-reply-needed`, e.g. "alice waiting on bob" for a report bob needn't answer
- **Found:** in the build test of 000003 to 000009 (2027-01-02); the behaviour predates them, as `traffic.py` on main never reads `no-reply-needed`
- **Likely fix:** a thread whose newest message needs no reply waits on nobody; it is settled, like an archived one
- **Design:** the functional design's traffic section says the newest message's sender waits on its recipient, so it changes too
- **Priority:** Felix's to set; suggested low


## Plan

- 2027-01-02 10:15:07+11:00: Felix set the priority to top (2027-01-02 10:14+11:00)
- 2027-01-02 10:16:23+11:00: 001 is the one microitem made at filing; the implement defaults 002 to 008 replace it
- 2027-01-02 10:31:27+11:00: Done: traffic treats a thread whose newest message needs no reply as settled (1cc2bd1) on branch standalone (not yet merged or released: that is 000010); code and test reviews passed (reviewer, crude mail), human review not needed (Felix); build and smoke test of the installed wheel passed 2027-01-02
