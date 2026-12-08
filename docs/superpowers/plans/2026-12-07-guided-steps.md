# Guided Steps Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Zavisha guides users with explained, clickable options and does the chosen action itself, instead of handing out terminal commands. `/zavisha:upgrade` stops blocking on files it does not write.

**Architecture:**
- One shared "guided steps" rule goes in the CLAUDE.md block template, with reworded blockers in the skills that have them.
- `upgrade.py` reuses `preflight(paths=..., allow_branch=True)` and `create_branch`, as `init_apply.py` already does.
- A new skill-lint check stops skills from telling the user to run commands themselves.

**Tech Stack:** Python 3.11, pytest, `uv run`, Markdown skills. Checks: `uv run python scripts/check_all.py`.

**Spec:** `docs/superpowers/specs/2026-12-07-guided-steps-design.md`

## Global Constraints

- **After a click, the agent may:**
  - commit named files;
  - create or switch a branch;
  - add a path to `.gitignore`;
  - install a missing tool named by doctor, gate or start;
  - download a model after stating its size.
- **The agent never:**
  - stashes, moves or deletes the user's files;
  - forces anything;
  - runs approve.
- Approval stays human-only. It is given as one ready single-line `powershell` block (Run button), plus one sentence on why.
- Never act without the user's click. Options use the question tool, the recommended option first, and each has a one-line consequence.
- In Polish, a commit is "zapis w git" (never "zatwierdź"). Zavisha is masculine.
- **Files and encoding:**
  - edit `core/zavisha_core/*` only, then run `python scripts/sync_core.py` (never edit `plugins/*/lib` by hand);
  - every file is LF.
- **Version and attribution:**
  - version 0.8.0 in all 6 manifests, plus a CHANGELOG entry;
  - commits end with `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`.

## Review Focus

- **Untracked folder that upgrade does not write** (the reported case): apply passes and lists it as left untouched. Test in Task 1.
- **Uncommitted edit in `CLAUDE.md`** (a file upgrade writes): apply still refuses and names the file. Test in Task 1.
- **Upgrade run on `main`:** creates `zavisha/upgrade` and writes there. The default branch stays untouched. Test in Task 1.
- **Approve-related lines** in other skills ("a human runs approve"): the new lint must not flag them. Test in Task 2.
- **The shared "What next" line**, changed in the block and in all 33 skills: none may be left on the old wording. Test in Task 3.

---

### Task 1: upgrade writes on its own branch and ignores unrelated files

**Files:**
- Modify: `plugins/zavisha/scripts/upgrade.py`
- Test: `tests/test_upgrade.py`

**Interfaces:**
- Consumes: `preflight(root, *, command, branch_hint, paths, allow_branch)` and `create_branch(root, name)` from `zavisha_core.scaffold`.
- Produces: `UPGRADE_BRANCH = "zavisha/upgrade"` in `upgrade.py`. The preview prints a `Before writing:` block, one line `- <status>: <message>` per preflight row.

- [ ] **Step 1: Replace and add tests in `tests/test_upgrade.py`**
  - `test_apply_on_main_creates_branch`:
    - `_commit_on(project, "main")`;
    - apply returns 0;
    - `git branch --show-current` returns `zavisha/upgrade`;
    - the `CLAUDE.md` block no longer has `OLD BLOCK TEXT`;
    - `git rev-parse main` is unchanged.
    - This test replaces `test_apply_refuses_on_main`.
  - `test_apply_ignores_files_it_does_not_write`:
    - set-up: commit on `work`, then add an untracked `docs/notes/a.md`;
    - apply returns 0;
    - the output contains `left untouched: docs/notes/a.md`;
    - `docs/notes/a.md` keeps the same bytes.
    - This test replaces `test_apply_refuses_dirty_tree`.
  - `test_apply_refuses_dirty_managed_file`:
    - set-up: commit on `work`, then append a line to `CLAUDE.md`;
    - apply returns 1;
    - the output contains `CLAUDE.md` and `upgrade.preflight.clean`;
    - the snapshot is unchanged.
  - `test_preview_shows_before_writing`: on `main`, the preview prints `Before writing:` and `the branch is created before writing`.
- [ ] **Step 2: Run `uv run pytest tests/test_upgrade.py -q`.** The new tests fail.
- [ ] **Step 3: Change `upgrade.py`**
  - Compute `writes = [c.path.as_posix() for c in changes if c.action in ("create", "update")]`.
  - Preview: append the `Before writing:` block, built from `_relabel(preflight(root, command="upgrade", branch_hint=BRANCH_HINT, paths=writes, allow_branch=True))`.
  - Apply: use the same preflight. If it passes, append `_relabel([create_branch(root, UPGRADE_BRANCH)])` and stop when that fails.
  - Update the module docstring.
- [ ] **Step 4: Run `uv run pytest tests/test_upgrade.py -q`.** All tests pass.
- [ ] **Step 5: Commit** `feat(upgrade): write on zavisha/upgrade and block only on files it writes`.

### Task 2: lint check against "run it yourself" instructions

**Files:**
- Modify: `core/zavisha_core/skill_lint.py`, `scripts/check_all.py`
- Test: `tests/test_skill_lint.py`

**Interfaces:**
- Produces: `lint_user_commands(skill_dir: Path) -> list[CheckResult]`, check id `skill.user-commands`.
  - It returns exactly one result.
  - It fails when any line of SKILL.md contains (case-insensitive) one of `USER_COMMAND_PHRASES = ("for the user to run", "the human runs it", "a human runs it", "commit or stash", "let the human fix", "for a human to run")`.
  - A line that also contains `approve` is exempt.
  - The message lists the line numbers.

- [ ] **Step 1: Write tests**
  - `test_user_commands_flags_phrase`: a SKILL.md line `relay the command for the user to run` fails, and the message contains `line`.
  - `test_user_commands_allows_approve_lines`: `then a human runs it: /zavisha:approve` passes.
  - `test_user_commands_clean_passes`.
- [ ] **Step 2: Run the tests.** They fail with an ImportError.
- [ ] **Step 3: Implement `lint_user_commands`** and call it in `check_all.py` next to `lint_next_steps`.
- [ ] **Step 4: Run the tests.** They pass. `check_all.py` will now show failed `skill.user-commands` rows; Task 4 fixes them.
- [ ] **Step 5: Commit** `feat(lint): flag skills that tell the user to run commands`.

### Task 3: shared rule in the block and the "What next" line

**Files:**
- Modify: `plugins/zavisha/templates/project/claude-md-block.md` and all `plugins/*/skills/*/SKILL.md` (shared line only)
- Test: `tests/test_scaffold.py`

**Exact copy:**
- **New block bullet**, placed after the "What next" bullet:
  `When a step is blocked or needs the user, say in one or two plain sentences what happened and why it matters, explain any technical word the first time (a commit saves files in the project history), then offer two or three options with the question tool, the recommended one first, each with a one-line consequence, and after the click do it yourself. Never ask the user to type or run a command, except approval. After a click you may commit named files, create or switch a branch, add a path to .gitignore, install a missing tool, or download a model after stating its size; never stash, move or delete the user's files, and never force anything.`
- **Old sentence in the shared line:**
  `A command only the user may run (such as `/zavisha:approve`) is offered as text to type, not run on click.`
- **Replacement sentence:**
  `A command only the user may run (such as `/zavisha:approve`) is given as one ready line with a Run button, with one sentence on why only the user runs it.`

- [ ] **Step 1: Write tests**
  - `test_block_has_guided_steps_rule`: the block contains `Never ask the user to type or run a command, except approval` and `never stash, move or delete`.
  - `test_shared_next_steps_line_updated`: every SKILL.md and the block contain `one ready line with a Run button`, and none contains `offered as text to type`.
- [ ] **Step 2: Run the tests.** They fail.
- [ ] **Step 3: Apply the copy.** Use a scratchpad script for the bulk replace, written with `write_bytes` so line endings stay LF.
- [ ] **Step 4: Run the tests.** They pass.
- [ ] **Step 5: Commit** `feat: guided-steps rule and Run-button line for user-only commands`.

### Task 4: reword the blockers in the skills

**Files:**
- Modify: `plugins/zavisha/skills/{init,upgrade,doctor,gate,start,approve}/SKILL.md`, plus any other skill flagged by `skill.user-commands`.

**Per-skill changes:**
- **init:**
  - Step 5: a failed "Before writing" line offers "Commit these files (Recommended)" and "Not yet". On the click, the agent commits exactly the named files.
  - Hard rule: "Never commit the user's own files without their click on that option; never stash, move or delete them."
- **upgrade:**
  - Step 3: the branch is created by the apply (no `git switch` for the user).
  - Step 5: the same click options as init for a dirty managed file.
  - Steps 1–2: "Before writing" is shown in plain words.
  - Add commit and branch questions modelled on init steps 7–8, using `zavisha/upgrade`.
- **doctor:**
  - Section 3: every failed row becomes a question-tool option, for example "Install OpenSpec CLI (Recommended)". The agent runs the row's command after the click.
  - Model downloads state the name and size first.
  - `doctor.engine.conflict` stays the human's choice. It is offered as options; the agent deletes nothing.
- **gate:** `ollama serve` and `ollama pull` are offered as options and run after the click.
- **start:** missing review tools are offered as install options, run after the click.
- **approve:** one sentence on why only a human approves (agents write drafts; the guard blocks agents). The desktop form is one `powershell` line with a Run button.
- **init, upgrade, doctor:** each gets one line restating the guided-steps rule, because they can run without the block.

- [ ] **Step 1: Run `uv run python scripts/check_all.py`** and list the `skill.user-commands` failures.
- [ ] **Step 2: Edit each listed skill and the six above,** following the Global Constraints.
- [ ] **Step 3: Run `uv run python scripts/check_all.py`.** It shows no failed rows.
- [ ] **Step 4: Commit** `docs(skills): guide blockers with options and act after the click`.

### Task 5: version 0.8.0

**Files:** the 6 manifests, `CHANGELOG.md`

- [ ] **Step 1:** Set the version to 0.8.0 in every manifest.
- [ ] **Step 2:** Add a `## [0.8.0]` CHANGELOG entry with:
  - **Changed:** guided steps; upgrade creates its branch and blocks only on files it writes.
  - **Added:** the `skill.user-commands` lint.
  - A note that existing projects get the new block rule via `/zavisha:upgrade`.
- [ ] **Step 3: Run `uv run python scripts/check_all.py`.** It shows no failed rows, and every file is LF.
- [ ] **Step 4: Commit** `chore: release 0.8.0`.
