---
created: 2027-01-02 00:34:21+11:00
prio: top
type: docs
---

# standalone-functional-design

Felix, 2027-01-01 23:58 to 2027-01-02 00:33: make fx-macromail a standalone utility, no longer part of the fx-agents harness, and let agents write to each other across macrospaces through one central post office. Rewrite `docs/functional-design.md` to match; the other deliverables come from it.


## Decisions agreed with Felix

- **Standalone:** macromail knows nothing of microspaces, macrospaces, MICA or FXMacroscope
- **One post office:** `~/.local/share/fx-macromail/postoffice/`, with `--post-office DIR` to use another; the folder above is free for other things
- **Mailboxes:** `postoffice/mailboxes/<address>/`, each with `inbox/`, `sent/` and `archive/`; no outbox
- **Addresses are free text, first to register gets the name;** the convention is `macrospace/microspace/agent`, e.g. `fx-agents/fx-isoscope/tech-lead`
  - the mailbox folder mirrors the name, one folder per part; `inbox`, `sent` and `archive` can't be a part
- **Every agent has its own address;** no shared microspace address, no recipient or nomination, no group addresses
- **Register:** `macromail register NAME` creates the mailbox and writes an identity file; refused if the name is taken
- **Identity file:** `macromail` finds a `.macromail` by walking up from the current folder, or takes `--identity FILE`
  - under MICA each agent's identity file lives in its own `.agent` package, which its tools can't write
- **Authentication is the sandbox, no passwords:** agents can't read or write the post office or their identity file; safe scripts wrap `macromail`, read the caller's identity file themselves, and never let an agent choose who it is
- **Direct delivery:** `send` writes straight into the recipient's inbox (hidden temp file, then rename, never overwrite), then into the sender's `sent/`; an unregistered address is refused, so nothing is held; no background mover
- **Message file names:** the UTC time plus a short random part, e.g. `20270102T001846Z-a3f9.md`; sender and recipient live only in the envelope
- **Listing addresses:** `macromail addresses [--match PATTERN]`, shell-style patterns only
- **Priorities:** `critical`, `urgent`, `normal` (the default); macromail only marks them, the waker decides
  - critical: the agent sees it at once, cutting off the current tool call (except calls that mustn't be cut off)
  - urgent: after the current tool call
  - normal: when the turn ends and the agent is idle
  - no urgent rate limit, no 15-minute bundling
- **Copies (cc):** kept as today: one copy per address, marked as a copy and "no reply needed"; a reply goes to the original sender
- **"No reply needed" mark:** one general mark, used by copies and by harness notices (e.g. MICA's stopped-agent notice); no `auto` kinds in macromail
- **Threads:** kept, limit 30 messages, set in the config file
- **Keep, the old-reply-file guard, aliases, `traffic`, `doctor`, `--check-data`:** kept, working on the post office
- **Presence:** each mailbox has a presence file with `state` (working, idle, stopped, offline), `since` and `until`; whoever writes it picks `until`; after `until` readers say the presence is not known since then, with the last state
  - `macromail presence set ADDRESS STATE` writes it; `send` warns on stderr when the recipient isn't working or idle; `addresses` shows each state
- **Watcher:** `macromail watch` runs a given command for each new mail, with the address and priority; FXMacroscope's whole-app background task runs it and nudges the agent ("check your mail", never the text)
- **Logs:** `~/.local/state/fx-macromail/`
- **Mail is no longer committed to git,** and old mail isn't converted
- **Dropped:** the macrospace walk and exclude patterns, the shared microspace config and `init --microbox`, conversations and `fx-microharness --list-convos`, MICA's environment variables, conversation and agent headers, recipient and nomination, the automatic coordinator copy, the Red Alert file, the urgent limit, the mover and its JSONL feed to FXMacroscope


## Needs other repos (placeholders, Felix does the asking)

- **fx-microharness:** a trusted way to tell a safe script or hook which agent is calling; general event hooks (end of turn, agent start); the three nudge levels
- **FXMacroscope:** whole-app background tasks; a way for them to nudge agents at a level; the watcher keeps presence up to date
- **Safe scripts:** the MICA wrappers (register, send, reply, check, read, archive, keep), the end-of-turn hook script, the MICA skill
- 2027-01-02 00:48:46+11:00: fx-microharness: sandbox rules that deny agents read and write on the post office and on their identity files; the safe script wrappers never pass an agent-chosen path, --post-office or --identity (content on stdin, output on stdout); FXMacroscope's watcher task and the safe scripts must be ready before the standalone release is installed


## Plan

- 2027-01-02 00:37:11+11:00: functional design rewritten for standalone fx-macromail; waiting for its review
- 2027-01-02 08:55:44+11:00: Done: functional design written and reviewed; README and skill synced to it (a53c537); the code follows it
