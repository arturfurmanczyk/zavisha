---
layer: domain
version: "0.1"
date: 2026-01-01
owner: TBD
review_by: 2026-07-01
status: draft
ai_generated: true
sources: []
artifact: process-model
inputs: []
---

# Process model

Status: draft. Agents write drafts only; a human approves. Mark anything unverified as ASSUMPTION.

<!-- section: flow -->
## Flow

Steps in order. Step: a unique id (S1, S2, ...). Type: start, task, user-task, gateway-xor, gateway-and, end. Lane: the role (ROLE id). Next: the ids of the following steps, comma-separated; each exit of a gateway-xor carries its condition, for example `S4 (approved), S2 (rework)`. Replace the sample row.

| Step | Type | Name | Lane | Next | Source |
|------|------|------|------|------|--------|
| S1 | start | <name> | <role> | S2 | ASSUMPTION |

<!-- section: diagram -->
## Diagram

Generated from the flow table (BPMN file next to this one).

_Not generated yet._

<!-- section: open-questions -->
## Open questions

Questions that block a confident answer. Record each in `assumptions.md` through the question budget.

| ID | Question | Owner | Status |
|----|----------|-------|--------|
| Q-NNN | <question> | TBD | open |

