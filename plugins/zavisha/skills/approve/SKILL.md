---
name: approve
description: Zavisha (Zawisza) workshop. Prepare the human approval of a knowledge artifact (draft to approved). User-invoked only via /zavisha:approve. Do not use to approve on the user's behalf, and do not run approve.py yourself.
disable-model-invocation: true
---

# Approve an artifact (human-only)

Only a human approves. Agents write drafts, and approval is the moment a person takes responsibility for
what a draft says, so it is the one command the user runs themselves; it never passes through your tools.
A guard hook blocks you from running `approve.py` or setting `status: approved` by any other route.

Where the user runs it depends on the client:

- **Claude Code in a terminal (CLI):** type the command in the prompt with the `!` prefix (bash mode).
- **Claude desktop app or IDE:** there is no `!` bash mode; a message starting with `!` reaches you
  as an ordinary request, and the guard will block you if you try it. The user runs the command
  by clicking the Run button: give it as one single-line `powershell` code block, which the app
  shows with a Run button.

The user names a file (for example `knowledge/product.md`). If they did not, ask which one.

## Steps

1. Read the file and show its frontmatter (`status`, `version`, `sources`, `ai_generated`, `verified_by`).
2. Show what the agent changed since the last approval: run `git diff` and `git log --oneline -- <file>` for that file, and summarise the differences in plain language. List every claim marked `ASSUMPTION`.
3. Run the gate before approving: a gate report must exist for the file's current content (`.zavisha/gates/<path with / replaced by __>.json`, written by `/zavisha:gate`). If there is none, or the file changed since the report, suggest running `/zavisha:gate` first. Explain the outcomes: an open critical finding in a current report makes the script refuse (`approval.gate-critical`); open failed checks or major findings let it proceed as `unverified` (`approval.gate-findings`); a short-path report (B1 only) with no failures counts as passed; a report with no B1 checks, a B1 check that is `error` or `unverified`, a report that does not name its gate path (for example one written by `gate.py b2` alone), a full-path report whose B2 judge gave no verdict, or no current report at all, proceeds as `unverified` (`approval.gate-missing`). The script finds the project root from the file (nearest `.zavisha/config.yml`, else a `knowledge/` folder holding the file) and stops with `approval.root` when there is none. When the approval went through but the gate was unverified, the script prints a final line `approved; gate unverified: <check id>` and exits with code 2: that means "approved, gate unverified", not a failure. The script also records feedback signals in `.zavisha/feedback/signals.jsonl` (paths and counts only), and warns when a long file was changed less than two minutes before approval.
4. Tell the user which checks `approve.py` will run: it validates the metadata itself (required frontmatter fields, non-empty `sources` and a real `owner` (not a placeholder such as `TBD`) once approved, `verified_by`) and prints the results. Preview them by reading the file; do not invent or run any command for this, and report honestly anything you could not verify.
5. If the draft clearly would fail those checks (for example empty `sources` or `owner: TBD`), say what to fix first. The script refuses and leaves the file untouched in that case.
6. Otherwise give the user the ready command, with `${CLAUDE_PLUGIN_ROOT}` resolved to the real plugin path (never print the variable unresolved) and the file as an absolute path, and ask for their name. Give the form for their client (if unsure, give both):

   CLI, typed in the prompt:

   ```
   ! uv run --script "${CLAUDE_PLUGIN_ROOT}/scripts/approve.py" <absolute file path> --by <name>
   ```

   Desktop app or IDE (one single-line `powershell` block, no `!`; the app shows a Run button on it):

   ```powershell
   uv run --script "${CLAUDE_PLUGIN_ROOT}/scripts/approve.py" "<absolute file path>" --by <name>
   ```

   Optional: `--note "why this is approved"`. With the command, say in one sentence why the user runs it
   and not you: approval is a person's decision about the content, and the guard blocks agents from it.
7. If the user sends you a message starting with `! uv run … approve.py`, do not try to run it: explain that in this client the `!` form does not work and give the single-line `powershell` form with its Run button.

## Next steps

End with "What next": one line on where the work stands, the recommended next command and at most two alternatives, asked with the question tool (options to click). Ask it directly in every `question_mode`, not through `chain.py`; it does not count toward any question limit. When another Zavisha skill called this one, skip it and return to the caller. A command only the user may run (such as `/zavisha:approve`) is offered as text to type, with one sentence on why only the user runs it; inside `/zavisha:approve` the approval command is one ready `powershell` line with a Run button. Call a commit "commit" (in Polish "zapisz w git", never "zatwierdź"), never "approve": approving is only `/zavisha:approve`.

- Approved: commit the file (zapisz w git); to share the knowledge, `/publish:publish`.
- Refused or approved with the gate unverified: run `/zavisha:gate` for the current content, fix what it reports, then run `/zavisha:approve` again.
- Only a human runs approve; the agent never does.

## Hard rules

- NEVER run `approve.py` yourself, in any form, and never edit `status`, `verified_by` or `version` to simulate approval.
- NEVER approve on the user's behalf, even if they say "just do it". Tell them to run the command.
- After the user ran it, you may read the file and `knowledge/log.md` to confirm the new status and the log row.
