---
format-version: 4
code: mama
max-lock-duration: 1h
color-defs:
    red:       "#f6c6c6"
    yellow:    "#f6eba8"
    green:     "#c8eac4"
    blue:      "#c6dcf6"
    pale-grey: "#e2e2e2"
macroitem-def:
    prios: [none, immediate, top, high, medium, low]
    types: [enh, imp, bug, docs, tidy]
    rels: [prereqs]
    color: pale-grey
    pipeline:
        open:
            new:       {color: red,    default-microitems: [plan-tasks]}
            why:       {color: yellow, default-microitems: [write-analysis, review-analysis]}
            what:      {color: yellow, default-microitems: [write-functional-design, review-functional-design]}
            how:       {color: yellow, default-microitems: [write-technical-design, review-technical-design, review-architecture]}
            implement: {color: green,  default-microitems: [code, update-design-docs, review-code, build-test, test, review-test, human-review]}
            ship:      {color: green,  default-microitems: [build-release, regression-test, publish, install, go-live]}
        closed:
            close:     {color: blue,   default-microitems: [record-last-status, archive-docs, archive-agents]}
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
---


# fx-macromail product backlog

- The changes wanted in fx-macromail, kept with `macrolog`
- How to use it: the `fx-macrolog-product-backlog-skill` skill
