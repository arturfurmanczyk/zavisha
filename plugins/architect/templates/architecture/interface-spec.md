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
