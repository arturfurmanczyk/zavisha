# Estimate modes, run 3 of 5: Excel and export

Wave 2, beside `2026-12-25-estimate-modes-2-commands.md`. Starts from the merged run 1.

| Criterion | Meaning |
|---|---|
| AC-65 | the workbook has a general rate and own rates, its summary shows the main scenario, and the check recalculates it |
| AC-66 | with two or three scenarios a live comparison sheet shows them side by side, "incomplete" where rows are missing |
| AC-67 | an export with missing rows is a draft, and the output says which codes use the general rate |

## Task 1: Rate sheet with own rates, summary of the main scenario

```yaml
id: MX1
title: Write general and own rates into the workbook and keep its first sheet to the main scenario
level: hard
files: [core/zavisha_core/estimate_xlsx.py, core/zavisha_core/estimate_past_xlsx.py, core/zavisha_core/estimate_xlsx_check.py, tests/test_estimate_modes_xlsx.py]
protected: [tests/test_estimate_xlsx.py, tests/test_estimate_xlsx_check.py, tests/test_estimate_past_xlsx.py, tests/test_estimate_export.py, tests/test_estimate_past_export.py]
check: ["uv run python scripts/sync_core.py", "uv run python -m pytest -q tests/test_estimate_modes_xlsx.py tests/test_estimate_xlsx.py tests/test_estimate_xlsx_check.py tests/test_estimate_past_xlsx.py tests/test_estimate_export.py tests/test_estimate_past_export.py"]
criteria: [AC-65]
```

Read the three modules, `estimate_scenarios.py`, `estimate_people.py`, `estimate_rates.py` and
`tests/test_estimate_past_xlsx.py` first.

Given: `estimate_people.split_code`, `code_names(codes, root, lang, scenarios=...)`, `specialisations(root, lang)`;
`estimate_rates.rate_of(rates, code)` (own rate, else general); `estimate_scenarios.scenarios(est)`, `view(est, name)`
(rows and costs of one scenario; without the section `est` itself; `labour`, `options`, `hour_totals` already call it);
terms `estimate.xlsx.rate_general`, `rate_ai`, `rate_native`, `in_scenario`.

**Without endings and without the section the workbook is cell for cell as today.**

Names: `_Terms` gets the specialisation names, then `code_names(all effort codes, root, lang,
scenarios=bool(est.scenario_rows))`, then the cost names. So column E of `Hours` shows "developer (AI-Native)", and in an
estimate with scenarios a code without an ending shows "(without AI)".

`Rates` sheet: one row per **base** code of all effort rows, sorted, from row 5; column A is the plain name from
`specialisations` (or the role id). Header: `role`, `rate` when no code has a mode; else `role`, `rate_general` and, for
each mode some code uses, `rate_ai` then `rate_native` (columns B, C, D as needed). B is the general rate or the text
`no data`, yellow. An own column is filled only for a base that uses that mode: the own number, or an empty cell; yellow.
The rate function returns, per code, (own cell or None, general cell).

`Hours` column J: without an own cell as today; with one exactly
`=IF(ISNUMBER(Rates!C5), Rates!C5, IF(ISNUMBER(Rates!B5), Rates!B5, "no data"))` (sheet title quoted as today, the word
is `t.no_data`). "Without a rate" is `rate_of(...) is None`.

Main scenario: `main = view(est)`. When `main` leaves out an effort row or a cost:

- hidden helper columns, one per scenario `i` (0 = main): `Hours` column R, S, T and `Other costs` column M, N, O; header
  `"{in_scenario} {name}"`; value the text `yes` for rows of `view(est, name)`, else no value. Write them also whenever
  there are two or more scenarios.
- every `SUMIFS` of the summary gets one more criterion pair (`Hours!R`, `"yes"`) or (`Other costs!M`, `"yes"`).
- the lists of cells without a rate or price hold only rows of the main scenario.
- past work: ids, kinds and values come from `main` (`_tables` and `expected_cells` take `view(est)`); the two `SUM` of
  the costs columns and the `SUM` of `K` become `SUMIFS(..., M, "yes")`; `expected_cells` uses `rate_of`.

`estimate_xlsx_check.py`:

- Read one more form, checked before the existing guard: `IF(ISNUMBER(a), a, IF(ISNUMBER(b), b, "text"))` (both `a` must
  be the same reference, both `b` too): the number of `a`, else of `b`, else the text. No `eval`.
- `_live`: only rows in the main scenario; the rate cell of a row is its own cell when the set has an own number for the
  code, else the general cell; the expected move of a rate cell is the sum of the hours of all main rows that take their
  rate from it. `_past_problems` moves the hours cell of the first main row.

Tests (`# AC-65`), building `Estimate` objects as `tests/test_estimate_past_xlsx.py` does (`ScenarioRow(scenario,
specialisation, mode_word, line)` in `scenario_rows`), saving and running `check_workbook`: general rate only; own rate;
own `no data`; no rates at all, then numbers typed into B and C and recalculated with `evaluate`; two scenarios with
different rates: summary equals `options(view(est))`, both for requirements and past work, also with a cost of the second
scenario only; no codes with modes gives the same header row "Rate"; Polish.

## Task 2: The comparison sheet

```yaml
id: MX2
title: Add a live sheet that compares two or three scenarios and check it
level: hard
depends_on: [MX1]
files: [core/zavisha_core/estimate_comparison_xlsx.py, core/zavisha_core/estimate_xlsx.py, core/zavisha_core/estimate_xlsx_check.py, tests/test_estimate_comparison_xlsx.py]
protected: [tests/test_estimate_modes_xlsx.py, tests/test_estimate_xlsx.py, tests/test_estimate_xlsx_check.py, tests/test_estimate_past_xlsx.py, tests/test_estimate_export.py]
check: ["uv run python scripts/sync_core.py", "uv run python -m pytest -q tests/test_estimate_comparison_xlsx.py tests/test_estimate_modes_xlsx.py tests/test_estimate_xlsx.py tests/test_estimate_xlsx_check.py tests/test_estimate_past_xlsx.py tests/test_estimate_export.py"]
criteria: [AC-66]
```

Read `estimate_xlsx.py` (hidden flag columns `Hours` R/S/T and `Other costs` M/N/O hold `yes` for scenario 0/1/2),
`estimate_past_xlsx.py`, `estimate_xlsx_check.py` and `estimate_scenarios.py` first.

New module `estimate_comparison_xlsx.py`: `comparison_sheet(sheets, est, rates, titles, t)` and
`expected_cells(est, rates) -> dict[str, Decimal | str]`. When `len(scenarios(est)) >= 2` (requirements and past work),
`build_workbook` adds the sheet `estimate.xlsx.sheet_comparison` right after the first sheet. With one or none there is no
such sheet.

Layout: A1/B1 currency, A2/B2 net or gross. Scenario `i` uses three columns from `2 + 3*i`. Row 4: the scenario name,
for the first `"{name} ({is_main})"`. Row 5: `base_code` in A, then `low`, `likely`, `high` per scenario. Then:

1. `mode` rows: one per base specialisation (sorted): name in A, the mode word (`estimate_people.mode_name`) in the first
   column of each scenario.
2. Empty row; hours per base specialisation and per `ROLE-`/`STK-` id: `SUMIFS` of `Hours` F/G/H over the hidden base
   column and the scenario flag.
3. `total_hours`: `SUM` of the rows above.
4. `without_rate` (likely hours), `sheet_costs` (amount of other costs), `without_price` (number of costs),
   `total_amount`.

Extra hidden helpers: `Hours` Q = the base code (text), U = `=IF(ISNUMBER(J2), G2, "")`, V = `=G2 - SUM(U2:U2)`;
`Other costs` P = 1, Q = `=IF(ISNUMBER(F2), P2, "")`, R = `=P2 - SUM(Q2:Q2)`; each with a header text in row 1.

Totals over the running years, without any number in a formula: amount =
`SUMIFS(flag) - SUMIFS(flag, kind) + SUMIFS(flag, kind)*Rates!B1`, where kind is `maintenance` for `Hours` (column C,
word `t.code("maintenance")`, amounts K/L/M) and `yearly` for `Other costs` (column C, amounts E/F/G).
`total_amount` = that of hours plus that of costs. Amounts use `#,##0;-#,##0;"<no data word>"`.

A scenario with missing rows (`missing_rows(est, name)` not empty): `total_hours` and `total_amount` hold the text
`incomplete` in its three columns, and so do the hours rows of each base that has a missing row. No formula there.

`expected_cells` computes every formula cell and every `incomplete` cell from `view(est, name)` and `rate_of`, not from
the formulas; a total amount equals `options(view(est, name), rates)` of its last scope. `check_workbook` then also: the
sheet is present exactly with two or more scenarios; every expected cell holds a formula with that value or that text;
with every `no data` rate cell set to 1 (in memory) each `without_rate` cell of the sheet is 0.

Tests (`# AC-66`): two and three scenarios; modes named; maintenance and a yearly cost over 3 years; a rate typed in
later moves the amounts; an incomplete scenario shows `incomplete` and its amounts are not there; one scenario has no
sheet; past work; Polish title; a broken formula fails the check; `saved` workbook passes `check_workbook`.

## Task 3: Export of an estimate with scenarios

```yaml
id: MX3
title: Mark an export with missing rows as a draft, refuse a broken scenario table and name the codes at the general rate
level: medium
depends_on: [MX2]
files: [core/zavisha_core/estimate_export.py, tests/test_estimate_modes_export.py]
protected: [tests/test_estimate_export.py, tests/test_estimate_past_export.py, tests/test_estimate_comparison_xlsx.py]
check: ["uv run python scripts/sync_core.py", "uv run python -m pytest -q tests/test_estimate_modes_export.py tests/test_estimate_export.py tests/test_estimate_past_export.py tests/test_estimate_comparison_xlsx.py"]
criteria: [AC-67]
```

Given: `estimate_scenarios.missing_rows(est) -> [(item, code)]` (all scenarios, `[]` without the section),
`structure_problems(est, root) -> [(line or None, message)]`; `estimate_rates.rate_of`; `estimate_people.split_code`.

In `estimate_export.py`:

- `_check_sources`: each structure problem is a `failed` result `estimate.scenarios` (location `path:line` or the path)
  and stops the export like the other failures. Missing rows do not stop it.
- A file is also a draft when `missing_rows(est)` is not empty (Word and Excel, requirements and past work; prefix and
  mark as for other drafts). When that is the only reason, the message says "as a draft, rows are missing".
- The message of the written workbook, when rates are used: after the confidential note, when some effort codes have a
  mode, no own number and a general one, add "; general rate used for: <codes, sorted>".

Tests (`# AC-67`), with estimate files written as text in `tmp_path` with a `scenarios` section (see
`tests/test_estimate_export.py` for the project set-up): approved complete file is no draft; one missing row in the second
scenario makes a draft with the mark; an unknown mode refuses and writes nothing; the general-rate note; no rate in any
message; a file without the section gives the messages of today.
