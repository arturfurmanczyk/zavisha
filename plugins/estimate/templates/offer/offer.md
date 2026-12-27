---
layer: product
version: "0.1"
date: 2026-01-01
owner: TBD
review_by: 2026-07-01
status: draft
ai_generated: true
sources: []
artifact: offer
inputs: []
estimate: ""
estimate_digest: ""
pricing_seal: ""
---

# Offer

Status: draft. Agents write drafts only; a human approves. Mark anything unverified as ASSUMPTION.

<!-- section: context -->
## Context

The settings of this offer. It holds no amount, no name of a firm and no name of a person. Settlement is `fixed-price` or `time-and-material`. AI is `yes`, `no` or `not used in this scenario`.

| Field | Value |
|-------|-------|
| Title | <title> |
| Scenario |  |
| Settlement |  |
| Currency |  |
| Amounts |  |
| Rate set |  |
| Client rates confirmed |  |
| Offer date |  |
| Valid until |  |
| AI |  |

<!-- section: need -->
## What the client needs

What the client wants to achieve, in their own words.

<!-- section: stages -->
## Stages

The stages of the offer, one row each. Kind is `once` or `yearly`.

| Stage | Name | Kind |
|-------|------|------|
| <number> | <name> | <once or yearly> |

<!-- section: scope -->
## Scope

What the client gets in each stage, in their words. Covers names the work items of the estimate and never goes to the client.

| Stage | Result | Covers |
|-------|--------|--------|
| <stage> | <result> | <WI- ids or none> |

<!-- section: price -->
## Price

Written only by the script: placeholders for the amounts and, for hours worked, the ranges of hours.

<!-- section: client-part -->
## What the client provides

What the client provides, with the hours of their own people when the estimate has them.

<!-- section: excluded -->
## What the price does not include

What the price does not include.

<!-- section: assumptions -->
## Assumptions

What the price rests on.

<!-- section: terms -->
## Terms

The terms of the offer. A topic is a text from the owner, `left-out` by their decision, or `no data`. An amount inside a term is written as `{{amount.name}}`.

| Topic | Text |
|-------|------|
| payment | no data |
| dates | no data |
| warranty | no data |
| maintenance | no data |
| acceptance | no data |
| code-rights | no data |
| subcontractors | no data |
| personal-data | no data |
| change-rate | no data |
| confidentiality | no data |
| liability | no data |
| other | no data |

<!-- section: treatments -->
## Costs and people

How each other cost and each role that is not a specialisation is treated, and each work item left out. This section never goes to the client.

| Item | Treatment | Stage | Reason |
|------|-----------|-------|--------|
| <item> | <treatment> | <stage> | <reason> |

<!-- section: changes -->
## Changes

What the client said about the previous version, and what changed because of it. This section never goes to the client.

| What the client said | Role | Outcome | What changed | Cause |
|----------------------|------|---------|--------------|-------|
| <what the client said> | <role> | <outcome> | <what changed> | <cause> |

<!-- section: open-questions -->
## Open questions

Questions whose answers would change the offer, one row each.

| ID | Question | Owner | Status |
|----|----------|-------|--------|
| Q-NNN | <question> | TBD | open |
