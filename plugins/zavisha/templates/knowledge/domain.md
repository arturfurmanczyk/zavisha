---
layer: domain
version: "0.1"
date: 2026-01-01
owner: TBD
review_by: 2026-07-01
status: draft
ai_generated: false
sources: []
---

# Domain knowledge

Status: draft. Agents write drafts only; a human approves. Mark anything unverified as ASSUMPTION.

<!-- section: glossary -->
## Glossary

One row per term. Use the ID in specs instead of redefining the word.

| ID | Term | Definition | Source |
|----|------|------------|--------|
| TERM-001 | Example: order | A confirmed purchase by one customer | ASSUMPTION |

<!-- section: business-rules -->
## Business rules

Rules that hold regardless of implementation. State each as a testable sentence.

| ID | Rule | Applies to | Source |
|----|------|------------|--------|
| RULE-001 | Example: an order ships only after payment is confirmed | TERM-001 | ASSUMPTION |

<!-- section: processes -->
## Processes

Describe how work flows, step by step, with the role responsible for each step.

| ID | Process | Steps | Roles | Source |
|----|---------|-------|-------|--------|
| PROC-001 | Example: handle a return | Receive request, inspect, refund | ROLE-001 | ASSUMPTION |

<!-- section: states -->
## States

Lifecycle of a key object: one row per transition. The first transition has From `-`; a state that ends the
lifecycle carries `(final)` in To. Add only transitions a source describes; a state with no known exit gets an
open question that names it.

| From | Event | To | Object | Rule | Source |
|------|-------|----|--------|------|--------|
| - | Example: the customer places the order | placed | TERM-001 | | ASSUMPTION |

<!-- section: roles -->
## Roles

People or teams who act in the domain. Roles are not job titles.

| ID | Role | Responsibility |
|----|------|----------------|
| ROLE-001 | Example: support agent | Decides on return requests |

<!-- section: discrepancies -->
## Discrepancies

Places where sources disagree with each other or with reality. Record both versions; do not pick one silently.

| ID | What differs | Version A | Version B | Status |
|----|--------------|-----------|-----------|--------|
| DISC-001 | Example: refund window | 14 days (policy) | 30 days (practice) | open |

<!-- section: open-questions -->
## Open questions

Questions that block a confident answer. Resolve them or turn them into decisions.

| ID | Question | Owner | Status |
|----|----------|-------|--------|
| Q-101 | Example: are gift orders a separate process? | TBD | open |

<!-- section: agent-rules -->
## Agent rules

- Write drafts only; never set `status: approved`.
- Cite a source for every rule, or label it ASSUMPTION.
- Reuse existing IDs; add new ones in sequence.
