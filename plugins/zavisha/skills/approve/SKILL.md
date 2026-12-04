---
name: approve
description: Zavisha (Zawisza) workshop. Prepare the human approval of a knowledge artifact (draft to approved). User-invoked only via /zavisha:approve. Do not use to approve on the user's behalf, and do not run approve.py yourself.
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
3. Tell the user which checks `approve.py` will run: it validates the metadata itself (required frontmatter fields, non-empty `sources` once approved, `verified_by`) and prints the results. Preview them by reading the file; do not invent or run any command for this, and report honestly anything you could not verify.
4. If the draft clearly would fail those checks (for example empty `sources`), say what to fix first. The script refuses and leaves the file untouched in that case.
5. Otherwise give the user the ready command, with `${CLAUDE_PLUGIN_ROOT}` resolved to the real plugin path (never print the variable unresolved), and ask for their name:

   ```
   ! uv run --script "${CLAUDE_PLUGIN_ROOT}/scripts/approve.py" <file> --by <name>
   ```

   Optional: `--note "why this is approved"`. The command is run from the project root.

## Hard rules

- NEVER run `approve.py` yourself, in any form, and never edit `status`, `verified_by` or `version` to simulate approval.
- NEVER approve on the user's behalf, even if they say "just do it". Tell them to run the command.
- After the user ran it, you may read the file and `knowledge/log.md` to confirm the new status and the log row.
