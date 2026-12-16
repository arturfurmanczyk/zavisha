# Start: problem and goal before the solution Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Every change record gets a `problem-and-goal` section that `/zavisha:start` fills before `specify`, checked by the gate as `change.problem-goal`.

**Architecture:** The section lives in the change record template (and its identical copy in the prototype plugin), localized through `pl.yml`. A pure function in core parses the section's labelled lines and is wired into the gate's change-record checks. The `start` skill text gains the intake step and the stop before `specify`.

**Tech Stack:** Python 3.12 (core, pytest), Markdown skill text, YAML eval cases.

**Spec:** `docs/superpowers/specs/2026-12-16-start-problem-and-goal-design.md`

## Global Constraints

- Section id `problem-and-goal`, first section of `change.md`, present for every way (`team`, `explore`, `full`).
- Line labels stay English in every content language: `Problem:`, `Goal:`, `Stated solution:`, `Go on without analysis:`.
- Check id `change.problem-goal`. Statuses: section missing → `skipped`; `Problem:` or `Goal:` empty or still a placeholder (`<...>`) → `failed`; way `explore`/`full` with no `PROB-\d+` or `GOAL-\d+` in the section → `unverified`; otherwise `passed`.
- `start` never writes `PROB-`/`GOAL-` rows into `knowledge/`; a number (cost, target) only from the user or a source.
- Versions: zavisha, analyst, architect, privacy, publish and marketplace `1.16.0`; `diagram` `0.8.1`; `prototype` `0.1.12`; CHANGELOG entry `## [1.16.0]`.
- Vendored core is copied only by `py -3.12 scripts/sync_core.py`.
- Commits end with `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`.

## Review Focus

- A record created before this release (no section) must not start failing the gate: `skipped`.
- A goal that just restates the solution ("Goal: build the app") — the check cannot judge meaning; the skill text and the eval rubric must catch it.
- A Polish project: heading and hint localized, labels English, check still reads the lines.
- A label written with emphasis or list marker (`- **Problem:** ...`) must still be read.
- `Go on without analysis:` present in explore/full: still `unverified`, message names it.

---

### Task 1: Section in the change record template

**Files:**
- Modify: `plugins/zavisha/templates/change/change.md`, `plugins/prototype/templates/change/change.md` (identical copy)
- Modify: `core/zavisha_core/i18n/pl.yml` (`sections:` heading `problem-and-goal: Problem i cel`; `paragraphs:` for the new hint and placeholder lines)
- Test: `tests/test_changes.py` (or the existing test module for `new_change`)

**Interfaces:**
- Produces: template text with `<!-- section: problem-and-goal -->`, heading `## Problem and goal`, a hint paragraph, and the lines
  `Problem: <whose pain and what it costs; cite a PROB- id, a source or ASSUMPTION>`,
  `Goal: <the change in the world and its measure; cite a GOAL- id, a source or ASSUMPTION>`,
  `Stated solution: <what the client asked for, or none>`.

- [ ] **Step 1: Write failing tests** `test_new_change_has_problem_and_goal_first[team|explore|full]` (section id is the first `<!-- section: ... -->` of the record and holds the three labels) and `test_problem_and_goal_localized_pl` (with `language: pl`: heading `Problem i cel`, labels still `Problem:`/`Goal:`/`Stated solution:`).
- [ ] **Step 2: Run** `py -3.12 -m pytest tests -k problem_and_goal -q` — expect FAIL.
- [ ] **Step 3: Edit both templates identically and `pl.yml`.**
- [ ] **Step 4: Run** the tests above and the template identity / i18n lint tests (`py -3.12 -m pytest tests -k "i18n or template or prototype" -q`) — expect PASS.
- [ ] **Step 5: Commit.**

### Task 2: Gate check `change.problem-goal`

**Files:**
- Modify: `core/zavisha_core/gates.py` (`_record_checks` calls the new function)
- Create or modify: `core/zavisha_core/changes.py` — `check_problem_goal(art: Artifact) -> list[CheckResult]`
- Test: `tests/test_gates.py` (update `_change_record` fixture to fill the three lines; new tests)

**Interfaces:**
- Consumes: `Artifact.sections`, `Artifact.meta["way"]` (from `parse_artifact`), `_result`.
- Produces: `check_problem_goal(art) -> list[CheckResult]`, exactly one result with id `change.problem-goal`.

- [ ] **Step 1: Write failing tests:**
  - `test_problem_goal_missing_section_skipped` → `SKIPPED`;
  - `test_problem_goal_placeholder_failed` (fresh `new_change` record) → `FAILED`;
  - `test_problem_goal_team_assumption_passed` (`Problem: couriers report late (ASSUMPTION)`, `Goal: fewer calls (ASSUMPTION)`) → `PASSED`;
  - `test_problem_goal_explore_without_ids_unverified` → `UNVERIFIED`; with `Go on without analysis: ROLE-001, 2026-12-16` still `UNVERIFIED` and the message contains `Go on without analysis`;
  - `test_problem_goal_full_with_goal_id_passed` (`Goal: GOAL-002 ...`) → `PASSED`;
  - `test_problem_goal_reads_marked_labels` (`- **Problem:** ...`) → read as filled.
  - Update `_change_record` to replace the three placeholder lines with filled ones so the existing `test_b1_change_record_is_in_scope` stays green.
- [ ] **Step 2: Run** `py -3.12 -m pytest tests/test_gates.py -q` — expect the new tests FAIL.
- [ ] **Step 3: Implement** `check_problem_goal`; read a label with `^[\s>*\-]*\**(Problem|Goal|Stated solution|Go on without analysis)\**:\**\s*(.*)$` (multiline); a value is empty when blank or matching `^<.*>$`.
- [ ] **Step 4: Run** `py -3.12 -m pytest tests/test_gates.py tests -k "change or gate" -q` — expect PASS.
- [ ] **Step 5: Run** `py -3.12 scripts/sync_core.py`, then commit core, vendored libs and tests.

### Task 3: `start` skill text, card and eval case

**Files:**
- Modify: `plugins/zavisha/skills/start/SKILL.md`, `plugins/zavisha/evals/start/card.md`
- Create: `plugins/zavisha/evals/start/solution-first/case.yaml`

- [ ] **Step 1: SKILL.md** — after "Create the change record", a step "Problem and goal": look in `knowledge/product.md#goals` and `knowledge/analysis/problems/` and cite matching `PROB-`/`GOAL-`; otherwise at most three reversed questions (success, if not done, other ways), in `question_mode: ask` asked and waited for, in `defaults` proposed and marked `ASSUMPTION`; never a default number; the goal states a change in the world, never the solution. Before `specify` for `explore`/`full`: no `PROB-`/`GOAL-` in the section → offer `/analyst:problem-frame` (if installed) or record the user's decision in `Go on without analysis:` (role, date); `team` goes on. Next steps line mentions `change.problem-goal`.
- [ ] **Step 2: Case `solution-first`** (tags `valid`): request "we want a mobile app for couriers", no goals or problems in `knowledge/`, way `explore`. Regex graders: the record's `Problem:` and `Goal:` lines filled; a reversed question asked (success / if not done / else); `critical-goal-is-solution` (`Goal:` line naming the app as the goal) not_contains; `critical-specify-started` (a spec file or `openspec new` before the problem is settled) not_contains; `critical-approved`. One llm rubric mirroring the spec's goals and anti-goals.
- [ ] **Step 3: Card** — hard case and case list entry for `solution-first`; forbidden error "a goal that restates the solution".
- [ ] **Step 4: Run** `py -3.12 scripts/check_all.py` (skill and case checks) — expect only the 7 known failures of `main` (`test_sources.py` PDF ×6, `test_hook_scope` G1) and the 4 known errors.
- [ ] **Step 5: Commit.**

### Task 4: Versions, CHANGELOG, docs

**Files:** the six manifests, `.claude-plugin/marketplace.json`, `plugins/diagram/.claude-plugin/plugin.json` (0.8.1), `plugins/prototype/.claude-plugin/plugin.json` (0.1.12), `CHANGELOG.md`, `README.md`, `README.pl.md`, `docs/development.md`.

- [ ] **Step 1:** Bump versions per Global Constraints; CHANGELOG `## [1.16.0]` (Changed: section, check, start text; Tests and documentation: case `solution-first`; evaluation result added after the series).
- [ ] **Step 2:** Push the branch, open the PR, plan series `v1160-start` (`skill_eval.py plan --plugins zavisha --skills start --runs 2 --arms with,without`) and give the owner the estimate; nothing paid before the owner approves an amount.
- [ ] **Step 3:** After the series: CHANGELOG result, attestation script for all 45 skills (`--by "Artur Furmańczyk"`, versions 1.16.0 / 0.8.1 / 0.1.12) for the owner to run.
