# Estimate plugin, run 1 of 5: file format and checks

| Criterion | Meaning |
|---|---|
| AC-1 | the plugin is in the marketplace and gets its shared files |
| AC-2 | an estimate file is read into typed rows; a wrong file gives a clear error |
| AC-3 | new files are created from a translated template and never overwrite |
| AC-4 | ids stay the same across rounds; projects without estimates see no change |
| AC-5 | ranges, reasons, sources, coverage and unconfirmed hours are checked |
| AC-6 | the gate runs these checks |

## Task 1: Plugin skeleton

```yaml
id: F1
title: Add the empty estimate plugin to the marketplace and to the script that copies shared files
level: medium
files: [plugins/estimate/.claude-plugin/plugin.json, .claude-plugin/marketplace.json, scripts/sync_core.py, tests/test_manifests.py, tests/test_sync_core.py]
check: ["uv run python -m pytest -q tests/test_manifests.py", "uv run python -m pytest -q tests/test_sync_core.py --deselect tests/test_sync_core.py::test_repo_is_in_sync"]
criteria: [AC-1]
```

Read `plugins/prototype/.claude-plugin/plugin.json`, `scripts/sync_core.py` and `tests/test_sync_core.py` first.

1. `plugin.json`: name `estimate`, version `0.1.0`, same author and license as `prototype`, description: "Effort estimate,
   internal cost case and rounds after feedback, with Word and Excel files."
2. `marketplace.json`: add the entry last, source `./plugins/estimate`, same description and version. Change no other version.
3. `sync_core.py`, function `_groups`: a branch for `estimate` with three groups, built like those of `architect`, beside the existing group for consequence flags (point 4):
   `sync.estimate.standing-rules` (`references/standing-rules.md`), `sync.estimate.chain` (`scripts/chain.py` and
   `templates/analysis/assumptions.md`), `sync.estimate.knowledge-templates` (`templates/knowledge/index.md` and `domain.md`,
   from a new constant `ESTIMATE_KNOWLEDGE_TEMPLATES`). Do not create the copies yourself.
4. The standing rules tell every skill to record facts with `flags.py`, so add `estimate` to the tuple `("analyst", "architect")` that makes the group `sync.<plugin>.flags`. Change nothing else in that group.
5. `test_manifests.py`: rename the test to `test_marketplace_lists_eight_plugins` and add `estimate`.
6. `test_sync_core.py`: a test like `test_flag_files_vendoring` that proves the four groups copy their files
   and that a changed copy makes exactly its own group fail. Build the source files in the temporary repo.

## Task 2: Read an estimate file

```yaml
id: F2
title: Read an estimate file into typed rows and numbers
level: hard
files: [core/zavisha_core/estimate_spec.py, tests/test_estimate_spec.py]
check: ["uv run python -m pytest -q tests/test_estimate_spec.py"]
criteria: [AC-2]
```

Read `core/zavisha_core/analysis_spec.py` (class `ArtifactType`), `core/zavisha_core/artifact.py` and `core/zavisha_core/knowledge_checks.py` first.

Constants:

- `ESTIMATE_ARTIFACTS: dict[str, ArtifactType]` with two types, both layer `product`, `id_prefix` None:
  `estimate`, path `estimates/{slug}/estimate-r{round}.md`, sections `context, work-items, effort, other-costs, coverage,
  not-estimated, totals, open-questions`; and `cost-case`, path `estimates/{slug}/cost-case-r{round}.md`, sections
  `decision, problem, cost-options, included, range-drivers, assumptions-risks, open-questions`.
- `ROUND_SECTIONS = {"estimate": ("feedback", "changes"), "cost-case": ("round-changes",)}`: required only from round 2.
- `KINDS = ("build", "integration", "data-migration", "testing", "security", "deployment", "training", "business-time", "management", "maintenance")`,
  `RELEASES = ("first", "later")`, `COST_KINDS = ("one-off", "yearly")`, `OUTCOMES = ("accepted", "rejected", "open")`,
  `WHOLE_SCOPE = "scope"`, `WHOLE_SCOPE_KINDS` = every kind except `build`, `integration`, `data-migration`.
- `CONTEXT_FIELDS = ("Estimated", "Round", "Currency", "Amounts", "Running years", "Hours per day", "Way of working", "Rate set")`.

Numbers:

- `parse_number(text) -> Decimal`: digits with `.` or `,` as the decimal mark; spaces and no-break spaces between digits are
  thousands separators. Anything else, also a sign, `nan`, `1e3`, an empty text or two decimal marks: `ValueError`. A leading
  `-` is accepted and gives a negative number, so that a check can name it.
- `format_number(value) -> str`: no exponent, no trailing zeros, `.` as the decimal mark (`Decimal("16.50")` gives `16.5`, `Decimal("1E+2")` gives `100`).
- `@dataclass(frozen=True) class Range` with `low, likely, high`, property `ordered` (`0 <= low <= likely <= high`), method `text()`
  giving `low / likely / high`, and `+`. `parse_range(text) -> Range`: exactly three numbers split by `/`, else `ValueError`.

Frozen dataclasses, every one with `line: int`; cells are kept as text exactly as written:

- `WorkItem(id, name, kind, release, covers: tuple[str, ...], source, line)`; table `ID | Work item | Kind | Release | Covers | Source`; `covers` is split at commas.
- `Effort(role, item, proposed, reason, confirmed, status, by, line)`; table `Role | Work item | Proposed | Reason | Confirmed | Status | Confirmed by`.
  Method `hours() -> Range | None`: `confirmed` when the status is `confirmed`, else `proposed`; None when that cell is not a range.
- `Cost(id, name, kind, release, low, likely, high, source, line)`; table `ID | Cost | Kind | Release | Low | Likely | High | Source`.
  Method `amount() -> Range | None`: None when any of the three is not a number.
- `Coverage(kind, items: tuple[str, ...], reason, line)`; table `Kind | Items | Reason`; `items` is empty when the cell is `none`.
- `NotEstimated(requirement, reason, line)`; table `Requirement | Reason`.
- `Feedback(id, text, role, outcome, reason, line)`; table `ID | Feedback | Role | Outcome | Reason`.
- `ChangeRow(change, item, difference, unit, cause, line)`; table `Change | Item | Difference | Unit | Cause`.
- `TotalsRow(scope, hours, low, likely, high, line)`; table `Scope | Hours | Low | Likely | High`.

`class Estimate`: `path, art (Artifact), context: dict[str, str]` (table `Field | Value`, keys as in `CONTEXT_FIELDS`), and the
lists `items, effort, costs, coverage, not_estimated, feedback, changes, totals`. Properties: `round -> int` from the file name,
`running_years -> int` (3 when the field is missing or not a whole number above 0), `currency`, `rate_set` (empty text when missing).

`load_estimate(path) -> Estimate | CheckResult`: a file that does not parse gives the parse error; a file whose `artifact` is not
`estimate` gives an `estimate.type` error. A table that lacks a column gives an `estimate.format` error naming the section and
the column. It never raises for bad content.

Rounds, from file names only: `round_of(path) -> int | None` (`estimate-r2.md` gives 2, also for `cost-case-r2.md`; `r0`, `r02`
and other names give None); `is_estimate_path(path) -> bool` (inside a folder `estimates/<slug>/` directly under `knowledge/`);
`round_files(folder) -> dict[int, Path]` for estimate files; `newest_round(folder) -> int` (0 when there is none), comparing
numbers, so r10 is newer than r9.

## Task 3: Templates and creating a file

```yaml
id: F3
title: Add both templates with Polish texts and create new files from them
level: hard
depends_on: [F2]
files: [plugins/estimate/templates/estimate/estimate.md, plugins/estimate/templates/estimate/cost-case.md, core/zavisha_core/estimate_new.py, core/zavisha_core/i18n/pl.yml, scripts/check_all.py, tests/test_i18n.py, tests/test_estimate_new.py]
check: ["uv run python -m pytest -q tests/test_estimate_new.py tests/test_i18n.py tests/test_i18n_paragraphs.py"]
criteria: [AC-3]
```

Read `core/zavisha_core/estimate_spec.py`, `core/zavisha_core/analysis_spec.py` (`create_artifact`, `_add_to_index`, `_set_meta`), `core/zavisha_core/i18n.py`
(`lint_i18n`), `plugins/analyst/templates/analysis/requirements-spec.md` and the whole of `core/zavisha_core/i18n/pl.yml` first.

Templates: frontmatter as in `requirements-spec.md`, with `artifact: estimate` or `artifact: cost-case`; the cost case also has
`estimate: ""` and `estimate_digest: ""`. One `<!-- section: id -->` marker and one `## ` heading per section, in the order of
`ESTIMATE_ARTIFACTS`; the round sections stand before `open-questions`. Tables have exactly the columns of `estimate_spec`, with
one placeholder row of `<...>` cells and ids such as `WI-NNN`. The estimate's `context` table holds one row per `CONTEXT_FIELDS`
with the defaults `net`, `3`, `8`; its `coverage` table one row per kind with `none` and an empty reason; its `totals` table is empty. Each
section has one sentence saying what belongs there. No em dashes.

A section id that already exists in `pl.yml` must have the same English heading as in the templates where it is used now
(`context`: "Context", `open-questions`: "Open questions", `coverage`: "Coverage", `decision`: "Decision"), and its
Polish text stays as it is. Add the missing sections, both titles ("Effort estimate" = "Oszacowanie
pracochłonności", "Cost case" = "Uzasadnienie kosztów") and every hint paragraph to `pl.yml`, in good Polish. Add
`REPO / "plugins" / "estimate" / "templates" / "estimate"` to `I18N_TEMPLATE_DIRS` in `check_all.py` and to
the same list in `tests/test_i18n.py`; change nothing else in that test file.

`estimate_new.py`:

- `create_estimate(root, slug, templates_dir, now, *, estimated, currency, amounts="net", running_years=3, hours_per_day=8, way_of_working="", knowledge_templates=None) -> tuple[Path, list[CheckResult]]`
  writes round 1 with the context filled in. It refuses (`estimate.create`, failed, nothing written) when any round of this slug
  exists, when the slug is empty after `slugify`, or when `currency` is not three capital letters. It leaves out the sections
  of `ROUND_SECTIONS`.
- `create_cost_case(root, slug, round_number, templates_dir, now, knowledge_templates=None)`: refuses when the estimate of that
  round does not exist or the cost case already does. It keeps `round-changes` only from round 2 and sets `estimate` to the estimate's file name.
- Both localise the template with `localize_template` and `project_language`, create a missing `knowledge/index.md`, and list the file in it.
  A cell value given by the user has `|` escaped and line breaks replaced by a space.

Tests: English and Polish projects, every refusal leaves the folder as it was, and `lint_i18n(check_all.I18N_TEMPLATE_DIRS, DEFAULT_I18N_DIR)` has no failure
(load `scripts/check_all.py` the way `tests/test_check_all.py` does).

## Task 4: Ids in estimates

```yaml
id: F4
title: Let ids repeat across the rounds of one estimate and leave other projects untouched
level: hard
depends_on: [F2]
files: [core/zavisha_core/knowledge_checks.py, tests/test_estimate_ids.py]
protected: [tests/test_knowledge_checks.py]
check: ["uv run python -m pytest -q tests/test_estimate_ids.py tests/test_knowledge_checks.py tests/test_gaps_collect.py"]
criteria: [AC-4]
```

Read `core/zavisha_core/knowledge_checks.py` in full and `core/zavisha_core/estimate_spec.py` first. `estimate_spec` imports `knowledge_checks`, so import it here only inside functions.

1. Add `WI`, `COST`, `FB` to `ID_PREFIXES`; keep every prefix that is there, `FLAG` and `FEA` too.
2. In a file for which `is_estimate_path` is true, only the first column of `work-items`, `other-costs`, `feedback` and `open-questions`
   defines ids. In every other table the first column is a reference (`effort` starts with a `ROLE-`, `not-estimated` with a `REQ-`).
   Do this beside `REFERENCE_TABLES`, whose entries stay as they are.
3. `check_unique_ids`: an id with the prefix `WI`, `COST`, `FB` or `Q` whose definitions all lie in one `estimates/<slug>/` folder is a
   duplicate only when it is defined twice inside one file, as `GAP-` and `FEA-` ids are; the branch for those two keeps its behaviour. The same id in two different slugs, or a `Q-`
   also defined outside the folder, stays a duplicate.
4. `check_dead_refs`: an estimate or cost case that is not of the newest round of its folder (`newest_round`) gives no dead reference.
5. A reference with the prefix `WI`, `COST` or `FB` counts only inside `knowledge/estimates/`. Elsewhere such text is often a
   ticket number of another system and must be ignored, so an old project with `WI-12` in its prose gets no new result.
6. `next_id` in `analysis_spec.py` must keep working for the new prefixes without a change there; prove it with a test.

## Task 5: Checks of an estimate

```yaml
id: F5
title: Check ranges, reasons, sources, coverage, item size and unconfirmed hours
level: hard
depends_on: [F2, F4]
files: [core/zavisha_core/estimate_checks.py, tests/test_estimate_checks.py]
check: ["uv run python -m pytest -q tests/test_estimate_checks.py"]
criteria: [AC-5]
```

Read `core/zavisha_core/estimate_spec.py`, `core/zavisha_core/knowledge_checks.py` and `core/zavisha_core/analysis_checks.py` (`_requirements`, `check_inputs`) first.

`check_estimate_artifact(art, root, lang) -> list[CheckResult]`: for `artifact: estimate`, `required_sections` (with `ROUND_SECTIONS` from round 2),
`check_inputs`, then the checks below; for `cost-case` only the sections and inputs for now; for other types an empty list.
Keep the checks in a tuple of functions `(Estimate, Path) -> list[CheckResult]`, so that later tasks add to it.

- `estimate.range`: `Proposed` and a non-empty `Confirmed` are ranges with `ordered` true; a cost has three numbers in that order, or `no data` in all three
  together with a `Q-` id that is defined in the knowledge base. An empty cell, a negative number or `no data` for hours fails.
  Kind, release, cost kind and outcome come from their fixed lists. Each pair of role and work item appears once. Every effort row names an existing item, every item
  has at least one effort row, and `Role` is a `ROLE-` or `STK-` id.
- `estimate.reason`: every effort row has a reason of at least three words.
- `estimate.source`: every item and every cost has a source. Do not call `reference_rows` here: the page of a vendor is a fair source of a price.
- `estimate.confirmed`: a row with status `proposed` gives `unverified`, naming role and item. Status `confirmed` without a confirmed range, or with a
  `Confirmed by` that is not exactly one `ROLE-` or `STK-` id, fails; so does any other status. When all rows are confirmed the `passed` message is
  `N ranges confirmed: A as proposed, B corrected; by ROLE-002 (N1), ROLE-005 (N2)`, because the person who approves reads it.
- `estimate.coverage`, only for the newest round, otherwise `skipped`: every `REQ-` and `NFR-` row of `knowledge/analysis/requirements.md`
  (priority `wont` left out) and every real `MVP-` row with release `later` of `knowledge/product.md#first-version` is covered by an item or listed in
  `not-estimated` with a reason, and not both. `Covers` holds such ids or `scope`; `scope` is allowed only for `WHOLE_SCOPE_KINDS`; an item that covers a `later`
  capability has release `later`. The `coverage` table has each kind exactly once; its items are exactly the items of that kind, or `none` with a reason.
  A missing requirements file fails with a message that names `/analyst:requirements-spec`.
- `estimate.item-size`: an item whose likely hours over all roles are above 80 gives `unverified` with "consider splitting"; exactly 80 passes.

Two or more broken rows give two or more results. Test each rule with one good and at least one bad file. A test looks only at results
with the check id it is about, never at the whole list, because later tasks add checks and must not break it.

## Task 6: Connect the gate

```yaml
id: F6
title: Run the estimate checks in the gate and treat a large item as advice
level: medium
depends_on: [F5]
files: [core/zavisha_core/gates.py, core/zavisha_core/approval.py, tests/test_estimate_gate.py]
protected: [tests/test_approval.py, tests/test_gate_mutations.py]
check: ["uv run python -m pytest -q tests/test_estimate_gate.py tests/test_approval.py tests/test_gate_mutations.py"]
criteria: [AC-6]
```

1. `gates.py`, function `_analysis_checks`: when `art.meta.get("artifact")` is a key of `ESTIMATE_ARTIFACTS`, return `check_estimate_artifact(art, root, lang)`. Import both inside
   the function, like the ones already there.
2. `approval.py`: append `"estimate.item-size"` to `ADVISORY_B1_IDS` and keep every id that is there, the four `flags.` ids too; extend the comment above it by "`estimate.item-size` only suggests a split". Change nothing else.
3. Tests, with a small project in `tmp_path` (see `tests/fakes/project.py` and how `tests/test_gates.py` builds one): `run_b1` on an estimate returns `estimate.*` results; on a project without estimates none;
   with a gate report written by hand (rows as `write_gate_report` stores them) an `unverified` `estimate.item-size` does not make `_gate_state` say `no-verdict`, and an `unverified` `estimate.confirmed` does.
   Never assert the whole list of results: later tasks add checks.
