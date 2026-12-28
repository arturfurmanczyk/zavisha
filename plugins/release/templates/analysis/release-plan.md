---
layer: architecture
version: "0.1"
date: 2026-01-01
owner: TBD
review_by: 2026-07-01
status: draft
ai_generated: true
sources: [.zavisha/release.yml]
artifact: release-plan
inputs: []
target: ""
base: ""
release_version: ""
profile_hash: ""
---

# Release plan

One release, one commit. It says what was checked and what was not. After the approval nothing here changes; the steps are recorded in the log beside this file.

<!-- section: summary -->
## Summary

What changes for people, in 3-6 points.

<!-- section: scope -->
## Scope

| What | Value |
|------|-------|

<!-- section: trace -->
## Trace

State is `tested`, `no-test` or `unknown-id`.

| Requirement or scenario | Source | Tests | State |
|-------------------------|--------|-------|-------|

<!-- section: checks -->
## Checks

State is `passed`, `failed`, `skipped` or `unverified`. Only `passed` is a good result.

| Check | State | Commit | Date | Note |
|-------|-------|--------|------|------|

<!-- section: findings -->
## Findings

Decision is `fix` or `accept`, with a reason.

| ID | Finding | Place | Severity | Decision | Reason | By |
|----|---------|-------|----------|----------|--------|----|

<!-- section: threats -->
## Threats

Needed when the release touches security or money. Every row names a place in the code.

| ID | Entry point | What could go wrong | Protection | Place in code | Test | Flag |
|----|-------------|---------------------|------------|---------------|------|------|

<!-- section: acceptance -->
## Acceptance

Result is `pass`, `fail` or `not-checked` (with a reason in the note). A person gives the result.

| ID | Criterion | Requirement | How to check | Result | Note | By | Date |
|----|-----------|-------------|--------------|--------|------|----|------|

<!-- section: deployment -->
## Deployment

| Step | Title | Kind | Reversible |
|------|-------|------|------------|

<!-- section: rollback -->
## Rollback

What cannot be undone is said here in words.

| Step | Title | Kind | Reversible |
|------|-------|------|------------|

<!-- section: open-questions -->
## Open questions

Questions that block a confident answer. Record each in `assumptions.md` through the question budget.
