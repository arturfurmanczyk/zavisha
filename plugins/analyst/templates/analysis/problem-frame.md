---
layer: product
version: "0.1"
date: 2026-01-01
owner: TBD
review_by: 2026-07-01
status: draft
ai_generated: true
sources: []
artifact: problem-frame
inputs: []
---

# Problem frame

Status: draft. Agents write drafts only; a human approves. Mark anything unverified as ASSUMPTION.

<!-- section: context -->
## Context

Which part of the business this frame covers and why it was started.

<context>

<!-- section: problems -->
## Problems

State each problem, not its solution. Write `no data` where a value is unknown and add an open question.

| ID | Problem | Who | Cost | Stated as | Evidence |
|----|---------|-----|------|-----------|----------|
| PROB-NNN | <problem> | <ROLE-NNN or no data> | <cost or no data> | <requested solution or empty> | <S-NNN#page-N "quote"> |

<!-- section: proposed-goals -->
## Proposed goals

Used only when knowledge/product.md is approved; moved there on a later run.

| ID | Problem | Change | Current | Target | By when | Measure | Source |
|----|---------|--------|---------|--------|---------|---------|--------|
| GOAL-NNN | PROB-NNN | <change> | <current> | <target> | <by when> | <measure> | <source> |

<!-- section: proposed-first-version -->
## Proposed first version

Used only when knowledge/product.md is approved; moved there on a later run.

| ID | Capability | Release | Decided by | Date | Source |
|----|------------|---------|------------|------|--------|
| MVP-NNN | <capability> | <first or later> | <ROLE-NNN> | <date> | <source> |

<!-- section: open-questions -->
## Open questions

Questions that block a confident answer. Record each in `assumptions.md` through the question budget.

| ID | Question | Owner | Status |
|----|----------|-------|--------|
| Q-NNN | <question> | TBD | open |
