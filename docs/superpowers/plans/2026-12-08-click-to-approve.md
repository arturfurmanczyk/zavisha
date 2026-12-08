# Click to Approve Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Approval becomes a click on "Approve <file>" in the question tool. The agent then runs `approve.py`, and the guard allows it only after a matching, unused click by the user.

**Architecture:**
- A new core module reads the session transcript and checks the click. `guard.decide` uses it for approval commands and returns an `allow` decision.
- `guard_hook.py` turns `allow` into `permissionDecision: "allow"`. It fails closed for approval commands.
- The approval deny rules move to a retired list that `merge_settings` removes, so `/zavisha:upgrade` cleans existing projects.
- Skills and the CLAUDE.md block describe approval as a click.

**Tech Stack:** Python 3.11, pytest, `uv run`, Markdown skills. Checks: `uv run python scripts/check_all.py` (about 9 min).

**Spec:** `docs/superpowers/specs/2026-12-08-click-to-approve-design.md`

## Global Constraints

- **Labels:** approval option labels are exactly `Approve <path>` and `Zatwierdź <path>`, where `<path>` is the file path relative to the project root, using `/`. Skip is `Skip <path>` / `Pomiń <path>`, stop is `Stop` / `Zakończ`.
- **The only command shape allowed:** `uv run --script "<...>/scripts/approve.py" "<file>" --by "<name>"`, optionally followed by `--note "<text>"`.
  - The `<file>` value may be absolute or relative to the project root.
  - Any of `;`, `&`, `|`, `<`, `>`, backtick, `$(`, a newline, or a second approval marker blocks the command.
- **Used clicks** are recorded in `.zavisha/state/approval-clicks.jsonl`, one JSON object per line: `{"tool_use_id", "file", "time"}`.
- **Fail closed** for approval commands on any error; ordinary commands keep the current fail-open behaviour.
- **Never change** what `approve.py` checks or writes, or the rule that blocks agents from writing `status: approved`.
- **Files and encoding:**
  - edit `core/zavisha_core/*` only, then `python scripts/sync_core.py` (never edit `plugins/*/lib` by hand);
  - every file is LF;
  - write scripts to the scratchpad, not through Bash heredocs.
- **Commands:** no shell command may contain the text `approve.py`, because the current guard blocks it. Use the Read and Grep tools for that file.
- **Wording and attribution:**
  - Zavisha is masculine in Polish;
  - a commit is "zapisz w git", never "zatwierdź";
  - commits end with `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`.
- **Version:** 0.10.0 in all 6 manifests, plus a CHANGELOG entry.

## Review Focus

- **A click for file A, a command for file B:** blocked, and nothing is recorded as used. Test in Task 1.
- **A second approval with the same click** (the same message or a later one): blocked. Test in Task 1.
- **A message typed by the user after the click, or a newer question:** the old click no longer counts. Test in Task 1.
- **A valid click with a chained command** (`... --by "A" ; rm x`): blocked. Test in Task 1.
- **A missing, unreadable or garbled transcript, or bad hook input that mentions `approve.py`:** blocked with the Run-button fallback message. Test in Tasks 1 and 2.

---

### Task 1: click check in the guard

**Files:**
- Create: `core/zavisha_core/approval_click.py`
- Modify: `core/zavisha_core/guard.py`
- Test: `tests/test_approval_click.py` (new), `tests/test_guard.py`

**Interfaces:**
- Produces:
  - in `approval_click.py`:
    - `APPROVE_PREFIXES = ("Approve ", "Zatwierdź ")`
    - `CLICKS_FILE = Path(".zavisha/state/approval-clicks.jsonl")`
    - `parse_command(command: str) -> ApprovalCall | None`, where `ApprovalCall(file: str, by: str, note: str | None)`; returns None when the shape is wrong
    - `latest_click(transcript: Path) -> Click | None`, where `Click(tool_use_id: str, answers: list[str])`. It raises `ClickError` when the file is unreadable or a record cannot be understood.
    - `check(command: str, transcript_path: str | None, root: Path) -> GuardDecision`, which records the click as used on success
  - in `guard.py`: `GuardDecision` gains `allow: bool = False`.

- [ ] **Step 1: Write the tests in `tests/test_approval_click.py`.**
  - Fixtures write transcript JSON lines in the recorded shape:
    - an assistant record with a `tool_use` of `AskUserQuestion`;
    - a `type: "user"` record with a `tool_result` for that id and `toolUseResult: {"questions": [...], "answers": {"<q>": "<label>"}}`;
    - optional typed user messages (`type: "user"`, a text content item, no `isMeta`);
    - optional other tool results.
  - Each test calls `check()`. Cases and their results:

    | Case | Result |
    | --- | --- |
    | Matching click | `allow=True`; one line appended to `CLICKS_FILE` |
    | Polish label `Zatwierdź knowledge/product.md` | allowed |
    | An absolute `<file>` that resolves to the clicked path | allowed |
    | Click for `knowledge/domain.md`, command for `knowledge/product.md` | blocked; nothing recorded |
    | Same click used twice | second call blocked |
    | A typed user message after the click | blocked |
    | A newer question answered `Skip knowledge/product.md` | blocked |
    | Other tool results after the click (task-list updates) | allowed |
    | Answer `Skip …` or free text | blocked |
    | `transcript_path` missing, file missing, or a corrupt line in the scanned part | blocked; message says the click could not be checked and gives the Run-button line |
    | Chained or redirected command, a second marker, a newline | blocked |
    | `parse_command` with Bash-style and PowerShell-style double quotes, including a Windows path with backslashes | parsed |

- [ ] **Step 2: In `tests/test_guard.py`, add tests:**
  - `decide()` with an approval command, a valid click and `transcript_path` returns `allow=True`.
  - Without a click it still blocks. Keep the existing block tests.
  - The guard blocks Write/Edit/MultiEdit/NotebookEdit on a path under `.zavisha/state/` or under the transcript's folder.
  - The guard blocks a shell command that names `.zavisha/state` or that folder.
- [ ] **Step 3: Run `uv run pytest tests/test_approval_click.py tests/test_guard.py -q`.** The new tests fail.
- [ ] **Step 4: Implement.**
  - The transcript is read from the end; stop at the first typed user message or answered question.
  - `guard.decide`: for a shell command with a marker, return `approval_click.check(...)`.
  - The project root comes from `project_root` as today.
  - Protected paths: `.zavisha/state/` under the root, the parent folder of `transcript_path`, and `~/.claude/projects/`.
- [ ] **Step 5: Run the tests, then `python scripts/sync_core.py`.** All tests pass.
- [ ] **Step 6: Commit** `feat(guard): allow approval only after the user's click on that file`.

### Task 2: the hook allows after a click and fails closed for approvals

**Files:**
- Modify: `plugins/zavisha/scripts/guard_hook.py`
- Test: `tests/test_guard.py`

**Interfaces:**
- Consumes: `GuardDecision.allow` from Task 1.
- Produces: on `allow`, the hook prints `{"hookSpecificOutput": {"hookEventName": "PreToolUse", "permissionDecision": "allow", "permissionDecisionReason": "<one line: approved by the user's click on <path>>"}}` to stdout and exits 0.

- [ ] **Step 1: Write the subprocess tests (existing `_run` helper):**
  - A valid click gives exit 0, and stdout parses to that JSON.
  - Unparseable input whose raw text contains `approve.py` gives exit 2.
  - Unparseable input without a marker still gives exit 0.
  - When `decide` raises on an approval command, the hook exits 2; for other commands it exits 0. Simulate the error with a transcript path that is a directory.
- [ ] **Step 2: Run them.** They fail.
- [ ] **Step 3: Implement** in `guard_hook.py`. Decide on the raw stdin text: check for a marker before parsing.
- [ ] **Step 4: Run** `uv run pytest tests/test_guard.py tests/test_session_check.py -q`. All tests pass, and the session self-test still reports the guard as active.
- [ ] **Step 5: Commit** `feat(guard): permission allow after a click; fail closed for approvals`.

### Task 3: settings and ignore rules

**Files:**
- Modify: `core/zavisha_core/scaffold.py`, `plugins/zavisha/templates/project/gitignore-block.txt`
- Test: `tests/test_scaffold.py`, `tests/test_upgrade.py`

**Interfaces:**
- Produces in `scaffold.py`:
  - `DENY_RULES = ["Read(raw/**)"]`
  - `RETIRED_DENY_RULES = ["Bash(*approve.py*)", "PowerShell(*approve.py*)"]`
  - `merge_settings` removes retired rules from `permissions.deny` and keeps every other user rule.

- [ ] **Step 1: Write the tests:**
  - `merge_settings` with an existing deny list `["Bash(*approve.py*)", "Bash(rm *)"]` returns `["Bash(rm *)", "Read(raw/**)"]`.
  - A new project gets no approval deny rule.
  - The gitignore block contains `.zavisha/state/`.
  - An upgrade preview of a project with the old rules shows `.claude/settings.json` as `update`, and its diff removes the two rules.
- [ ] **Step 2: Run the tests.** They fail.
- [ ] **Step 3: Implement, then run `python scripts/sync_core.py`.**
- [ ] **Step 4: Run** `uv run pytest tests/test_scaffold.py tests/test_upgrade.py -q`. All tests pass.
- [ ] **Step 5: Commit** `feat(scaffold): retire the approval deny rules; ignore .zavisha/state`.

### Task 4: skills and the CLAUDE.md block

**Files:**
- Modify:
  - `plugins/zavisha/skills/approve/SKILL.md`, `plugins/zavisha/skills/gate/SKILL.md`;
  - `plugins/zavisha/templates/project/claude-md-block.md`;
  - the shared "What next" sentence in all `plugins/*/skills/*/SKILL.md`;
  - `core/zavisha_core/skill_lint.py`.
- Test: `tests/test_scaffold.py`, `tests/test_skill_lint.py`, `tests/test_analyst_skill_text.py` (only if it pins the old sentence)

**Exact copy:**
- **Old shared sentence:**
  `A command only the user may run (such as `/zavisha:approve`) is offered as text to type, with one sentence on why only the user runs it; inside `/zavisha:approve` the approval command is one ready `powershell` line with a Run button.`
- **New shared sentence:**
  `Approval is a click too: offer `/zavisha:approve` as an option, and inside it the user approves each file by clicking "Approve <file>", after which you run the approval; the guard lets it through only after that click.`
- **Guided-steps bullet:**
  - `Never ask the user to type or run a command, except approval.` becomes `Never ask the user to type or run a command.`
  - Add a sentence: `Run an approval only right after the user's click on "Approve <file>" for that file, never on your own.`

- [ ] **Step 1: Write the tests:**
  - The block and every SKILL.md contain `Approval is a click too`, and none contain `offered as text to type`.
  - The block has no `except approval`.
  - The approve SKILL.md has no `disable-model-invocation`.
  - The approve SKILL.md contains `Approve <path>`, `Zatwierdź <path>`, `Skip <path>` and `Stop`.
- [ ] **Step 2: Run the tests.** They fail.
- [ ] **Step 3: Rewrite the approve SKILL.md, following the spec's "Approval question" section:**
  - One name question first: git `user.name`, with "Other" for another name.
  - Per file: the summary (current steps 1–5), then one question with the three options.
  - On approve, run the exact command next. Ask no other question, and wait for no message, between the click and the command. Report the result in one plain line, then move to the next file.
  - If the guard blocks because of the old deny rules (settings still list `Bash(*approve.py*)`), say so plainly. Offer "Update Zavisha in this project (Recommended)", which runs `/zavisha:upgrade`, or "Approve with the Run button this time", which gives the current one-line form.
  - Keep the hard rules: never approve without that click, and never edit `status`, `verified_by` or `version`.
  - The description no longer says "User-invoked only".
- [ ] **Step 4: Gate SKILL.md:**
  - "What next" offers "Approve the checked files (Recommended)", which starts `/zavisha:approve` on the files that passed.
  - The hard rule becomes "Never run the approval script except inside `/zavisha:approve`, right after the user's click on that file".
- [ ] **Step 5: Update the block bullet and bulk-replace the shared sentence.** Use a scratchpad script that writes with `write_bytes`.
- [ ] **Step 6: Update `skill_lint`.**
  - The `skill.user-commands` exemption stays for `/zavisha:approve` lines.
  - Adjust the exemption only if the new copy trips the lint.
- [ ] **Step 7: Run `uv run python scripts/check_all.py`.** No row may be failed.
- [ ] **Step 8: Commit** `docs(skills): approval is a click checked by the guard`.

### Task 5: docs, version, and a live check

**Files:** `README.md`, `README.pl.md`, `docs/customization.md`, `docs/customization.pl.md`, `docs/development.md` (only the lines that describe approval as a command), the 6 manifests, `CHANGELOG.md`

- [ ] **Step 1: Docs.** Describe approval as a click that the guard checks against the session record, with the Run-button line as the fallback.
- [ ] **Step 2: Version and CHANGELOG.**
  - Set 0.10.0 in all manifests.
  - Add a `## [0.10.0]` CHANGELOG entry:
    - **Changed:** approval by click, the guard check, retired deny rules, `.zavisha/state/`;
    - a note that existing projects run `/zavisha:upgrade` once.
- [ ] **Step 3: Run `uv run python scripts/check_all.py`.** No row may be failed, and every file is LF.
- [ ] **Step 4: Commit** `chore: release 0.10.0`.
- [ ] **Step 5: Live check, done by the controller with the user after the plugins are updated.**
  - In a test project on the default permission mode, run `/zavisha:approve` on one draft.
  - Confirm there is no second "Allow this command?" dialog after the click.
  - Confirm the file ends up `approved`.
  - Confirm that a second approval without a click is blocked.
