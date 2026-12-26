# Estimate modes, run 1 of 5: codes with a mode, scenarios, rates

Wave 1, alone. Every later run starts from this one.

| Criterion | Meaning |
|---|---|
| AC-56 | a code with `+ai` or `+native` is accepted on an hour row and as a rate key, refused where a person is named; names carry the mode; `SPEC-developer-ai` is gone |
| AC-57 | scenarios are read from the file; `view` gives one scenario; a file without them gives the same numbers as before; missing and unused rows are found |
| AC-58 | one rate per specialisation is enough; an own rate replaces it; a set already used refuses an own rate that would change sent amounts |
| AC-59 | rates and amounts of every mode and scenario are found by the search for leaks |

## Task 1: Codes with a mode

```yaml
id: MF1
title: Accept specialisation codes with a mode on hour rows and rate keys, and keep them out of places that name a person
level: medium
files: [core/zavisha_core/estimate_people.py, core/zavisha_core/estimate_checks.py, core/zavisha_core/estimate_confirm.py, core/zavisha_core/estimate_effort_edit.py, core/zavisha_core/estimate_rates.py, plugins/estimate/scripts/estimate.py, tests/test_estimate_modes_codes.py, tests/test_estimate_people.py, tests/test_estimate_rate_codes.py, tests/test_estimate_past_xlsx.py, tests/test_estimate_effort_edit.py]
protected: [tests/test_estimate_confirm.py, tests/test_estimate_checks.py, tests/test_estimate_rates.py, tests/test_estimate_cli.py, tests/test_estimate_past_cli.py, tests/test_work_log_entries.py, tests/test_work_log_file.py]
check: ["uv run python scripts/sync_core.py", "uv run python -m pytest -q tests/test_estimate_modes_codes.py tests/test_estimate_people.py tests/test_estimate_rate_codes.py tests/test_estimate_past_xlsx.py tests/test_estimate_effort_edit.py tests/test_estimate_confirm.py tests/test_estimate_checks.py tests/test_estimate_rates.py tests/test_estimate_cli.py tests/test_estimate_past_cli.py tests/test_work_log_entries.py tests/test_work_log_file.py"]
criteria: [AC-56]
```

Read `estimate_people.py` and the listed files first.

In `estimate_people.py`:

- Remove the catalog entry `SPEC-developer-ai`.
- Keep `SPEC_ID`, `PERSON_ID`, `PERSON_ID_RE`, `is_known` unchanged: they are the check for a **person** (no ending).
- Add, for an **hour row or a rate key**:
  `HOUR_ID = rf"(?:(?:ROLE|STK)-[0-9]+|{SPEC_ID}(?:\+(?:ai|native))?)"`, `HOUR_ID_RE = re.compile(HOUR_ID)` (fullmatch).
- `split_code(code: str) -> tuple[str, str]`: `("SPEC-developer", "native")` for `SPEC-developer+native`; `(code, "")`
  for anything else, also `ROLE-001+ai` and `SPEC-x+other`.
- `with_mode(base: str, mode: str) -> str`: `base + "+" + mode`, or `base` when `mode` is `""`.
- `is_hour_code(ident, root) -> bool`: a string that fullmatches `HOUR_ID_RE` and `is_known(split_code(ident)[0], root)`.
- `MODE_NAMES = {"en": {"": "without AI", "ai": "with AI's help", "native": "AI-Native"}, "pl": {"": "bez AI",
  "ai": "z pomocą AI", "native": "AI-Native"}}`; `mode_name(mode, lang) -> str` (English for any language but `pl`).
- `display_name(ident, root, lang, *, scenarios: bool = False) -> str`: with `base, mode = split_code(ident)`; when
  `base` is not a key of `specialisations(root, lang)` return `ident`; with a mode `"{name} ({mode_name})"`; without a
  mode `"{name} (without AI)"` (in the language) when `scenarios`, else the name alone, as today.
- `code_names(codes, root, lang, *, scenarios: bool = False) -> dict[str, str]`: code -> `display_name` for every code
  whose base is a known specialisation; other codes are left out.

Use `is_hour_code` instead of `is_known` in: `estimate_checks._check_range` (the `Role` of an effort row only);
`estimate_confirm.confirm` for the role of each row (the check of `by` stays; `PERSON_ID_RE`/`is_known` for `by`);
`estimate_effort_edit._open` (all roles); `estimate_rates._rate_set` and `set_rates` (rate keys). Do **not** change
`_check_confirmed`, `estimate_rounds.add_feedback` or any `work_log_*` module.

In `plugins/estimate/scripts/estimate.py` import `HOUR_ID_RE` and use it for the role in `--rows` (`_confirm`), for the
filter in `_rates_status`, and for `effort set --role`, `effort replace --from/--to`, `effort remove --role`.
`confirm --by` keeps `PERSON_ID_RE`. No message changes.

Existing tests:

- `test_estimate_people.py`: drop `SPEC-developer-ai` from `CODES` and both name lists (`test_pattern_accepts` may keep
  it: it is still a well-formed code).
- `test_estimate_rate_codes.py`, only the load test near line 108: `SPEC-developer+ai` instead of `SPEC-developer-ai`
  (the text tests of the leak search further down stay).
- `test_estimate_past_xlsx.py`: `AI = "SPEC-devops"` (sorts at the same place), the expected name
  `"developer with Claude Code"` becomes `"administrator / DevOps"` (both places), and the formula string
  `"SPEC-developer-ai"` becomes `"SPEC-devops"`.
- `test_estimate_effort_edit.py`: every `SPEC-developer-ai` becomes `SPEC-devops`.

New `tests/test_estimate_modes_codes.py` (`# AC-56` above each test): `split_code`, `with_mode`, `is_hour_code` (also an
own specialisation from `.zavisha/config.yml`, `SPEC-developer+x`, `ROLE-001+ai`); display names in `en` and `pl` with
and without `scenarios`; `add_specialisation(root, "SPEC-a+ai", "a")` fails; `set_hours` and `confirm` accept a row of
`SPEC-developer+native`; `confirm(..., by="SPEC-developer+ai")`, `add_feedback(..., role="SPEC-developer+ai", ...)` and a
`Confirmed by` with an ending in `_check_confirmed` are refused; a rate key with an ending loads and is set; the command
line `work_log.py new --owner SPEC-developer+ai` fails (build the project as `tests/test_work_log_file.py` does, or call
`work_log_edit` as that test does).

## Task 2: Scenarios and the view of one of them

```yaml
id: MF2
title: Read scenarios from an estimate and give the rows and costs of one of them to every total
level: hard
depends_on: [MF1]
files: [core/zavisha_core/estimate_spec.py, core/zavisha_core/estimate_scenarios.py, core/zavisha_core/estimate_calc.py, core/zavisha_core/estimate_money.py, core/zavisha_core/estimate_changes.py, tests/test_estimate_scenarios.py]
protected: [tests/test_estimate_spec.py, tests/test_estimate_money.py, tests/test_estimate_totals.py, tests/test_estimate_changes.py, tests/test_estimate_cost_case.py, tests/test_estimate_xlsx.py, tests/test_estimate_docx.py, tests/test_estimate_past_xlsx.py]
check: ["uv run python scripts/sync_core.py", "uv run python -m pytest -q tests/test_estimate_scenarios.py tests/test_estimate_spec.py tests/test_estimate_money.py tests/test_estimate_totals.py tests/test_estimate_changes.py tests/test_estimate_cost_case.py tests/test_estimate_xlsx.py tests/test_estimate_docx.py tests/test_estimate_past_xlsx.py"]
criteria: [AC-57]
```

`estimate_people` has `split_code(code) -> (base, mode)` (`mode` is `""`, `"ai"` or `"native"`), `with_mode(base, mode)`,
`is_known(code, root)` (a code without an ending). A file may now hold, after the context:

```
<!-- section: scenarios -->
## Scenarios

| Scenario | Specialisation | Mode |
|----------|----------------|------|
| main | SPEC-developer | native |
| main | SPEC-analyst | without-ai |
| by hand | SPEC-developer | without-ai |
```

and `other-costs` may hold one more column `Scenarios` (names separated by commas; empty = all scenarios). The template is
**not** changed.

`estimate_spec.py`:

- `@dataclass(frozen=True) class ScenarioRow: scenario: str; specialisation: str; mode: str; line: int`, cells stripped of
  markup with `_bare`, `mode` also lower-cased.
- `Cost` gets `scenarios: tuple[str, ...] = ()` after `line`; `Estimate` gets
  `scenario_rows: list[ScenarioRow] = field(default_factory=list)` after `totals`. Existing constructors keep working.
- `load_estimate` reads the section `scenarios` with `_records` (columns `Scenario`, `Specialisation`, `Mode`; a missing
  section gives `[]`, a table without a column gives the usual `estimate.format` error). The `Scenarios` column of
  `other-costs` is optional: find it in the header of the rows of `table_rows(path, "other-costs")` (header compared bare
  and lower-case) and split the cell at commas (`_split_list`); absent or empty gives `()`.

New `estimate_scenarios.py` (imports only `estimate_spec`, `estimate_people`):

```python
MAIN_NAME = "main"
MAX_SCENARIOS = 3
SCENARIO_ITEM = "scenario:"           # prefix of the `Item` of a row of the changes table
MODE_OF_CELL = {"without-ai": "", "ai": "ai", "native": "native"}
CELL_OF_MODE = {"": "without-ai", "ai": "ai", "native": "native"}
_NAME_RE = re.compile(r"[^|,\x00-\x1f]{1,30}")

@dataclass(frozen=True)
class Scenario:
    name: str
    modes: dict[str, str]             # base specialisation code -> "" | "ai" | "native"

def valid_name(name: str) -> bool                      # fullmatch of _NAME_RE and name == name.strip()
def scenarios(est) -> list[Scenario]                   # order of first appearance; [] without the section.
                                                       # A row with an unknown mode gives no mode; of two rows of one
                                                       # specialisation the first counts.
def view(est, name: str | None = None) -> Estimate
def missing_rows(est, name: str | None = None) -> list[tuple[str, str]]   # (item id, code)
def unused_rows(est) -> list[Effort]
def structure_problems(est, root) -> list[tuple[int | None, str]]         # (line or None, message)
```

- `view`: without scenario rows return `est` itself (`name` may then be only `None` or `"main"`, else
  `ValueError(f"there is no scenario '{name}'")`). Otherwise the named scenario, or the first one; an unknown name raises
  the same error. Return `dataclasses.replace(est, effort=..., costs=..., scenario_rows=...)` where effort keeps every
  row whose code does not start with `SPEC-` (`ROLE-`, `STK-`) and every `SPEC-` row with
  `scenario.modes.get(base) == mode`; costs keeps those with no `scenarios` or with the name among them; `scenario_rows`
  keeps only the rows of this scenario. So `view(view(est, "by hand"))` is still `by hand`.
- `missing_rows`: the pairs (work item, base) are those of all `SPEC-` effort rows. For each scenario (or the named one)
  and each pair whose base has a mode there, `(item, with_mode(base, mode))` is missing when no effort row has exactly
  that code and item. No repeats, sorted. `[]` without the section.
- `unused_rows`: `SPEC-` rows that are in no scenario's view; `[]` without the section.
- `structure_problems`, messages exactly, `{s}` the scenario name:
  `"'{s}': a scenario name has 1 to 30 characters without '|' and ','"`;
  `"{s} / {spec}: Specialisation must be a known SPEC- code without an ending"`;
  `"{s} / {spec}: Mode must be one of without-ai | ai | native"`; `"{s} / {spec}: listed more than once"`;
  `"at most 3 scenarios, this file has {n}"`;
  `"scenario '{s}': {base} has no mode"` (for every base of the `SPEC-` rows and every scenario; line of the first row of
  that scenario); `"{cost id}: unknown scenario '{name}'"` (line of the cost; also when there is no section and a cost
  names one). `[]` when nothing is wrong. Missing and unused rows are not listed here.

Call `view` at the start of these functions, so that each works on the main scenario of a full estimate and on the given
scenario of a view: `estimate_calc.hour_totals` and `widest`; `estimate_money.labour`, `other_costs`, `options`,
`_unknown_costs`; `estimate_changes.compute_changes` (both estimates). Change nothing else there.

Tests (`# AC-57`): write files under `tmp_path/knowledge/estimates/demo/`; a file without the section gives `view(est) is
est` and the same `hour_totals` and `options`; two scenarios sharing a row count it once each; `ROLE-` rows in every
view; a cost of one scenario only; `hour_totals`, `options` and `compute_changes` of the full file equal those of
`view(est, "main")` and differ from the other scenario; missing and unused rows; each structure message; view of a view.

## Task 3: One rate per specialisation, and no leak through a mode

```yaml
id: MF3
title: Find every rate through one function, protect used rate sets and search every mode and scenario for leaks
level: expert
why: a wrong but passing change here would change amounts already sent or leave rates readable under knowledge/
depends_on: [MF2]
files: [core/zavisha_core/estimate_rates.py, core/zavisha_core/estimate_money.py, core/zavisha_core/estimate_leaks.py, plugins/estimate/scripts/estimate.py, tests/test_estimate_mode_rates.py]
protected: [tests/test_estimate_rates.py, tests/test_estimate_rate_codes.py, tests/test_estimate_leaks.py, tests/test_estimate_money.py, tests/test_estimate_cli.py, tests/test_estimate_past_cli.py, tests/test_estimate_gate.py, tests/test_work_log_rates.py, tests/test_estimate_modes_codes.py, tests/test_estimate_scenarios.py]
check: ["uv run python scripts/sync_core.py", "uv run python -m pytest -q tests/test_estimate_mode_rates.py tests/test_estimate_rates.py tests/test_estimate_rate_codes.py tests/test_estimate_leaks.py tests/test_estimate_money.py tests/test_estimate_cli.py tests/test_estimate_past_cli.py tests/test_estimate_gate.py tests/test_work_log_rates.py tests/test_estimate_modes_codes.py tests/test_estimate_scenarios.py"]
criteria: [AC-58, AC-59]
```

Given: `estimate_people.split_code(code) -> (base, mode)`, `HOUR_ID_RE`; rate keys may already end in `+ai` or
`+native`; `estimate_scenarios.scenarios(est)` and `view(est, name)`; `labour` already calls `view`.

`estimate_rates.py`:

- `rate_of(rate_set: RateSet | None, code: str) -> Decimal | None`: None without a set; the own rate of `code` when it is
  a number; else, when `code` has a mode, the rate of the base code; else None. An own `no data` counts as empty. A base
  code never takes the rate of a code with a mode.
- `estimate_money.labour` uses `rate_of`; `missing` still names the code of the row.
- `set_rates`, for a set in `used_sets`: besides what is refused today, refuse a key with a mode whose new value is a
  number, which had no own number before, while the base code had a number before. It goes into the same list as the
  other frozen changes (`"the rate of {code}"`, same message). Allowed: an own `no data`; an own rate when the general
  one was empty; filling both at once when the general one was empty. `closed_rate_sets` already reach `used_sets`.

`estimate.py`, `_rates_status`: a code counts as "with a rate" when `rate_of` gives one. When some listed codes have a
mode and no own number but a general one, the line of that set ends with `"; general rate used for: <codes, sorted,
comma-separated>"`. Lines without such codes are exactly as today. No output holds a rate.

`estimate_leaks.py`:

- `_ID_OR_DATE_RE`: the `SPEC-` alternative also covers a mode, so that `rate SPEC-developer+ai: 150` is still seen as a
  rate: after the code parts add `(?:\+(?:ai|native)(?![a-z]))?`. A number typed against the ending stays visible.
- `_secrets`: compute `options` (and so the amounts) for every scenario: `[view(est, s.name) for s in scenarios(est)] or
  [est]`. `round_change` stays for the estimate as a whole (main scenario). Rates of own keys are already among the known
  rates; keep it so. `_hour_numbers` is unchanged.

Tests (`# AC-58`, `# AC-59`): `rate_of` for own, general, own `no data`, no set, base code with only an own-mode rate;
`options` of rows with modes with one general rate; each allowed and refused case of a used set, the file unchanged
byte for byte on refusal and no rate in any message; `rates status` through `set_rates` plus the command line (copy the
script and core into `tmp_path` as `Project` in `tests/test_estimate_cli.py`); an amount of a scenario that is **not**
the main one written into `knowledge/assumptions.md` is found once rates exist; an amount at the general rate for a
`+native` row is found; `rate SPEC-developer+native: 150` and `| SPEC-developer+ai | 150 PLN |` fail without a rates
file; a row `| SPEC-developer+native | WI-001 | 8 / 16 / 30 |` passes.

## Task 4: Words of the new outputs

```yaml
id: MF4
title: Add the English and Polish terms that the comparison sheet, the rate sheet and the cost case will use
level: medium
files: [core/zavisha_core/i18n.py, core/zavisha_core/i18n/pl.yml, tests/test_estimate_modes_terms.py, tests/test_estimate_xlsx.py]
protected: [tests/test_i18n.py, tests/test_i18n_localize.py, tests/test_i18n_paragraphs.py]
check: ["uv run python scripts/sync_core.py", "uv run python -m pytest -q tests/test_estimate_modes_terms.py tests/test_estimate_xlsx.py tests/test_i18n.py tests/test_i18n_localize.py tests/test_i18n_paragraphs.py"]
criteria: [AC-57]
```

Add to `EN_TERMS` in `i18n.py` and to `terms:` in `i18n/pl.yml` (keys and texts exactly; do not add anything to
`sections:`, a section key without a template fails the lint):

| key | en | pl |
|---|---|---|
| `estimate.modes` | Mode of each specialisation | Tryb pracy specjalizacji |
| `estimate.scenario` | scenario | scenariusz |
| `estimate.xlsx.sheet_comparison` | Comparison | Porównanie |
| `estimate.xlsx.rate_general` | General rate | Stawka ogólna |
| `estimate.xlsx.rate_ai` | Own rate, with AI's help | Stawka własna, z pomocą AI |
| `estimate.xlsx.rate_native` | Own rate, AI-Native | Stawka własna, AI-Native |
| `estimate.xlsx.is_main` | main scenario | scenariusz główny |
| `estimate.xlsx.mode` | Mode | Tryb |
| `estimate.xlsx.base_code` | Specialisation | Specjalizacja |
| `estimate.xlsx.total_hours` | Total hours | Godziny razem |
| `estimate.xlsx.total_amount` | Total amount | Kwota razem |
| `estimate.xlsx.incomplete` | incomplete | niekompletny |
| `estimate.xlsx.in_scenario` | In scenario | W scenariuszu |

In `tests/test_estimate_xlsx.py`, `test_ac_17_sheet_titles_fit`: the number of `sheet_` titles is now 6. New
`tests/test_estimate_modes_terms.py` (`# AC-57`): every key above gives its two texts through `i18n.text`.
