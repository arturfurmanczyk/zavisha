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

In the diagram a container is drawn as a database (a cylinder) only when its `Technology` names nothing but
database technology: every part of the cell (split at `,` `;` `+` `/` and "and") names a database product
(PostgreSQL, MySQL, MariaDB, SQL Server, SQLite, Oracle Database, MongoDB, Cassandra, DynamoDB, CouchDB, Neo4j) or
the word `database`/`DB`. Anything else, caches and brokers too (Redis, Kafka, Elasticsearch), is a container.

| ID | Container | Technology | Responsibility | System | Source |
|----|-----------|------------|----------------|--------|--------|
| CNT-NNN | <container> | <technology> | <responsibility> | SYS-NNN | ASSUMPTION |

<!-- section: components -->
## Components

C4 components inside the containers.

| ID | Component | Container | Responsibility | Source |
|----|-----------|-----------|----------------|--------|
| CMP-NNN | <component> | CNT-NNN | <responsibility> | ASSUMPTION |

<!-- section: actors -->
## Actors

The people and external systems the concept names, for the diagram. `Kind` is `person` or `external`. An `ACT-`
id is unique across `knowledge/`, like a `CNT-` id.

| Id | Kind | Name | Source |
|----|------|------|--------|
| ACT-NNN | <person or external> | <name> | ASSUMPTION |

<!-- section: relations -->
## Relations

Who talks to whom, one row per arrow of the diagram. `From` and `To` cite a `CNT-` id of the containers table or an
`ACT-` id of the actors table (they do not define it). `Personal` is `personal`, `pseudonymised` or `none`.
Components are not drawn. While this table has no rows, a hand-written diagram section is kept as it is; from the
first row on, the check script draws the diagram section from the tables.

| From | To | Label | Data | Personal | Technology | Source |
|------|----|-------|------|----------|------------|--------|
| CNT-NNN | CNT-NNN | <label> | <data> | <personal, pseudonymised or none> | <technology> | ASSUMPTION |

<!-- section: diagram -->
## Diagram

Generated from the tables by the check script; do not edit by hand: change the tables and run the check again.

No data yet.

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
