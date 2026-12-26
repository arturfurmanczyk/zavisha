# Estimate modes, run 4 of 5: checks, rounds, cost case and fit

Wave 3, beside `2026-12-25-estimate-modes-5-skills.md`. Starts from the merged runs 2 and 3.

| Criterion | Meaning |
|---|---|
| AC-62 | the check names each row that breaks a scenario rule; a missing row fails and stops approval |
| AC-63 | the size of an item, `fit` and the cost case use the main scenario; the cost case states its modes by name |
| AC-64 | a next round copies the scenarios, and its changes have one row per added, removed or changed scenario |

## Task 1: Checks and approval

```yaml
id: MK1
title: Check the scenarios of an estimate and refuse the approval while a row is missing
level: hard
files: [core/zavisha_core/estimate_checks.py, core/zavisha_core/estimate_approval.py, tests/test_estimate_modes_checks.py]
protected: [tests/test_estimate_checks.py, tests/test_estimate_approval.py, tests/test_estimate_gate.py, tests/test_gate_mutations.py, tests/test_estimate_cli.py, tests/test_estimate_past_basis.py]
check: ["uv run python scripts/sync_core.py", "uv run python -m pytest -q tests/test_estimate_modes_checks.py tests/test_estimate_checks.py tests/test_estimate_approval.py tests/test_estimate_gate.py tests/test_gate_mutations.py tests/test_estimate_cli.py tests/test_estimate_past_basis.py"]
criteria: [AC-62]
```

Given: `estimate_scenarios`: `structure_problems(est, root) -> [(line or None, message)]`,
`missing_rows(est, name) -> [(item, code)]`, `unused_rows(est) -> [Effort]`, `scenarios(est)`, `view(est)`;
`Estimate.scenario_rows`.

- New `_check_scenarios(est, root)` with check id `estimate.scenarios`, listed in `ESTIMATE_CHECKS` after `_check_range`.
  It returns `[]` when the file has no scenario rows and no cost names a scenario. Otherwise one `failed` per structure
  problem (at its line), per missing row of each scenario "scenario '{name}' is incomplete: no row for {code} / {item}",
  and per unused row "{code} / {item}: no scenario uses this row" (at the row); else one passed "every scenario has its
  rows".
- `_check_item_size` sums the rows of `view(est)` only.
- `estimate_approval._estimate_outcomes` also runs `_check_scenarios` for an estimate. `_check_confirmed` stays on all
  rows, so an unconfirmed row of any scenario stops approval.

Tests (`# AC-62`): each failure with its row; a passing file with two scenarios; a file without the section gives the
same results as before; approval refused for a missing row and for a proposed row of the second scenario; item size
counts the main scenario only.

## Task 2: Changes between rounds

```yaml
id: MK2
title: List added, removed and changed scenarios among the changes of a round
level: hard
files: [core/zavisha_core/estimate_changes.py, core/zavisha_core/estimate_cost_case.py, core/zavisha_core/estimate_xlsx.py, tests/test_estimate_modes_changes.py]
protected: [tests/test_estimate_changes.py, tests/test_estimate_rounds.py, tests/test_estimate_cost_case.py, tests/test_estimate_xlsx.py, tests/test_estimate_docx.py]
check: ["uv run python scripts/sync_core.py", "uv run python -m pytest -q tests/test_estimate_modes_changes.py tests/test_estimate_changes.py tests/test_estimate_rounds.py tests/test_estimate_cost_case.py tests/test_estimate_xlsx.py tests/test_estimate_docx.py"]
criteria: [AC-64]
```

Given: `estimate_scenarios`: `SCENARIO_ITEM = "scenario:"`, `MAIN_NAME`, `scenarios(est) -> [Scenario(name, modes)]`,
`view(est, name)`; `compute_changes` already compares the main views for items and costs; `_one_off_hours(view)` gives
the hours of that scenario; term `estimate.scenario`.

`compute_changes`: when the old or the new estimate has scenario rows, add, after the cost rows and before the totals, one
`ChangeRow(change, "scenario:<name>", difference, "h", "", 0)` per scenario that is `added`, `removed` or `changed`
(order of the new file, then removed ones). An estimate without rows counts as one scenario `main` with the modes its rows
use (a base with several modes has none) and all its rows and costs. `difference` is new minus old of
`_one_off_hours(...)["all"]` of the two views (zero range for the missing side). `changed` when the modes differ, or when
a cost that names scenarios (`cost.scenarios` not empty, in either round) is in the view on one side only or differs
(`_cost_fields`). A change of a shared cost alone gives no scenario row. Without scenario rows the result is as today.

Show the item of such a row as "{estimate.scenario word} {name}" in `estimate_cost_case._round_changes` and in
`estimate_xlsx._changes_sheet`. A cause is needed for it like for any change (the check already does this).

The next round (`estimate_rounds.next_round`) already copies the whole body; prove it by a test.

Tests (`# AC-64`): each of added, removed, changed modes, changed own cost, a promoted main scenario (items and row), old
file without the section; `write_changes` with a cause for `scenario:by hand`; `next_round` keeps the scenarios and the
cost column byte for byte.

## Task 3: Cost case, Word names and `fit`

```yaml
id: MK3
title: State the modes of the main scenario in the cost case and use that scenario in fit
level: medium
depends_on: [MK2]
files: [core/zavisha_core/estimate_cost_case.py, core/zavisha_core/estimate_docx.py, core/zavisha_core/work_log_fit.py, tests/test_estimate_modes_case.py]
protected: [tests/test_estimate_cost_case.py, tests/test_estimate_docx.py, tests/test_work_log_fit.py, tests/test_estimate_modes_changes.py]
check: ["uv run python scripts/sync_core.py", "uv run python -m pytest -q tests/test_estimate_modes_case.py tests/test_estimate_cost_case.py tests/test_estimate_docx.py tests/test_work_log_fit.py tests/test_estimate_modes_changes.py"]
criteria: [AC-63]
```

Given: `estimate_scenarios.view(est, name=None)`, `missing_rows(est, name)`, `scenarios(est)`, `MAIN_NAME`;
`estimate_people.display_name(code, root, lang, scenarios=True)`, `code_names(codes, root, lang, scenarios=...)`,
`split_code`; term `estimate.modes`; `hour_totals`, `widest`, `options` already use the main scenario.

- `estimate_cost_case._options`: take `view(est)` for the test whether anything is `later`. When the estimate has
  scenario rows, append after the text of the section a blank line and "{estimate.modes}: {names}." where names are the
  `display_name(..., scenarios=True)` of the `SPEC-` codes of `view(est).effort`, sorted by code, comma-separated. The
  root is `est.path.resolve().parents[3]` when `is_estimate_path(...)`, else None. `_drivers` names in "who" only the
  roles of `view(est).effort`.
- `estimate_docx._amounts`: when the estimate has scenario rows or a code with a mode, the `names` given to the amount
  texts also hold `code_names` of the effort codes (escaped like cost names).
- `work_log_fit.from_estimate`: work on `view(estimate)`. A chosen item that has a pair in `missing_rows(estimate, <main
  name>)` fails: "{item}: a row of the main scenario is missing".

Tests (`# AC-63`): the computed text with and without scenarios (unchanged without), `check_source` passes after
`refresh` and fails after another scenario is made main; `fit` takes the main hours only and fails on a missing row.
