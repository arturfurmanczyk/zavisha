---
layer: product
version: "0.1"
date: 2026-01-01
owner: TBD
review_by: 2026-07-01
status: draft
ai_generated: true
sources: []
artifact: rfp
inputs: []
---

# Request for proposal

Status: draft. Agents write drafts only; a human approves. Mark anything unverified as ASSUMPTION.

<!-- section: context -->
## Context

What is asked for and the settings of this round. Estimate is `<slug> r<round>` of the own estimate or `none`, and it never goes to a firm.

| Field | Value |
|-------|-------|
| Subject | <subject> |
| Round | <round> |
| Currency | <currency> |
| Amounts | net |
| Answer by | <date> |
| Valid for days | <days> |
| Running years | 3 |
| Estimate | none |

<!-- section: background -->
## Background

Who asks and why, and what exists today, written for someone outside the company.

<!-- section: scope -->
## Scope

What is in and out of the order.

- In: <item>
- Out: <item>

<!-- section: parts -->
## Parts of the order

The parts that a firm prices, one row each. Payment is `one-off` or `yearly`, Release is `first` or `later`.

| ID | Part | What it includes | Payment | Release | Covers |
|----|------|------------------|---------|---------|--------|
| PART-NNN | <part> | <what it includes> | <one-off or yearly> | <first or later> | <REQ- or NFR- ids> |

<!-- section: requirements -->
## Requirements

Copied from the approved requirements by the script and never written by hand.

| ID | Requirement | Priority | Measure |
|----|-------------|----------|---------|
| REQ-NNN | <requirement> | <must, should or could> |  |

<!-- section: our-side -->
## Our side

What the company does itself, and kinds of work left out. Where is one or more part ids, `our side` or `not needed`; the reason never goes to a firm.

| Subject | Where | Reason |
|---------|-------|--------|
| <kind of work or requirement id> | <part ids, our side or not needed> | <reason> |

<!-- section: terms -->
## Terms

Questions about the terms of the offer. Our condition stays empty when it is open.

| ID | Question | Our condition |
|----|----------|---------------|
| TQ-NNN | <question> | <condition> |

<!-- section: criteria -->
## Criteria

How the offers will be judged. Weights are whole numbers that add up to 100, or all empty. Shown to firms is `yes` or `no`.

| ID | Criterion | Weight | Shown to firms |
|----|-----------|--------|----------------|
| CRIT-NNN | <criterion> | <weight> | <yes or no> |

<!-- section: work-mapping -->
## Work mapping

Which work items and costs of the own estimate belong to each part. This section never goes to a firm.

| Part | Work items | Costs |
|------|------------|-------|
| PART-NNN | <WI- ids or none> | <COST- ids or none> |

<!-- section: confidential -->
## Confidential

Names that must not reach a firm, or may, and the word to use instead. This section never goes to a firm.

| Term | Kind | Decision | Replace with |
|------|------|----------|--------------|
| <term> | <kind> | <decision> | <replace with> |

<!-- section: changes -->
## Changes

Parts, requirements and terms added, removed or changed since the previous round, written only by the script.

| Change | Item |
|--------|------|
| <change> | <item> |

<!-- section: open-questions -->
## Open questions

Questions whose answers would change the request, one row each.

| ID | Question | Owner | Status |
|----|----------|-------|--------|
| Q-NNN | <question> | TBD | open |
