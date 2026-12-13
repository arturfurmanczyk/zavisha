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
diagram_type: domain-model
inputs: []
---

# Domain model

Status: draft. Agents write drafts only; a human approves. Mark anything unverified as ASSUMPTION.

<!-- section: concepts -->
## Concepts

One row per concept (box). Id: unique, starts with a letter (letters, digits and `_` only, no `-`). Term: the `TERM-` id of the concept in the glossary (`knowledge/domain.md#glossary`); a concept that is not in the glossary yet gets a glossary entry first, or an open question. Name: what the box shows. Audience: empty or `all` for everyone, `tech` for the technical view only. Source: where the fact comes from, or ASSUMPTION. Name roles and systems, never people. Replace the sample rows.

| Id | Term | Name | Audience | Source |
|----|------|------|----------|--------|
| <id> | <TERM-NNN> | <name> |  | ASSUMPTION |
| <id> | <TERM-NNN> | <name> |  | ASSUMPTION |

<!-- section: relations -->
## Relations

One row per line between two concepts. From and To: concept ids. Verb: what the From concept does to or has of the To concept (`places`, `contains`). Multiplicity: empty, or `<from side> : <to side>`, for example `1 : 0..*`; it shows only in the technical view. A relation the sources do not state but you infer is an ASSUMPTION. Replace the sample row.

| From | To | Verb | Multiplicity | Audience | Source |
|------|----|------|--------------|----------|--------|
| <from> | <to> | <verb> | <1 : 0..*> |  | ASSUMPTION |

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
