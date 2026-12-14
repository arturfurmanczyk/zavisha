---
layer: architecture
version: "0.1"
date: 2026-01-01
owner: TBD
review_by: 2026-07-01
status: draft
ai_generated: true
sources: []
artifact: interface-spec
inputs: []
---

# Interface specification

Status: draft. Agents write drafts only; a human approves. Mark anything unverified as ASSUMPTION.

<!-- section: overview -->
## Overview

What the interface does, who calls whom, and the owner of each side.

<overview>

<!-- section: participants -->
## Participants

Who takes part in the flow, for the diagram. `Kind` is `actor` (a person: a `ROLE-` id of `knowledge/domain.md` or an
`ACT-` id of a solution concept), `system` or `provider` (a `SYS-` id of `knowledge/`). Exactly one `provider`: the
system that offers this interface. The ids are cited here, not defined.

| Id | Kind | Name | Source |
|----|------|------|--------|
| SYS-NNN | <actor, system or provider> | <name> | ASSUMPTION |

<!-- section: flow -->
## Flow

The messages in order, one row per arrow of the diagram. `#` numbers them 1, 2, 3 ... `From` and `To` cite an `Id` of
the participants table. A message to the provider names an operation of the contract as written there: its
`operationId` or `METHOD /path` with the contract's own path (for example `/orders/{id}`; a concrete path such as
`/orders/123` matches no operation). AsyncAPI: an operation or channel name.

| # | From | To | Message | Data | Source |
|---|------|----|---------|------|--------|
| 1 | SYS-NNN | SYS-NNN | <operationId or METHOD /path> | <data> | ASSUMPTION |

<!-- section: diagram -->
## Diagram

Generated from the tables by the check script; do not edit by hand: change the tables and run the check again.

No data yet.

<!-- section: contract -->
## Contract

One YAML block with an OpenAPI 3.0 or 3.1 document, or an AsyncAPI 2.x or 3.0 document.

```yaml
openapi: 3.0.3
info:
  title: <interface name>
  version: 0.1.0
paths: {}
```

<!-- section: errors -->
## Errors

| Code | Meaning | Caller action | Source |
|------|---------|---------------|--------|
| <code> | <meaning> | <action> | ASSUMPTION |

<!-- section: security -->
## Security

Authentication, authorisation and data protection. Never record secret values; name the variable that holds them.

<security>

<!-- section: open-questions -->
## Open questions

Questions that block a confident answer. Record each in `assumptions.md` through the question budget.

| ID | Question | Owner | Status |
|----|----------|-------|--------|
| Q-NNN | <question> | TBD | open |
