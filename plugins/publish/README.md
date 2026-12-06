# publish

Publishing approved user stories and requirements to ClickUp or Jira with a dry-run plan, a ledger and a guarded apply loop. The repo stays the source of truth.

Version 0.5.0. Skills: `/publish:publish` (modes `setup`, `plan`, `apply`, `status`) and `/publish:tracker-import`. Script: `scripts/publish.py` (`setup`, `fetch-list`, `observe`, `plan`, `next`, `record`, `readback`, `adopt`, `status`, `import`). Hook: `scripts/tracker_guard.py` (`PreToolUse`).

- It works through your logged-in tracker MCP server; Zavisha reads no API token. Python never calls a tracker: it prints each call and the skill runs it.
- Only `approved` files are published. A write happens only after you agree to a specific `plan_id`, one operation at a time, with a read-back and a permission prompt from the guard hook.
- The identity of each item lives only in a text custom field `Zavisha ID`, created by a human in the tracker: matching uses only that field, the id never appears in a title or comment, and the description cites it only as part of the source reference. Zavisha never deletes or merges an item (the guard blocks deletes and merges) and never changes status, assignees, due date, priority or tags.
- The guard hook runs `python`: it must be on PATH (`/zavisha:doctor` checks it in `doctor.publish.guard_python`). Each current operation lets its write through once. During an apply loop only reads pass; outside a loop other tracker tools pass, except deletes, merges and the four writes.
- Not tested against a real tracker yet; no translation, a Markdown subset, no deletes. See the [README](../../README.md), [CHANGELOG](../../CHANGELOG.md) and [docs/development.md](../../docs/development.md).
