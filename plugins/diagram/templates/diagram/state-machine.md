---
layer: domain
version: "0.1"
date: 2026-01-01
owner: TBD
review_by: 2026-07-01
status: draft
ai_generated: true
sources: []
artifact: diagram
diagram_type: state-machine
inputs: []
---

# State machine

Status: draft. Agents write drafts only; a human approves. Mark anything unverified as ASSUMPTION.

<!-- section: states -->
## States

One row per state of the object. Id: unique, starts with a letter (letters, digits and `_` only, no `-`). Kind: initial (the one state the lifecycle starts in; exactly one), state, or final (a state the lifecycle ends in). Name: what the box shows. Audience: empty or `all` for everyone, `tech` for the technical view only. Source: where the fact comes from, or ASSUMPTION. A state whose way out the sources do not give: keep the state and name it in an open question; render passes with a warning. Name roles and systems, never people. Replace the sample rows.

| Id | Kind | Name | Audience | Source |
|----|------|------|----------|--------|
| <id> | initial | <name> |  | ASSUMPTION |
| <id> | state | <name> |  | ASSUMPTION |
| <id> | final | <name> |  | ASSUMPTION |

<!-- section: transitions -->
## Transitions

One row per arrow. From and To: state ids. Event: what makes the object move. Guard: the condition that must hold, or empty. Every state that is not final needs a transition out; a final state has none. Do not make the only way into or out of a state `tech`: the business view would show a dead end. Replace the sample row.

| From | To | Event | Guard | Audience | Source |
|------|----|-------|-------|----------|--------|
| <from> | <to> | <event> | <guard> |  | ASSUMPTION |

<!-- section: diagram -->
## Diagram

Generated from the tables by `diagram.py render`; do not edit by hand.

_Not rendered yet._

<!-- section: open-questions -->
## Open questions

Questions that block a confident answer. Record each in `assumptions.md` through the question budget.

| ID | Question | Owner | Status |
|----|----------|-------|--------|
| Q-NNN | <question> | TBD | open |
