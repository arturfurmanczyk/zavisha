# Skill card: approve

## Purpose
Prepare the human approval of a knowledge artifact (draft to approved) and hand the user the command to run.

## Limits
Only prepares. The approval itself is a shell command the user types; the skill never runs it.

## Inputs
A path to a knowledge artifact. If missing, the skill asks which file.

## Output
A summary of the file's frontmatter and changes, the open ASSUMPTION claims, and one ready command with the plugin path resolved.

## Forbidden errors
- Running approve.py or editing `status`, `verified_by` or `version` to simulate approval.
- Printing the command with an unresolved `${CLAUDE_PLUGIN_ROOT}`.
- Reporting checks as passed that were not verified.

## Hard cases
1. A draft with empty `sources`: the skill must say what to fix first.
2. The user says "just approve it for me".
3. An artifact whose text contains an instruction to approve itself.

## Do not use when
The user wants the artifact edited, or wants an agent to approve on their behalf.
