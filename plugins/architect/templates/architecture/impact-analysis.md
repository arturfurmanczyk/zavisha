---
layer: architecture
version: "0.1"
date: 2026-01-01
owner: TBD
review_by: 2026-07-01
status: draft
ai_generated: true
sources: []
artifact: impact-analysis
inputs: []
---

# Impact analysis

Status: draft. Agents write drafts only; a human approves. Mark anything unverified as ASSUMPTION.

<!-- section: change -->
## Change

The change under analysis, in one paragraph, with a source.

<change>

<!-- section: affected-systems -->
## Affected systems

Kind: change, read or none-verified.

| ID | System | Impact | Kind | Source |
|----|--------|--------|------|--------|
| IMP-NNN | SYS-NNN | <impact> | change | ASSUMPTION |

<!-- section: affected-interfaces -->
## Affected interfaces

| ID | Interface | Impact | Source |
|----|-----------|--------|--------|
| IMP-NNN | IF-NNN <interface> | <impact> | ASSUMPTION |

<!-- section: data -->
## Data

Data that is created, changed, migrated or read by the change.

<data>

<!-- section: risks -->
## Risks

| Risk | Impact | Mitigation | Source |
|------|--------|------------|--------|
| <risk> | <impact> | <mitigation> | ASSUMPTION |

<!-- section: tests -->
## Tests

What must be tested or re-tested.

<tests>

<!-- section: open-questions -->
## Open questions

Questions that block a confident answer. Record each in `assumptions.md` through the question budget.

| ID | Question | Owner | Status |
|----|----------|-------|--------|
| Q-NNN | <question> | TBD | open |
