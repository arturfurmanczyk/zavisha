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
diagram_type: sequence
inputs: []
---

# Sequence

Status: draft. Agents write drafts only; a human approves. Mark anything unverified as ASSUMPTION.

<!-- section: participants -->
## Participants

One row per lifeline, left to right in the order the rows are written. Id: unique, starts with a letter (letters, digits, `_` and `-`). Kind: actor (a role) or system. Name: what the lifeline shows. Audience: empty or `all` for everyone, `tech` for the technical view only. Source: where the fact comes from, or ASSUMPTION. Name roles and systems, never people. Replace the sample rows.

| Id | Kind | Name | Audience | Source |
|----|------|------|----------|--------|
| <id> | actor | <name> |  | ASSUMPTION |
| <id> | system | <name> |  | ASSUMPTION |

<!-- section: messages -->
## Messages

One row per message, top to bottom in the order they happen. #: the order, 1, 2, 3 … in table order, without gaps or repeats (to move a message, move its row and renumber). From and To: participant ids. Message: what is asked or told. Data: what the message carries, or empty; it shows only in the technical view, as `message (data)`. A message to a `tech` participant is left out of the business view. The order is what the diagram says: change it here, not by dragging arrows in draw.io. Replace the sample row.

| # | From | To | Message | Data | Audience | Source |
|---|------|----|---------|------|----------|--------|
| <n> | <from> | <to> | <message> | <data> |  | ASSUMPTION |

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
