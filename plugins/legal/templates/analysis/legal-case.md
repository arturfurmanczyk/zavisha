---
layer: product
version: "0.1"
date: 2026-01-01
owner: TBD
review_by: 2026-07-01
status: draft
ai_generated: true
sources: []
artifact: legal-case
inputs: []
---

# Legal case

A working file of one idea or change, from the first look to the answer of a lawyer. It is not approved. Provisions are hypotheses until a lawyer answers.

<!-- section: context -->
## Context

<!-- section: material -->
## Material

What was read.

| Material | Date |
|----------|------|

<!-- section: areas -->
## Areas

One row per area. Result is `questions`, `nothing-seen`, `cannot-tell` or `not-checked`.

| Area | Result | Material |
|------|--------|----------|

<!-- section: questions -->
## Questions

The fact stays in the flag. Needed by is `before-build`, `before-launch` or `later`: a date to have the answer, not a weight.

| ID | Flag | Question | Needed by | Asks about |
|----|------|----------|-----------|------------|

<!-- section: provisions -->
## Provisions

State is `hypothesis`, `not-found`, `changed`, `repealed`, `confirmed` or `rejected`.

| Question | Act | Provision | Source | Checked | State | Answer |
|----------|-----|-----------|--------|---------|-------|--------|

<!-- section: options -->
## Options

Solution variants named by the user or a source; may be empty.

| Question | Option | Effect | Source |
|----------|--------|--------|--------|

<!-- section: briefs -->
## Briefs

Briefs that were sent. A sent brief is not changed.

| Brief | Audience | Sent | Recipient role |
|-------|----------|------|----------------|

<!-- section: answers -->
## Answers

Rows are only added. By is a role, never a person's name. An oral answer never replaces a written one.

| ID | Question | Form | By | Date | Reference | Answer | Outcome | Source |
|----|----------|------|----|------|-----------|--------|---------|--------|

<!-- section: open-questions -->
## Open questions

Questions that block a confident answer. Record each in `assumptions.md` through the question budget.
