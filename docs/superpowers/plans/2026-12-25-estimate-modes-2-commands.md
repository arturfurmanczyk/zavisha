# Estimate modes, run 2 of 5: commands for scenarios

Wave 2, beside `2026-12-25-estimate-modes-3-excel.md`. Starts from the merged run 1.

| Criterion | Meaning |
|---|---|
| AC-60 | commands add, change, remove and promote scenarios and name the scenarios of a cost; all or nothing; a frozen round is refused; confirmed rows go only with an explicit option |
| AC-61 | hours are not moved between two modes of one specialisation |

## Task 1: Change scenarios

```yaml
id: MC1
title: Add, change, remove and promote scenarios and name the scenarios of a cost, all or nothing
level: hard
files: [core/zavisha_core/estimate_scenario_edit.py, tests/test_estimate_scenario_edit.py]
protected: [tests/test_estimate_effort_edit.py, tests/test_estimate_totals.py]
check: ["uv run python scripts/sync_core.py", "uv run python -m pytest -q tests/test_estimate_scenario_edit.py tests/test_estimate_scenarios.py tests/test_estimate_effort_edit.py tests/test_estimate_totals.py"]
criteria: [AC-60]
```

Read `estimate_scenarios.py`, `estimate_effort_edit.py` (the same rules: frozen refused, all or nothing, totals
rewritten; keeping line endings), `estimate_tables.py` (`replace_rows`, `write_text`), `estimate_calc.write_totals` and
`estimate_spec.py` first.

Given: `estimate_scenarios`: `MAIN_NAME`, `MAX_SCENARIOS`, `CELL_OF_MODE`, `MODE_OF_CELL`, `valid_name`,
`scenarios(est)`, `view`, `missing_rows(est, name=None) -> [(item, code)]`, `unused_rows(est)`; `Estimate.scenario_rows`
(`ScenarioRow(scenario, specialisation, mode, line)`, mode is the cell word); `Cost.scenarios`;
`estimate_people.split_code`, `is_known(code, root)`. Section in the file, written after the context:

```
<!-- section: scenarios -->
## Scenarios

| Scenario | Specialisation | Mode |
|----------|----------------|------|
| main | SPEC-developer | native |
```

The first scenario in the table is the main one. Only this module writes the table and the cost column.

```python
def set_scenario(path, name: str, modes: dict[str, str], *, preview=False, remove_confirmed=False) -> list[CheckResult]
def remove_scenario(path, name: str, *, preview=False, remove_confirmed=False) -> list[CheckResult]
def promote_scenario(path, name: str) -> list[CheckResult]
def set_cost_scenarios(path, cost: str, names: list[str]) -> list[CheckResult]   # [] = all scenarios
```

Check id `estimate.scenario`. All functions: the file must be in `knowledge/estimates/<slug>/` and not frozen
(`is_frozen`: "the estimate is approved or sent and is not changed"). Any problem writes nothing.

`set_scenario`: `modes` is base code -> `"without-ai" | "ai" | "native"`.

- Refusals: "a scenario name has 1 to 30 characters without '|' and ','"; "'{code}' is not a SPEC- code of this project
  without an ending"; "the mode of {code} must be one of without-ai | ai | native"; "at most 3 scenarios" (a new one
  would be the fourth). Names are compared without case when looking for an existing one; the written name is kept.
- Existing scenario: its modes, updated by `modes`. New scenario: the main one's modes, updated by `modes`; appended last.
- File without the section: the first scenario is made from the rows: each base of the `SPEC-` rows takes the one mode
  its rows use; a base whose rows use several modes needs that mode in `modes` when `name` is `main`, else refuse
  "{base} has rows in more than one mode; make the scenario 'main' first and name its mode". When `name` is `main`,
  `modes` override; for another name, `main` is made from the rows and then `name` is added.
- Rows that **become** unused (used by some scenario before, in a file without the section: every row; used by none
  after) are removed from the effort table. Rows already unused before stay.
- A row is never removed when its (work item, base specialisation) would be left without any row: refuse
  "{item}: {base} would have no row; first propose it with `effort set` as {code}" (`code` with the new mode).
- Removing a row with status `confirmed` needs `remove_confirmed`, else refuse "confirmed rows would be removed: {code}
  / {item}, ...; ask the user and add --remove-confirmed".
- Success message: "scenario '{name}' is added" or "... is changed", then, when not empty,
  "; removed rows: {code} / {item}, ..." and "; missing rows: {code} / {item}, ..." (`missing_rows` of the new state).
- `preview=True` writes nothing and never refuses for confirmed rows or a row left out: one passed result "nothing is
  written; would remove: {rows or none} (confirmed: {rows or none}); would be missing: {rows or none}", where the missing
  rows are computed on all effort rows **before** any removal plus, for the pairs that the removal would leave without a
  row, their new code.

`remove_scenario`: "the estimate has no scenarios; add one with `scenario set`"; "there is no scenario '{name}'"; the
first one: "the main scenario cannot be removed; make another one the main one first". Its rows that become unused and the
rules for confirmed and last rows are as above. Its name leaves every `Scenarios` cell; a cost that named only it is
deleted (it never becomes a cost of all scenarios). Message "scenario '{name}' is removed", then "; removed rows: ..."
and "; removed costs: COST-001, ...". `preview` also lists "would remove costs".

`promote_scenario`: move its rows to the top of the table; message "scenario '{name}' is now the main one".

`set_cost_scenarios`: needs the section; "there is no cost {cost}"; every name must be a scenario. Names that cover all
scenarios are written as an empty cell. When the table has no `Scenarios` column, add it: header `Scenarios |`, separator
`----|`, an empty cell in every body row (template rows too); nothing else changes. Message "{cost} belongs to all
scenarios" or "{cost} belongs to: a, b".

Every write: change the lines, then `write_totals`; when it does not pass, put the old bytes back and return its failures.
A new section is inserted before the section marker that follows `context`. Line endings are kept; bytes outside the
touched tables are unchanged.

Tests (`# AC-60`): first creation from rows; add a second and third, a fourth refused; change a mode with the new row
already proposed (old proposed row removed; old confirmed one only with the option); refused when a pair would lose its
last row, and preview names it; shared rows stay; adding needs no confirmation of rows in old modes; remove with its
rows and its own cost; promote and the totals follow; cost column added and filled; approved and sent files refused; a
refusal and a failing totals table leave the bytes unchanged; CRLF file stays CRLF.

## Task 2: Commands and the refusal of `effort replace`

```yaml
id: MC2
title: Offer the scenario commands, refuse moving hours between modes and accept a cause for a scenario
level: medium
depends_on: [MC1]
files: [plugins/estimate/scripts/estimate.py, core/zavisha_core/estimate_effort_edit.py, tests/test_estimate_scenario_cli.py]
protected: [tests/test_estimate_cli.py, tests/test_estimate_past_cli.py, tests/test_estimate_effort_edit.py, tests/test_estimate_skill_text.py]
check: ["uv run python scripts/sync_core.py", "uv run python -m pytest -q tests/test_estimate_scenario_cli.py tests/test_estimate_cli.py tests/test_estimate_past_cli.py tests/test_estimate_effort_edit.py tests/test_estimate_mode_rates.py tests/test_estimate_skill_text.py"]
criteria: [AC-60, AC-61]
```

Given, in `estimate_scenario_edit` (results with id `estimate.scenario`):
`set_scenario(path, name, modes, *, preview, remove_confirmed)`, `remove_scenario(path, name, *, preview,
remove_confirmed)`, `promote_scenario(path, name)`, `set_cost_scenarios(path, cost, names)` (`[]` = all);
`estimate_scenarios.scenarios(est)`, `missing_rows(est, name)`, `unused_rows(est)`, `CELL_OF_MODE`;
`estimate_people.split_code`.

`estimate.py`, new group `scenario` (each takes `--slug` and `--root`, works on the newest round like `effort`):

- `scenario list`: without scenarios one passed `estimate.scenario` "no scenarios"; else one line per scenario
  "{name}{' (main)' for the first}: SPEC-a without-ai, SPEC-b native; missing rows: {code} / {item}, ... or none", and,
  when any, a last line "rows no scenario uses: ...".
- `scenario set --name N [--mode SPEC-code=mode ...] [--preview] [--remove-confirmed]`; `--mode` has `nargs="+"`,
  `action="extend"`, default `[]`. An entry without `=` or a repeated code: `_Problem` "--mode: entry {position} must be
  SPEC-code=mode" (never repeat the entry).
- `scenario remove --name N [--preview] [--remove-confirmed]`; `scenario main --name N`.
- `scenario cost --cost COST-001 --names a,b` (or `--names all`); `--cost` uses `_matching(re.compile(r"COST-[0-9]+"))`;
  names are split at commas and stripped.

Update the list of commands in the module docstring.

`_CHANGED_RE` of `changes --cause` also accepts `scenario:<name>`: `(?:WI|COST)-[0-9]+|scenario:[^=|]{1,30}`.

`estimate_effort_edit.replace_role`: when `source` and `target` differ and are two modes of one specialisation (same base
from `split_code`, base starting `SPEC-`), return one failed `estimate.effort` result: "hours are not moved between modes
of one specialisation; propose new rows with `effort set` and change the scenario with `scenario set`". Nothing written.

Tests through the command line (copy script and core into `tmp_path` as `Project` in `tests/test_estimate_cli.py`),
`# AC-60`: each command once, `--preview`, a wrong `--mode` does not echo its value, exit codes; `# AC-61`: the refusal
with `+ai`/`+native` and base/`+ai`, while `SPEC-developer+ai` to `SPEC-architect+ai` still works.
