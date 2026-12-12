---
layer: product
version: "0.1"
date: 2026-01-01
owner: TBD
review_by: 2026-07-01
status: draft
ai_generated: true
sources: []
artifact: gaps
inputs: []
---

# Gaps

Status: draft. Agents write drafts only; a human approves. Mark anything unverified as ASSUMPTION.

<!-- section: context -->
## Context

<context: the scope of this pass, the earlier pass it continues (slug) or "first pass", the inputs read>

<!-- section: gaps -->
## Gaps

One row per thing the analysis does not know yet. A gap keeps its ID, Kind and From in every later pass.

| ID | Gap | Kind | From | Affects | Who can close | How to close |
|----|-----|------|------|---------|---------------|--------------|
| GAP-NNN | <gap> | <belief, default, question, thin or vague> | <GOAL-, PROB-, A-, Q-, THM- or quoted reference> | <ids or none yet> | <STK-, ROLE- or unknown> | <interview, group-interview, workshop, source or analysis>: <how> |

<!-- section: closed -->
## Closed

Gaps of the earlier pass that now have evidence.

| Gap | Closed by | Evidence |
|-----|-----------|----------|
| <GAP-NNN> | <what is now known> | <evidence> |

<!-- section: sessions -->
## Sessions

Proposed sessions in the proposed order, with the reason in the Session cell.

| ID | Session | Format | Participants | Gaps |
|----|---------|--------|--------------|------|
| SES-NNN | <session and why first> | <interview, group-interview or workshop> | <STK-/ROLE- ids> | <GAP- ids> |

<!-- section: open-questions -->
## Open questions

Questions that block a confident answer. Record each in `assumptions.md` through the question budget.

| ID | Question | Owner | Status |
|----|----------|-------|--------|
| Q-NNN | <question> | TBD | open |
