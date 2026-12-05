---
layer: architecture
version: "0.1"
date: 2026-01-01
owner: TBD
review_by: 2026-07-01
status: draft
ai_generated: true
sources: []
artifact: as-is-architecture
inputs: []
---

# As-is architecture

Status: draft. Agents write drafts only; a human approves. Mark anything unverified as ASSUMPTION.

<!-- section: overview -->
## Overview

The current architecture in a few sentences, with sources.

<overview>

<!-- section: systems -->
## Systems

| ID | System | Responsibility | Owner | Source |
|----|--------|----------------|-------|--------|
| see SYS-NNN | <system> | <responsibility> | TBD | ASSUMPTION |

<!-- section: modules -->
## Modules

Inventory of code modules. Secret files are listed as excluded, without content.

| ID | Module | Path | Kind | Depends on | Source |
|----|--------|------|------|------------|--------|
| MOD-NNN | <module> | <path/to/dir/> | <kind> | <MOD-NNN or none> | ASSUMPTION |

<!-- section: integrations -->
## Integrations

| ID | Integration | From | To | Protocol | Source |
|----|-------------|------|----|----------|--------|
| IF-NNN | <integration> | SYS-NNN | SYS-NNN | <protocol> | ASSUMPTION |

<!-- section: data-stores -->
## Data stores

| ID | Store | Holds | Owner | Source |
|----|-------|-------|-------|--------|
| SRC-NNN | <store> | <data> | TBD | ASSUMPTION |

<!-- section: risks -->
## Risks

| Risk | Impact | Mitigation | Source |
|------|--------|------------|--------|
| <risk> | <impact> | <mitigation> | ASSUMPTION |

<!-- section: open-questions -->
## Open questions

Questions that block a confident answer. Record each in `assumptions.md` through the question budget.

| ID | Question | Owner | Status |
|----|----------|-------|--------|
| Q-NNN | <question> | TBD | open |
