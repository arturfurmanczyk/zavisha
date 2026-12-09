---
name: triage
description: Maintainer workflow for the Zavisha workshop repo. Turn anonymised feedback exports in feedback/inbox/ into draft regression eval cases - preview the triage report, ask the maintainer before writing, then hand the drafts over for grader review. Use when the maintainer says to triage feedback or run /triage. Do not use inside a user project, to edit graders after drafting, to send or publish anything, or to approve eval cases.
disable-model-invocation: true
---

# Triage feedback into draft regression cases

This skill lives in the workshop repository (not in a plugin). It uses `scripts/triage.py`, which reads exports
written by `/zavisha:feedback` (already anonymised) and drafts `plugins/<plugin>/evals/<skill>/regression-<slug>/case.yaml`.
Run every command from the repository root.

## Steps

1. Check that `feedback/inbox/` holds at least one `export-*.md`. The folder is git-ignored; the maintainer copies
   exports there. If it is empty, say so and stop.
2. Preview (writes nothing, not even a report file):
   `uv run python scripts/triage.py --inbox feedback/inbox`
3. Show the maintainer the report as it is: groups by skill and type, duplicates, which records would get a case,
   which get none and why (unknown or ambiguous skill, type without a case, personal data found in a named field),
   and the proposed skill or template fix. The fix is text for the maintainer to decide; do not apply it.
4. Ask the maintainer whether to write the drafts. Wait for a clear yes. Without it, stop after the preview.
5. On yes, run the same command with `--write`. Report the files created and any record that was refused.
6. Tell the maintainer to review every draft before use: open each `case.yaml`, check that the `llm` grader criterion
   says what a correct answer must do, add `regex` or `tool_used` graders by hand where a mechanical check is
   possible, retag the case if it is not a `hard` one, and drop the `DRAFT from triage` prefix only after that review.
   Drafts are scored like any other case until they are reviewed or deleted.

## Rules

- The personal-data check runs at privacy level `rules` without the project's privacy dictionary, so it is a safety net, not proof that a text is clean. Read each draft for names and client details the rules cannot see.
- If the report says the parsed record count differs from the announced one, tell the maintainer; the export may be damaged and the script exits 1.
- Never edit a grader or any other part of a draft after `--write`; the review belongs to the maintainer.
- Never use `--write` without the maintainer's yes in this conversation, and never pass it on your own initiative.
- Never overwrite an existing case; the script refuses and says so.
- Never paste the contents of a feedback record into a case by hand, and never put client or personal data in a case.
- Do not run any model, API or eval run from this skill; running evals is a separate step with its own budget approval.
