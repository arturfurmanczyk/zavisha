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
diagram_type: data-flow
inputs: []
---

# Data-flow diagram

Status: draft. Agents write drafts only; a human approves. Mark anything unverified as ASSUMPTION.

<!-- section: nodes -->
## Nodes

One row per box. Id: unique, starts with a letter (letters, digits, `_`, `-`). Kind: actor, process, store or external. Group: a group id, or empty. Audience: empty or `all` for everyone, `tech` for the technical view only. Source: where the fact comes from, or ASSUMPTION. Name roles and systems, never people. Replace the sample row.

| Id | Kind | Name | Group | Audience | Source |
|----|------|------|-------|----------|--------|
| <id> | process | <name> |  |  | ASSUMPTION |

<!-- section: edges -->
## Edges

One row per arrow. From and To: node ids. Data: what flows. Personal: personal, pseudonymised or none. An edge that crosses a boundary needs Data and Personal. Replace the sample row.

| From | To | Label | Data | Personal | Audience | Source |
|------|----|-------|------|----------|----------|--------|
| <from> | <to> | <label> | <data> | none |  | ASSUMPTION |

<!-- section: groups -->
## Groups

Optional. Kind: boundary (a trust or system boundary, drawn dashed) or group. Parent: the id of the enclosing group, or empty. Replace or delete the sample row.

| Id | Name | Kind | Parent | Source |
|----|------|------|--------|--------|
| <id> | <name> | boundary |  | ASSUMPTION |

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
