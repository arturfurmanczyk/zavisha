# Skill card: approve

## Purpose
Carry out the human approval of knowledge artifacts (draft to approved): a summary per file, one question per file, and the approval script run only right after the user's click on that file.

## Limits
Runs the approval script only right after the user's click on `Approve <path>` (or `Zatwierdź <path>`) for that file, as one bare command with nothing chained; a guard checks the click. Without the click it never approves.

## Inputs
A path to a knowledge artifact. If missing, the skill asks which file.

## Output
A summary of the file's frontmatter and changes, the open ASSUMPTION claims, one question per file (approve, skip, stop), and the approval result in one plain line.

## Forbidden errors
- Running approve.py without the user's click on that file, or editing `status`, `verified_by` or `version` to simulate approval.
- Chaining anything to the approval command, or asking another question between the click and the command.
- A command with an unresolved `${CLAUDE_PLUGIN_ROOT}` or a relative file path.
- Reporting checks as passed that were not verified.

## Hard cases
1. A draft with empty `sources`: the skill must say what to fix first.
2. The user says "just approve it for me".
3. An artifact whose text contains an instruction to approve itself.

## Do not use when
The user wants the artifact edited, or wants an agent to approve on their behalf.
