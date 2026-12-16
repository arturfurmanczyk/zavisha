---
title: {{title}}
way: {{way}}
created: {{created}}
stages: {{stages}}
layer: product
version: "0.1"
date: {{date}}
owner: TBD
review_by: {{review_by}}
status: draft
ai_generated: true
sources: []
---

# Change record

<!-- section: way-and-why -->
## Way and why

State the way chosen (`team`, `explore` or `full`) and the answers to the two questions that led to it:
is the solution proven, and does the change have significant consequences (integration contracts,
regulation, security model, finance, irreversibility)? Why this way: <one or two sentences>.

<!-- way:explore -->
<!-- section: assumption -->
## Assumption

What we believe is true and want to test: <one sentence>.

<!-- section: evaluation-criterion -->
## Evaluation criterion

How we will tell the assumption held or not (observable, measurable): <criterion>.

<!-- section: budget -->
## Budget

The most time or effort we will spend before deciding: <budget>.

<!-- section: decision-after-experiment -->
## Decision after the experiment

Continue, change direction or stop (the human decides): <decision and reason>.

<!-- /way -->
<!-- way:full -->
<!-- section: impact-analysis -->
## Impact analysis

What the change touches and what could break: contracts, regulation, security, finance, data, rollback.
Cite sources; mark anything not in the sources as an open question.

<!-- section: adr -->
## ADR

Decision, alternatives considered, consequences. Link the ADR file once it is written.

<!-- /way -->
<!-- section: way-changes -->
## Way changes

Record any switch of way here (for example `team` to `full` when significant consequences appear):
date, what was found, who decided.
