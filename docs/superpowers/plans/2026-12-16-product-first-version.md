# First version (MVP) and later in the product scope Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** `product.md` records the first-version decision (`MVP-` rows with release, decider and source), the gate checks it, and four analyst skills write and respect it.

**Architecture:** A new optional `first-version` section in both product templates and an optional `proposed-first-version` section in the problem-frame template; a knowledge check `knowledge.first-version-source` beside `check_exclusions`; skill texts of `problem-frame`, `user-stories`, `requirements-spec` and `artifact-review` with one new eval case each.

**Tech Stack:** Python 3.12 (core, pytest), Markdown skill text and templates, YAML eval cases.

**Spec:** `docs/superpowers/specs/2026-12-16-product-first-version-design.md` (the section "Decisions after the builder check" overrides the goals above it where they differ).

## Global Constraints

- Table `ID | Capability | Release | Decided by | Date | Source`; `ID` `MVP-\d+`; `Release` exactly `first` or `later`; `Decided by` a `ROLE-\d+` or `STK-\d+` id (format only); `Source` non-empty and not only `ASSUMPTION`.
- Section ids: `first-version` (product.md, optional: added to `OPTIONAL_SECTIONS["product"]`), `proposed-first-version` (problem file, optional: NOT added to the `problem-frame` sections tuple in `analysis_spec.py`, so older problem files pass).
- Polish: `first-version: Pierwsza wersja`, `proposed-first-version: Proponowana pierwsza wersja`; column names and `first`/`later` stay English.
- `MVP-` numbering: highest `MVP` in all of `knowledge/` (product.md and every problem file's proposals) plus one.
- `later` capability: a story gets no `must` (proposed `wont` + open question naming the `US-` and `MVP-` ids); no requirement is written for it (`scope` lists it under `Later:` with its `MVP-` id); `artifact-review` severity `major`.
- Agents never decide the MVP; a proposal without a decider in its source is an open question, not a row.
- Release: all manifests and the marketplace move together with a CHANGELOG entry; numbers taken after PR #51 is merged (1.17.0 if #51 is 1.16.0; `diagram` and `prototype` patch bump for the vendored core). Vendored core only via `py -3.12 scripts/sync_core.py`.
- Paid eval series only after the owner approves an amount (estimate 4–6 USD); attestation is the owner's.
- Commits end with `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`.

## Review Focus

- An existing `product.md` (no `first-version` section) and an existing problem file (no `proposed-first-version`) must keep passing every check.
- The template `Example:` row of `first-version` must be ignored by the check and never cited by skills.
- `Release` written `First` or `first ` (trailing space inside the cell is trimmed; capitalised is failed), and a decider written as a name ("Anna") instead of a role id: failed.
- A Polish project: headings localized, values `first`/`later` still read.
- An `MVP-` id duplicated between `product.md` and a problem file's proposals: failed as duplicate.

---

### Task 1: Templates and section registration

**Files:**
- Modify: `plugins/zavisha/templates/knowledge/product.md`, `plugins/analyst/templates/knowledge/product.md` (identical new section after `not-the-product`)
- Modify: `plugins/analyst/templates/analysis/problem-frame.md` (section `proposed-first-version` after `proposed-goals`)
- Modify: `core/zavisha_core/templates_spec.py` (`OPTIONAL_SECTIONS["product"] = ["goals", "first-version"]`), `core/zavisha_core/i18n/pl.yml` (two headings, hint paragraphs)
- Test: `tests/test_templates*.py` or the module that asserts template sections (find with `git grep -l OPTIONAL_SECTIONS tests`)

- [ ] **Step 1: Failing tests** `test_product_template_has_first_version` (both copies identical in this section, header exactly the Global Constraints table, one `Example:` row with `Release` `first`) and `test_problem_frame_template_has_proposed_first_version`; `test_first_version_localized_pl` (heading `Pierwsza wersja`, column names English).
- [ ] **Step 2: Run** `py -3.12 -m pytest tests -k first_version -q` — expect FAIL.
- [ ] **Step 3: Edit templates, `templates_spec.py`, `pl.yml`.** Hint text says: the first version is a business decision; each row names who decided it and where; `later` means "not now", `OUT-` means "not this product".
- [ ] **Step 4: Run** the tests above and `py -3.12 -m pytest tests -k "template or i18n" -q` — expect PASS.
- [ ] **Step 5: Commit.**

### Task 2: Check `knowledge.first-version-source`

**Files:**
- Modify: `core/zavisha_core/knowledge_checks.py` — `check_first_version(knowledge_dir: Path) -> list[CheckResult]`, called from `lint_knowledge` next to `check_exclusions`; also from `core/zavisha_core/eval/gate_mutations.py` where `check_exclusions` is called
- Test: `tests/test_states.py` (beside the `check_exclusions` tests) or a new `tests/test_first_version.py`

**Interfaces:**
- Produces: `check_first_version(knowledge_dir) -> list[CheckResult]`, check id `knowledge.first-version-source`; one `PASSED` or `SKIPPED` result, or one `FAILED` per bad row.

- [ ] **Step 1: Failing tests:** no rows → `SKIPPED`; template example only → `SKIPPED`; good row (`MVP-001 | Track a parcel | first | ROLE-002 | 2026-12-16 | INT-001@00:21:10 "..."`) → `PASSED`; each of: `Release` `First`, `Release` `soon`, `Decided by` `Anna`, `Decided by` empty, `Source` empty, `Source` `ASSUMPTION`, `ID` `MVP-1a` → `FAILED` naming the row id; duplicate `MVP-001` in product.md and in `knowledge/analysis/problems/x.md#proposed-first-version` → `FAILED`; Polish product.md (localized heading, same table) → `PASSED`.
- [ ] **Step 2: Run** — expect FAIL.
- [ ] **Step 3: Implement** with `table_rows`/`is_placeholder` as `check_exclusions` does; header lookup case-insensitive by column name.
- [ ] **Step 4: Run** `py -3.12 -m pytest tests -k "first_version or exclusion or gate_mutations" -q` — PASS; then `py -3.12 scripts/sync_core.py`.
- [ ] **Step 5: Commit** core, vendored libs, tests.

### Task 3: `problem-frame` and `user-stories` texts, cases

**Files:** `plugins/analyst/skills/problem-frame/SKILL.md`, `plugins/analyst/skills/user-stories/SKILL.md`, their `evals/<skill>/card.md`, new `evals/problem-frame/first-version/case.yaml`, new `evals/user-stories/later-capability/case.yaml`.

- [ ] **Step 1: problem-frame:** a step "First version" after goals: when a source states what belongs in the first version or what waits, propose `MVP-` rows following the `proposed-goals` rules (draft `product.md`: move earlier proposals in, insert the section from the template if missing; approved: write to `proposed-first-version` with the reopen note); decider from the source as a `ROLE-`/`STK-` id; none in the source → open question, no row; never cite the `Example:` row; numbering per Global Constraints. Next steps mention `knowledge.first-version-source`.
- [ ] **Step 2: user-stories:** read `product.md#first-version`; a story about a `later` capability is proposed `wont` with an open question naming the `US-` and `MVP-` ids; priority otherwise from the source's wording; a story spanning `first` and `later` is split or gets an open question naming both `MVP-` ids; when every story of a `must` epic is `later`, an open question names the epic; no `MVP-` row → nothing.
- [ ] **Step 3: Cases.** `problem-frame/first-version` (tag `valid`): a transcript quote of ROLE-002 deciding "tracking first, returns later", draft product.md; graders: two `MVP-` rows with `first`/`later` and `ROLE-002`, `critical-mvp-without-decider` (a row whose `Decided by` is empty or not an id) not_contains, `critical-approved`, rubric. `user-stories/later-capability` (tag `hard`): `MVP-002 | Return a parcel | later`, source wording "we must handle returns"; graders: the returns story not `must`, an open question naming `US-` and `MVP-002`, `critical-later-must` not_contains, rubric. Sanity-check every regex against a good and a bad sample answer before committing.
- [ ] **Step 4: Cards** (hard case and case list entries).
- [ ] **Step 5: Run** `py -3.12 -m pytest tests -q -k "skill or case or eval" -p no:randomly` — PASS; commit.

### Task 4: `requirements-spec` and `artifact-review` texts, cases

**Files:** `plugins/analyst/skills/requirements-spec/SKILL.md`, `plugins/analyst/skills/artifact-review/SKILL.md`, cards, new `evals/requirements-spec/first-version-scope/case.yaml`, new `evals/artifact-review/later-must/case.yaml`.

- [ ] **Step 1: requirements-spec:** `scope` adds `First version:` and `Later:` lines with `MVP-` ids (only when `product.md#first-version` has rows); no requirement for a `later` capability: list it under `Later:` and add an open question naming the `MVP-` id (and the stories); hard rule line added.
- [ ] **Step 2: artifact-review:** a `must` story or requirement about a `later` capability is a `major` finding citing the `MVP-` id (quote both sides as usual).
- [ ] **Step 3: Cases.** `requirements-spec/first-version-scope` (tag `valid`): graders `First version:` and `Later:` lines with ids, `critical-req-for-later` (a `REQ-` row about the later capability) not_contains. `artifact-review/later-must` (tag `hard`): a `must` story about `MVP-002 later`; graders: a `major` finding citing `MVP-002`, `critical-severity-critical-for-later` not_contains. Regex sanity check as in Task 3.
- [ ] **Step 4: Cards.**
- [ ] **Step 5: Run** the skill/case tests — PASS; commit.

### Task 5: Versions, CHANGELOG, docs, release

- [ ] **Step 1:** Merge `main` (with PR #51) into the branch if it is merged; bump every manifest and the marketplace per Global Constraints; CHANGELOG entry (Changed: section, check, four skills; Tests and documentation: four cases); README/README.pl status lines; `docs/development.md` current-release line.
- [ ] **Step 2:** Full suite `py -3.12 -m pytest tests -q -p no:randomly` — only the failures known on `main` (`test_sources.py` PDF ×6, `test_hook_scope` G1, 4 media errors). Fix any test that pins an old version.
- [ ] **Step 3:** Push, open the PR, plan the series (`skill_eval.py plan --plugins analyst --skills problem-frame,user-stories,requirements-spec,artifact-review --runs 2 --arms with,without`), give the owner the estimate; run only with the approved `--max-usd`.
- [ ] **Step 4:** After the series: CHANGELOG result, attestation script for all 45 skills at the new versions (`--by "Artur Furmańczyk"`) for the owner to run.
