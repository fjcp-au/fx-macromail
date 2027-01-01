---
created: 2027-01-02 08:50:31+11:00
prio: none
type: bug
---

# traffic-no-reply-needed-waits

- **What:** `macromail traffic` lists a thread as waiting when its newest message is marked `no-reply-needed`, e.g. "alice waiting on bob" for a report bob needn't answer
- **Found:** in the build test of 000003 to 000009 (2027-01-02); the behaviour predates them, as `traffic.py` on main never reads `no-reply-needed`
- **Likely fix:** a thread whose newest message needs no reply waits on nobody; it is settled, like an archived one
- **Design:** the functional design's traffic section says the newest message's sender waits on its recipient, so it changes too
- **Priority:** Felix's to set; suggested low
