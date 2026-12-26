---
layer: product
version: "0.1"
date: 2026-01-01
owner: TBD
review_by: 2026-07-01
status: draft
ai_generated: true
sources: ["hours stated by the user"]
artifact: work-log
inputs: []
---

# Work log

Status: draft. Agents write drafts only; a human approves. Mark anything unverified as ASSUMPTION.

<!-- section: settings -->
## Settings

The period, the pool and the other settings of this work log.

| Field | Value |
|-------|-------|
| Period | <period> |
| Pool hours | <hours or none> |
| Warn at | 70, 90 |
| Step | 0.25 |
| Carry over | no |
| Currency | <currency> |
| Amounts in report | no |
| Rate set |  |
| Client rates confirmed |  |
| Last commit covered | none |

<!-- section: entries -->
## Entries

One row per piece of work, with the hours the user stated.

| ID | Date | Work | Specialisation | Hours | Billed | Corrects | Earlier | Evidence |
|----|------|------|----------------|-------|--------|----------|---------|----------|
| WL-NNN | <date> | <work> | <SPEC- id> | <hours> | <yes or no> | <WL- id> | <earlier period> | <evidence> |

<!-- section: totals -->
## Totals

Sums of the billed hours, written only by the script and never by hand.

| Line | Specialisation | Hours |
|------|----------------|-------|
