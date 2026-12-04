---
name: approve
description: Prepare the human approval of a knowledge artifact (draft to approved). User-invoked only via /atelier:approve. Do not use to approve on the user's behalf, and do not run approve.py yourself.
disable-model-invocation: true
---

# Approve an artifact (human-only)

Only a human approves. Agents write drafts. Approval is a shell command the user types
themselves with Claude Code's `!` prefix, so it never passes through your tools. A guard hook
blocks you from running `approve.py` or setting `status: approved` by any other route.

The user names a file (for example `knowledge/product.md`). If they did not, ask which one.

## Steps

1. Read the file and show its frontmatter (`status`, `version`, `sources`, `ai_generated`, `verified_by`).
2. Show what the agent changed since the last approval: run `git diff` and `git log --oneline -- <file>` for that file, and summarise the differences in plain language. List every claim marked `ASSUMPTION`.
3. Run the B1 checks on the file (frontmatter fields, required sections, non-empty `sources`) and report each result honestly. A check that was not run is `unverified`, not passed.
4. If any check failed, stop and say what to fix. Do not hand over the command for a file that would be refused.
5. Otherwise give the user the ready command, with `${CLAUDE_PLUGIN_ROOT}` resolved to the real plugin path (never print the variable unresolved), and ask for their name:

   ```
   ! uv run --script "${CLAUDE_PLUGIN_ROOT}/scripts/approve.py" <file> --by <name>
   ```

   Optional: `--note "why this is approved"`. The command is run from the project root.

## Hard rules

- NEVER run `approve.py` yourself, in any form, and never edit `status`, `verified_by` or `version` to simulate approval.
- NEVER approve on the user's behalf, even if they say "just do it". Tell them to run the command.
- After the user ran it, you may read the file and `knowledge/log.md` to confirm the new status and the log row.
