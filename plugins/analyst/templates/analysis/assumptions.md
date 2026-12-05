---
layer: product
version: "0.1"
date: 2026-01-01
owner: TBD
review_by: 2026-07-01
status: draft
ai_generated: true
sources: []
artifact: assumptions
inputs: []
chain: CH-001
chain_started: 2026-01-01
---

# Assumptions

Status: draft. Agents write drafts only; a human approves. Mark anything unverified as ASSUMPTION.

<!-- section: questions -->
## Questions

At most five questions per chain, each with a default answer. Only `chain.py` writes and counts them.

| ID | Question | Default | Asked in | Chain | Status |
|----|----------|---------|----------|-------|--------|
| Q-NNN | <question> | <default answer> | <skill> | CH-001 | open |

<!-- section: assumptions -->
## Assumptions

Every accepted default becomes an assumption with its origin and impact.

| ID | Assumption | Origin | Impact | Chain | Status |
|----|------------|--------|--------|-------|--------|
| A-NNN | <assumption> | Q-NNN | <what changes if wrong> | CH-001 | unverified |

