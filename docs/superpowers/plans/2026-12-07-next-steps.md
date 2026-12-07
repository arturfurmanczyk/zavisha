# Next Steps After Every Command Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Every Zavisha skill ends with a short "What next" block, and `/zavisha:init` ends with "ready, start working".

**Architecture:** One shared rule in the `CLAUDE.md` block. A `## Next steps` section in each of the 33 repository skills. A repository-only lint check (`lint_next_steps`) run by `scripts/check_all.py`. The generic `lint_skill` stays unchanged, because it also checks users' own skills.

**Tech Stack:** Python 3.11, pytest, Markdown skills.

**Spec:** `docs/superpowers/specs/2026-12-07-next-steps-design.md`

## Global Constraints

- The "What next" block has at most about five lines plus one question asked with the question tool (options to click).
- Shape of the block: one line on where the work stands, one recommended next command, at most two alternatives.
- "Commit" is never called "approve". In Polish, "zatwierdź" means only `/zavisha:approve`; a commit is "zapisz w git (commit)".
- Nothing runs without the user's click, and nothing is merged to `main` without the user's explicit choice.
- Heading `## Next steps` placed directly before `## Hard rules` (or at the end when a skill has no `## Hard rules`).
- Version: all five `plugin.json` files and `.claude-plugin/marketplace.json` go to `0.7.0`, with a `## [0.7.0]` CHANGELOG section.
- Files keep LF line endings.

## Review Focus

- A next-steps line names a command that does not exist, for example a typo like `/zavisha:aprove`. The lint must fail it (Task 2 test).
- The init ending in a repository **with** a remote must not offer a local merge, and one **without** a remote must not offer a push. Task 4 states both branches in SKILL.md, and a text test checks them.
- An internal skill (`skill-card`, `artifact-review`) points back to the command that called it, not to a random next step. Builder's call: Task 3 decides this in its text.
- A user who clicks "commit the drafts" must still read that the drafts are not approved. Task 4 text test checks that `/zavisha:approve` appears in the drafts question.
- `skill_lint` on a user's own skill (the demo fixture) must still pass without a `## Next steps` section. Task 2 test: `test_lint_passes_demo_skill` stays green.

---

### Task 1: Shared rule in the CLAUDE.md block

**Files:**
- Modify: `plugins/zavisha/templates/project/claude-md-block.md` (Standing rules)
- Test: `tests/test_scaffold.py`

- [ ] **Step 1: Write the failing test** `test_claude_md_block_has_next_steps_rule`: the block contains `What next` and `never "approve"`.
- [ ] **Step 2: Run it:** `uv run pytest tests/test_scaffold.py -k next_steps_rule -q` → FAIL.
- [ ] **Step 3: Add one standing rule:** end every Zavisha command with "What next" (where the work stands, the recommended next command, at most two alternatives, asked with the question tool); call a commit "commit" (in Polish "zapisz w git"), never "approve", which is only `/zavisha:approve`.
- [ ] **Step 4: Run the test** → PASS.
- [ ] **Step 5: Commit** `feat(templates): what-next rule in the CLAUDE.md block`.

### Task 2: Repository lint for next steps

**Files:**
- Modify: `core/zavisha_core/skill_lint.py`, `scripts/check_all.py`
- Test: `tests/test_skill_lint.py`

**Interfaces:**
- Produces: `repo_commands(plugins_root: Path) -> set[str]`, which returns `/<plugin dir>:<skill dir>` for every `plugins/*/skills/*/SKILL.md`. Also `lint_next_steps(skill_dir: Path, commands: set[str]) -> list[CheckResult]`, with check ids `skill.next-steps` (heading present) and `skill.next-steps.refs` (every `/x:y` in that section is in `commands`).

- [ ] **Step 1: Write failing tests:**
  - `test_next_steps_missing_heading_fails`;
  - `test_next_steps_unknown_command_fails` (section names `/zavisha:aprove`, message contains `aprove`);
  - `test_next_steps_known_commands_pass`;
  - `test_repo_commands_lists_real_skills` (contains `/zavisha:init` and `/analyst:user-stories`).

  `test_lint_passes_demo_skill` stays unchanged.
- [ ] **Step 2: Run** `uv run pytest tests/test_skill_lint.py -q` → the 4 new tests fail.
- [ ] **Step 3: Implement** both functions. The section spans from `## Next steps` to the next `## ` heading. Command pattern: `/[a-z0-9-]+:[a-z0-9-]+`.
- [ ] **Step 4: Run the tests** → PASS.
- [ ] **Step 5: Wire up `check_all.py`:** call `lint_next_steps` for every repository skill. It fails until Tasks 3–4 are done, so commit Tasks 2–4 together, or keep the wiring until Task 4.
- [ ] **Step 6: Commit** after Task 4 is green.

### Task 3: `## Next steps` in every skill except init

**Files:** 32 `plugins/*/skills/*/SKILL.md` (all but `zavisha/init`).

- [ ] **Step 1: For each skill, write the section** from what the skill already says. Move existing "next step" sentences into it (`user-stories`, `requirements-spec`, `interview-plan`, `as-is-architecture`, `ingest`, `prototype`, `upgrade`, `anonymize`). Give one outcome per line: success → the recommended command; failed check → fix and run the same command again. Add one line repeating the shared rule (the block shape and the question tool), because skills in a project without the block do not see `CLAUDE.md`.
- [ ] **Step 2: Internal skills** (`skill-card`, `artifact-review`): point back to the calling command (`/zavisha:start` and the gate or approve chain respectively).
- [ ] **Step 3: Run** `uv run python scripts/check_all.py --no-pytest`: only init fails `skill.next-steps`.

### Task 4: Init ending

**Files:**
- Modify: `plugins/zavisha/skills/init/SKILL.md` (steps 5–7, Hard rules, new `## Next steps`)
- Test: `tests/test_scaffold.py` (text test)

- [ ] **Step 1: Write failing text test** `test_init_skill_ends_with_ready_and_branch_choice`. SKILL.md contains:
  - `Zavisha is ready`, `/zavisha:start`, `/zavisha:ingest`, `/zavisha:approve`, `/zavisha:doctor`;
  - `with a remote` next to `pull request`, and `without one` next to `merge`;
  - `without the user's explicit choice`.

  It must not contain `Never merge to \`main\`, and`.
- [ ] **Step 2: Run** → FAIL.
- [ ] **Step 3: Rewrite the ending** per the spec, in this order:
  1. after the apply: commit the init files (recommended) or leave them for review;
  2. knowledge recovery: its question says "commit the drafts" and that approval comes later with `/zavisha:approve`;
  3. "Zavisha is ready" map, at most five lines;
  4. branch: with a remote, push and a pull request; without one, merge `zavisha/init` into `main` locally. Each only after a click.

  Change the hard rule to "never merge to main without the user's explicit choice".
- [ ] **Step 4: Run the test and** `uv run python scripts/check_all.py` → all green.
- [ ] **Step 5: Commit** Tasks 2–4: `feat(skills): next steps after every command`.

### Task 5: Version 0.7.0

**Files:** `.claude-plugin/marketplace.json`, `plugins/*/.claude-plugin/plugin.json`, `CHANGELOG.md`

- [ ] **Step 1:** Change `0.6.0` to `0.7.0` in all six manifests, and add a `## [0.7.0]` CHANGELOG section listing the Added and Changed items from the spec.
- [ ] **Step 2: Run** `uv run python scripts/check_all.py` → all green.
- [ ] **Step 3: Commit** `chore(release): 0.7.0`, then push and open a PR.
