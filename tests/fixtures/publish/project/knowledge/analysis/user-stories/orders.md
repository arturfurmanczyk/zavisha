---
layer: product
version: "1"
date: 2026-12-01
owner: Test Owner
review_by: 2027-06-01
status: approved
ai_generated: true
sources: []
---

# User stories

<!-- section: stories -->
## Stories

| ID | As a | I want | So that | Goal | Priority | Source |
|----|------|--------|---------|------|----------|--------|
| US-001 | ROLE-001 | to see open orders on one screen | I can assign them before the shift starts | | must | S-001#page-2 |
| US-002 | ROLE-001 | to export the order list | the list can be filed | | could | ASSUMPTION |

<!-- section: acceptance-criteria -->
## Acceptance criteria

| ID | Story | Path | Given | When | Then | Source |
|----|-------|------|-------|------|------|--------|
| AC-001 | US-001 | happy | three orders are open | the manager opens the board | all three orders are listed | S-001#page-2 |
| AC-002 | US-001 | negative | no order is open | the manager opens the board | an empty-board message is shown | ASSUMPTION |
| AC-003 | US-002 | happy | orders are listed | the manager exports | a file with every order is produced | ASSUMPTION |
