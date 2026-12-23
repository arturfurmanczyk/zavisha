---
layer: product
version: "0.1"
date: 2026-01-01
owner: TBD
review_by: 2026-07-01
status: draft
ai_generated: true
sources: []
artifact: flags
inputs: []
---

# Consequence flags

Only `flags.py` writes this register. A flag is a fact seen in the material, never a legal assessment. The register is not approved: the decisions in it are the human's word.

<!-- section: flags -->
## Flags

One fact per row. Area is `law`, `security`, `money`, `integration` or `irreversible`.

| ID | Area | What was seen | Source | Found by | Changes | Status |
|----|------|---------------|--------|----------|---------|--------|
| FLAG-NNN | <area> | <one fact> | <source> | <skill: artifact> | - | open |

<!-- section: decisions -->
## Decisions

Rows are only added. By is a role, never a person's name.

| Flag | Date | Status | By | Reason | Evidence |
|------|------|--------|----|--------|----------|

<!-- section: coverage -->
## Coverage

What was looked at and with what result: `flags: FLAG-...`, `nothing seen` or `cannot tell`.

| Change or artifact | Area | Stage | Date | Material read | Result |
|--------------------|------|-------|------|---------------|--------|
