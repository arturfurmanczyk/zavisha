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

<!-- section: problem-and-goal -->
## Problem and goal

Before any solution: whose problem this change solves, what it costs, and the goal it serves. Cite a `PROB-` or `GOAL-` id from `knowledge/`, a source, or mark the line `ASSUMPTION`. The goal is a change in the world with its measure, never the solution itself. Keep the labels as they are.

Problem: <whose pain and what it costs; cite a PROB- id, a source or ASSUMPTION>

Goal: <the change in the world and its measure; cite a GOAL- id, a source or ASSUMPTION>

Stated solution: <what the client asked for, or none>

<!-- section: way-and-why -->
## Way and why

State the way chosen (`team`, `explore` or `full`) and the answers to the two questions that led to it: is the solution proven, and what is already known about law, security, money, integrations or steps that cannot be undone ("nothing yet" closes nothing)? Why this way: <one or two sentences>.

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
<!-- section: flags -->
## Consequence flags

Consequences found while working are `FLAG-` rows in `knowledge/analysis/flags.md`, listed there under this change. Do not copy them here.

<!-- section: way-changes -->
## Way changes

Record any switch of way here (for example `team` to `full` when significant consequences appear): date, what was found, who decided. A decision to keep a lighter way is one line: `Way kept: <way> (FLAG-NNN): <reason>, <role>, <date>`.
