---
name:        fx-macrolog-product-backlog-skill
description: "Use when a product backlog is kept with macrolog: the user asks to add a request, feature or bug to the backlog, prioritise it, pick the next work, or close it, or a project holds a backlog/, product-backlog/ or pbl/ directory with an _index.md. Read the macroskill (macrolog --skill) first: this skill only says how to apply it to a product backlog."
---


# Managing a product backlog with macrolog

- **This skill applies macrolog to one use:** a product backlog, the list of changes wanted in a product
- **The macroskill covers the tool itself:** run `macrolog --skill` and read it first
- **The worked example** is fx-macrolog's own backlog, `docs/product-backlog/` in its repo, kept this way


## What each thing means

- **A macroitem** is one change to the product: a feature, an improvement, a bug fix, a docs change or a tidy-up
- **A microitem** is one task towards it: an analysis, a design, the code, a review, a release
- **Folders** group macroitems by product area, when the backlog grows large enough to need them
- **The macrolog's code** names the product, e.g. `pbl-tools`


## Settings to start from

Put these in the backlog's `_index.md` front matter, then adapt the names to the team:

```yaml
format-version: 4
code: my-product
max-lock-duration: 1h
color-defs:
    vermillion: "#f0733f"
    yellow:     "#f5d547"
    blue:       "#4da6ff"
    pale-green: "#c8eac4"
    pale-grey:  "#d0d5de"
macroitem-def:
    prios: [none, immediate, top, high, medium, low]
    types: [enh, imp, bug, docs, tidy]
    rels: [prereqs]
    color: pale-grey
    pipeline:
        open:
            new:       {color: vermillion, default-microitems: [plan-tasks]}
            why:       {color: yellow,     default-microitems: [write-analysis, review-analysis]}
            what:      {color: yellow,     default-microitems: [write-functional-design, review-functional-design]}
            how:       {color: yellow,     default-microitems: [write-technical-design, review-technical-design, review-architecture]}
            implement: {color: pale-green, default-microitems: [code, update-design-docs, review-code, build-test, test, review-test, human-review]}
            ship:      {color: pale-green, default-microitems: [build-release, regression-test, publish, install, go-live]}
        closed:
            close:     {color: blue,       default-microitems: [record-last-status, archive-docs, archive-agents]}
microitem-def:
    rels: [prereqs]
    color: pale-grey
    pipeline:
        open:
            todo:       not yet ready to be worked on
            queued:     ready, waiting for an agent
            doing:      an agent is working on it
        closed:
            done:       finished
            cancelled:  stopped, won't be finished
            not-needed: trimmed from this macroitem
```


### The macrosteps

- **`new`:** just filed; `plan-tasks` decides which of the default microitems the change needs
- **`why`:** the analysis: the problem, and whether it's worth solving
- **`what`:** the functional design: what the product will do
- **`how`:** the technical design: how it will be built
- **`implement`:** the code, the design docs brought up to date, reviews and tests
- **`ship`:** the release, and getting it to users
- **`close`:** the last status recorded, and the change's documents and agents archived


### The prios

- **`none`:** nobody has prioritised it yet; it comes first, so it gets a prio soon
- **`immediate`:** drop other work for it; also anything that blocks an immediate macroitem
- **`top`, `high`, `medium`, `low`:** the order to take the rest in


### The types

- **`enh`:** an enhancement, something the product can't do yet
- **`imp`:** an improvement to something it already does
- **`bug`:** a fault
- **`docs`:** documentation only
- **`tidy`:** a clean-up with no change in behaviour


## Filing a request

- **One macroitem per change the product owner asks for;** split a request that holds several unrelated changes
- **Title it** with a short slug saying what changes, e.g. `closed-means-all-microitems-closed`
- **Give its type,** and a body that records who asked, when, and what, in their words:

  ```sh
  macrolog maci new --title pivot-table --type enh --body "Felix, 2027-01-01 22:00: let users summarise a sheet in a pivot table"
  ```

- **Set its prio** with `maci edit ID --prio P`, when the product owner has said it; otherwise leave it at `none`
- **Size its microitems to the change:**
  - a small change keeps the one microitem `maci new` gives it
  - a large one gets every macrostep's defaults (`--add-default-microitems all`), and `plan-tasks` moves those it doesn't need to `not-needed`
- **Record an order between changes** with `rels add prereqs`


## Working through the backlog

- **Pick the next work** with `mici next --wait-for prereqs`: it takes prio, then ID, into account
- **Keep every microitem's microstep current, in real time:** the boards and everyone reading the backlog rely on it
  - move it to `doing` (with `--owner` when several agents share the backlog) when work on it starts, before the work itself
  - move it to `done`, `cancelled` or `not-needed` as soon as it ends, before starting the next
  - never batch the updates up for later, or leave them to the end of the macroitem
- **Record decisions and progress** with `maci note`, as they happen
- **Drop a change the product owner no longer wants:** note the reason, then move its open microitems to `cancelled`
- **Commit backlog changes** with the code change they describe


## Closing and archiving

- **Note the outcome** before archiving, e.g. `maci note ID "Done: ..."`: notes are refused on an archived macroitem
- **Archive** the closed macroitems with `maci archive`, then `maci archive --apply`, and commit
- **Show the state of the backlog** with the boards: the macroboard for changes by prio, the microboard for the tasks in hand
