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
diagram_type: c4-container
inputs: []
---

# Container diagram

Status: draft. Agents write drafts only; a human approves. Mark anything unverified as ASSUMPTION.

<!-- section: nodes -->
## Nodes

One row per box. Id: unique, starts with a letter (letters, digits, `_`, `-`). Kind: person, container, database or external. Group: a group id, or empty. Technology: what the container is built with (language, framework, product); it shows only in the technical view. Audience: empty or `all` for everyone, `tech` for the technical view only. Source: where the fact comes from, or ASSUMPTION. Name roles and systems, never people. Replace the sample row.

| Id | Kind | Name | Group | Technology | Audience | Source |
|----|------|------|-------|------------|----------|--------|
| <id> | container | <name> |  | <technology> |  | ASSUMPTION |

<!-- section: edges -->
## Edges

One row per arrow. From and To: node ids. Data: what flows. Personal: personal, pseudonymised or none. Technology: the protocol or channel (for example HTTPS, SQL, a queue); it shows only in the technical view. An edge that crosses a boundary needs Data and Personal. Replace the sample row.

| From | To | Label | Data | Personal | Technology | Audience | Source |
|------|----|-------|------|----------|------------|----------|--------|
| <from> | <to> | <label> | <data> | none | <technology> |  | ASSUMPTION |

<!-- section: groups -->
## Groups

Optional. Kind: boundary (the system boundary, drawn dashed) or group. Parent: the id of the enclosing group, or empty. Replace or delete the sample row.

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
