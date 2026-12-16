---
layer: product
version: "0.1"
date: 2026-01-01
owner: TBD
review_by: 2026-07-01
status: draft
ai_generated: false
sources: []
---

# Product knowledge

Status: draft. Agents write drafts only; a human approves. Mark anything unverified as ASSUMPTION.

<!-- section: purpose -->
## Purpose

Say in a few sentences what the product is for, who uses it, and what problem it solves.
Link evidence in `sources`; do not state guesses as facts.

<!-- section: priorities -->
## Priorities

List what matters most, in order. Give each a stable ID so specs can reference it.

| ID | Priority | Why it matters | Source |
|----|----------|----------------|--------|
| PRI-001 | Example: keep checkout under two steps | Drop-off data | ASSUMPTION |

<!-- section: goals -->
## Goals

Business goals the change must reach, each with a stable ID that stories and requirements cite. State the
change, not the solution. Cite in `Problem` the `PROB-` this goal answers (from `knowledge/analysis/problems/`). Write `no data` where a value is unknown and add an open question.

| ID | Problem | Change | Current | Target | By when | Measure | Source |
|----|---------|--------|---------|--------|---------|---------|--------|
| GOAL-001 | PROB-NNN | Example: fewer abandoned orders | 38% (S-001#page-2) | 25% | 2026-12-31 | share of carts abandoned at payment | ASSUMPTION |

<!-- section: not-the-product -->
## Not the product

State explicitly what is out of scope, so agents do not invent features in these areas. Give each exclusion
an ID, the role that decided it and a source, so specs and reviews can cite it.

| ID | Excluded | Decided by | Date | Source |
|----|----------|------------|------|--------|
| OUT-001 | Example: in-house payment processing | ROLE-001 | 2026-01-01 | ASSUMPTION |

<!-- section: first-version -->
## First version

The first version is a business decision: what the user can do in the first release and what waits for a later one. Give each capability an ID, the role that decided it and a source. `later` means "not now"; an `OUT-` exclusion means "not this product".

| ID | Capability | Release | Decided by | Date | Source |
|----|------------|---------|------------|------|--------|
| MVP-001 | Example: track a parcel | first | ROLE-001 | 2026-01-01 | ASSUMPTION |

<!-- section: open-questions -->
## Open questions

Questions that block a confident answer. Resolve them or turn them into decisions.

| ID | Question | Owner | Status |
|----|----------|-------|--------|
| Q-1 | Example: who approves pricing changes? | TBD | open |

Assumptions you act on but have not verified (use the `A-` prefix, keep each until confirmed or dropped):

| ID | Assumption | Basis | Status |
|----|------------|-------|--------|
| A-1 | Example: most customers check out on mobile | Team estimate | unverified |

<!-- section: agent-rules -->
## Agent rules

- Write drafts only; never set `status: approved`.
- Cite a source for every claim, or label it ASSUMPTION.
- Ask instead of guessing when a question above is open.
