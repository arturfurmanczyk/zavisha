---
layer: product
version: "0.1"
date: 2026-01-01
owner: TBD
review_by: 2026-07-01
status: draft
ai_generated: true
sources: []
artifact: reference-review
inputs: []
---

# Reference review

Status: draft. Agents write drafts only; a human approves. Mark anything unverified as ASSUMPTION.

<!-- section: context -->
## Context

<context>

<!-- section: sources -->
## Sources

Only the pages, screens and files of the reference product. A document that belongs to the client is not listed here.

| Source | Shows | Checked |
|--------|-------|---------|
| <source> | <product or description> | <what was looked at> |

<!-- section: flow -->
## Flow

1. <step, its source, and where the review stopped and why>

<!-- section: features -->
## Features

`seen` cites a source that shows the product, `described` cites the vendor's text, `guess` has no source and an open question.

| ID | Feature | Certainty | Source |
|----|---------|-----------|--------|
| FEA-NNN | <feature> | <seen, described or guess> | <S-NNN#page-N "quote"> |

<!-- section: decisions -->
## Decisions

What the client decided. Only `want` and `change` features may become requirements.

| Feature | Question | Decision | Why | Source |
|---------|----------|----------|-----|--------|
| FEA-NNN | <question for the client> | <pending, want, change, reject or unknown> | <why> | <INT- or S- reference, or user and the date> |

<!-- section: missing -->
## Missing

What the client needs and the reference does not have.

| Need | Source |
|------|--------|
| <need> | <reference or ASSUMPTION> |

<!-- section: open-questions -->
## Open questions

Questions that block a confident answer. Record each in `assumptions.md` through the question budget.

| ID | Question | Owner | Status |
|----|----------|-------|--------|
| Q-NNN | <question> | TBD | open |
