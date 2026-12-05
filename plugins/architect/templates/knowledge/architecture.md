---
layer: architecture
version: "0.1"
date: 2026-01-01
owner: TBD
review_by: 2026-07-01
status: draft
ai_generated: false
sources: []
---

# Architecture knowledge

Status: draft. Agents write drafts only; a human approves. Mark anything unverified as ASSUMPTION.

<!-- section: standards -->
## Standards

Conventions every change must follow: naming, testing, security, review. `Quality` names the quality
characteristic of ISO/IEC 25010 a standard serves (performance efficiency, compatibility, interaction
capability, reliability, security, maintainability, flexibility, safety, or `other: <name>`); leave it empty for
a convention that is not about quality. Requirements cite these rows instead of repeating them.

| ID | Standard | Quality | Applies to | Source |
|----|----------|---------|------------|--------|
| RULE-101 | Example: all secrets come from environment variables | security | all services | ASSUMPTION |

<!-- section: systems -->
## Systems

The systems that exist, what each is responsible for, and who owns it.

| ID | System | Responsibility | Owner |
|----|--------|----------------|-------|
| SYS-001 | Example: storefront | Customer-facing web shop | TBD |

<!-- section: data-sources -->
## Data sources

Where facts come from. Say what an agent should do when a source is unavailable or incomplete.

| ID | Source | Holds | Freshness | When data is missing |
|----|--------|-------|-----------|----------------------|
| SRC-001 | Example: orders database | Orders and payments | Hourly | Ask the owner; do not infer values |

<!-- section: agent-access -->
## Agent access

What agents may read and write, and what needs a human.

| Resource | Read | Write | Needs human approval |
|----------|------|-------|----------------------|
| knowledge/ | yes | drafts only | yes |

<!-- section: decisions -->
## Decisions

Architecture decision records, one row each. Link to a longer note when needed.

| ID | Decision | Date | Status |
|----|----------|------|--------|
| ADR-001 | Example: use one shared library for checks | 2026-01-01 | proposed |

<!-- section: open-questions -->
## Open questions

Questions that block a confident answer. Resolve them or turn them into decisions.

| ID | Question | Owner | Status |
|----|----------|-------|--------|
| Q-201 | Example: which system is the source of truth for stock? | TBD | open |

<!-- section: agent-rules -->
## Agent rules

- Write drafts only; never set `status: approved`.
- Cite a source for every claim, or label it ASSUMPTION.
- Respect the access table above; ask when a resource is not listed.
