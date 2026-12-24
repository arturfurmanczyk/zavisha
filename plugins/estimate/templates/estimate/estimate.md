---
layer: product
version: "0.1"
date: 2026-01-01
owner: TBD
review_by: 2026-07-01
status: draft
ai_generated: true
sources: []
artifact: estimate
inputs: []
---

# Effort estimate

Status: draft. Agents write drafts only; a human approves. Mark anything unverified as ASSUMPTION.

<!-- section: context -->
## Context

What is estimated and the settings every number in this file rests on.

| Field | Value |
|-------|-------|
| Estimated | <what is estimated> |
| Round | <round> |
| Currency | <currency> |
| Amounts | net |
| Running years | 3 |
| Hours per day | 8 |
| Way of working | <way of working> |
| Rate set | <rate set> |

<!-- section: work-items -->
## Work items

One row per piece of work, with its kind, its release and what it covers.

| ID | Work item | Kind | Release | Covers | Source |
|----|-----------|------|---------|--------|--------|
| WI-NNN | <work item> | <kind> | <first or later> | <REQ-, NFR- or MVP- ids> | <source> |

<!-- section: effort -->
## Effort

Hours as low / likely / high for each role and work item, with the reason for the range and who confirmed it.

| Role | Work item | Proposed | Reason | Confirmed | Status | Confirmed by |
|------|-----------|----------|--------|-----------|--------|--------------|
| <ROLE-NNN> | WI-NNN | <low / likely / high> | <reason> | <low / likely / high> | <proposed or confirmed> | <ROLE- or STK- id> |

<!-- section: other-costs -->
## Other costs

Costs that are not hours of work, one row each, as prices with their source.

| ID | Cost | Kind | Release | Low | Likely | High | Source |
|----|------|------|---------|-----|--------|------|--------|
| COST-NNN | <cost> | <one-off or yearly> | <first or later> | <low> | <likely> | <high> | <source> |

<!-- section: coverage -->
## Coverage

One row per kind of work: the work items that cover it, or `none` with the reason.

| Kind | Items | Reason |
|------|-------|--------|
| build | none |  |
| integration | none |  |
| data-migration | none |  |
| testing | none |  |
| security | none |  |
| deployment | none |  |
| training | none |  |
| business-time | none |  |
| management | none |  |
| maintenance | none |  |

<!-- section: not-estimated -->
## Not estimated

Requirements left out of this estimate, each with the reason.

| Requirement | Reason |
|-------------|--------|
| <REQ- or NFR- id> | <reason> |

<!-- section: totals -->
## Totals

Hour totals, written only by the script and never by hand.

| Scope | Hours | Low | Likely | High |
|-------|-------|-----|--------|------|

<!-- section: feedback -->
## Feedback

What was said about the previous round, by which role, and what was decided about each remark.

| ID | Feedback | Role | Outcome | Reason |
|----|----------|------|---------|--------|
| FB-NNN | <feedback> | <ROLE- or STK- id> | <accepted, rejected or open> | <reason> |

<!-- section: changes -->
## Changes

Differences from the previous round, each with its cause, written only by the script.

| Change | Item | Difference | Unit | Cause |
|--------|------|------------|------|-------|
| <change> | <item> | <difference> | <unit> | <cause> |

<!-- section: open-questions -->
## Open questions

Questions whose answers would change the estimate, one row each.

| ID | Question | Owner | Status |
|----|----------|-------|--------|
| Q-NNN | <question> | TBD | open |
