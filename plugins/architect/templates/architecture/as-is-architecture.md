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

In the diagram (technical view only) a store is linked to a system only by a fact of this file: an integration
whose `From` or `To` is its `SRC-` id, or else its `Owner` when that is a `SYS-` id (an arrow from the owner to
the store, carrying `Holds`). Keep a store in its owner's boundary; a store reached across a boundary is an
integration with a data-flows row.

| ID | Store | Holds | Owner | Source |
|----|-------|-------|-------|--------|
| SRC-NNN | <store> | <data> | TBD | ASSUMPTION |

<!-- section: data-flows -->
## Data flows

What data each integration carries, one row per `IF-NNN` of the integrations table (the `Integration` cell cites
it, it does not define it). `Personal` is `personal`, `pseudonymised` or `none`. An integration that crosses a
boundary needs its row here. An integration whose `From` or `To` is not a `SYS-` or `SRC-` id (for example
`no data`) is not drawn.

| Integration | Data | Personal | Source |
|-------------|------|----------|--------|
| IF-NNN | <data> | <personal, pseudonymised or none> | ASSUMPTION |

<!-- section: boundaries -->
## Boundaries

Trust boundaries (a network zone, an organisation, a vendor). `Members` lists the `SYS-` and `SRC-` ids of this
file inside the boundary; each is in at most one boundary.

| Id | Name | Members | Source |
|----|------|---------|--------|
| BND-NNN | <boundary> | <SYS-NNN, SRC-NNN> | ASSUMPTION |

<!-- section: diagram -->
## Diagram

Generated from the tables by the check script; do not edit by hand: change the tables and run the check again.

No data yet.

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
