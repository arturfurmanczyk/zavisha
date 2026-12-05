---
layer: architecture
version: "0.1"
date: 2026-01-01
owner: TBD
review_by: 2026-07-01
status: draft
ai_generated: true
sources: []
artifact: solution-concept
inputs: []
---

# Solution concept

Status: draft. Agents write drafts only; a human approves. Mark anything unverified as ASSUMPTION.

<!-- section: context -->
## Context

What problem this solution addresses, for whom, and the constraints that shape it. Cite sources; say "no data" instead of inventing numbers.

<context>

<!-- section: containers -->
## Containers

C4 containers (deployable units). Source: a code reference `path/to/file.ext:LINE` or `path/to/dir/`, a document reference, or `ASSUMPTION` plus `A-NNN`.

| ID | Container | Technology | Responsibility | System | Source |
|----|-----------|------------|----------------|--------|--------|
| CNT-NNN | <container> | <technology> | <responsibility> | SYS-NNN | ASSUMPTION |

<!-- section: components -->
## Components

C4 components inside the containers.

| ID | Component | Container | Responsibility | Source |
|----|-----------|-----------|----------------|--------|
| CMP-NNN | <component> | CNT-NNN | <responsibility> | ASSUMPTION |

<!-- section: diagram -->
## Diagram

One Mermaid diagram of the containers and their relations.

```mermaid
flowchart LR
  A[Sample container] --> B[Sample container]
```

<!-- section: quality-attributes -->
## Quality attributes

Numbers (performance, cost, SLA) only from a source, otherwise "no data" and an open question.

| ID | Attribute | Scenario | Measure | Source |
|----|-----------|----------|---------|--------|
| NFR-NNN | <attribute> | <scenario> | no data | ASSUMPTION |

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
