# Estimate: past work, run 2 of 3: traces, the new basis and Excel

| Criterion | Meaning |
|---|---|
| AC-30 | a script prints a bounded summary of the git history without generated files or authors, for any period |
| AC-31 | an estimate of past work has its own rules; other estimates behave as before |
| AC-32 | past work has no cost case, no next round and no approval |
| AC-33 | a later run adds only new work and never changes confirmed hours without an answer |
| AC-34 | the Excel summary of past work is live, also with only some rates filled in |
| AC-35 | past work exports to Excel only, marked as a draft only while hours are proposed |

## Task 2: The basis "past work"

```yaml
id: PW2
title: Create and check an estimate whose basis is past work
level: hard
files: [core/zavisha_core/estimate_spec.py, core/zavisha_core/estimate_new.py, core/zavisha_core/estimate_checks.py, tests/test_estimate_past_basis.py]
protected: [tests/test_estimate_spec.py, tests/test_estimate_new.py, tests/test_estimate_checks.py, tests/test_estimate_codes.py]
check: ["uv run python -m pytest -q tests/test_estimate_past_basis.py tests/test_estimate_spec.py tests/test_estimate_new.py tests/test_estimate_checks.py tests/test_estimate_codes.py"]
criteria: [AC-31]
```

Read `docs/superpowers/plans/2026-12-24-estimate-0-conventions.md`, the listed core files and
`plugins/estimate/templates/estimate/estimate.md` first. Do not change the template.

`estimate_spec.py`: `PAST_WORK = "past work"`, `BASIS_VALUES = ("requirements", PAST_WORK)`,
`BASIS_FIELDS = ("Basis", "Covered", "Last commit")`, `DONE = "done"`,
`PRIVATE_CALCULATION = "this estimate of past work is a private calculation: it has no cost case, no further round and no approval"`.
`_context` reads these fields too when the rows exist; `CONTEXT_FIELDS` stays as it is. `Estimate.basis` (the cell
without markup, lower case, `requirements` when missing or empty) and `Estimate.past_work`.

`estimate_new.create_estimate` gets `basis: str = ""`, `covered: str = ""`, `last_commit: str = ""`. With `basis=""` the
file is byte for byte as today. With `basis="past work"` the three rows are added after the `Rate set` row (`Last commit`
`none` when empty; values escaped like the other cells). Refused (`estimate.create`): another basis, past work without
`covered`, a `last_commit` that is not empty, `none` or `[0-9a-f]{4,40}`.

`estimate_checks.py`:

- `_check_range`: a `Basis` outside `BASIS_VALUES` fails. With past work: an item whose `Release` is not `first` fails; an
  item of kind `maintenance` fails ("yearly work is not part of past work"); a cost of kind `yearly` fails.
- `_check_coverage` with past work: no requirements file is needed or read, no requirement, capability or
  `changed_requirements` check. Every item's `Covers` must be exactly `done`. The `coverage` table is checked as today:
  one row for each of the ten kinds, `none` with a reason. `not-estimated` rows need a reason. Passed message:
  "every kind of work is covered".
- Without past work nothing changes, and `done` in `Covers` still fails.

Tests (AC-31): a new file of each basis; a passing past-work file without `requirements.md`; each failure; an old file
gives the same list of results as before (assert the messages).

## Task 3: Refuse what past work does not have

```yaml
id: PW3
title: Refuse the cost case, the next round and the approval of an estimate of past work
level: medium
depends_on: [PW2]
files: [core/zavisha_core/estimate_new.py, core/zavisha_core/estimate_cost_case.py, core/zavisha_core/estimate_rounds.py, core/zavisha_core/estimate_approval.py, tests/test_estimate_past_refusals.py]
protected: [tests/test_estimate_cost_case.py, tests/test_estimate_rounds.py, tests/test_estimate_approval.py, tests/test_estimate_new.py]
check: ["uv run python -m pytest -q tests/test_estimate_past_refusals.py tests/test_estimate_cost_case.py tests/test_estimate_rounds.py tests/test_estimate_approval.py tests/test_estimate_new.py"]
criteria: [AC-32]
```

Read `docs/superpowers/plans/2026-12-24-estimate-0-conventions.md` and the listed core files first.
`estimate_spec.py` has `Estimate.past_work` (bool), `PRIVATE_CALCULATION` (the message) and `load_estimate(path)`, which
returns an `Estimate` or a `CheckResult`. In all four places the message is exactly `PRIVATE_CALCULATION`, the status
`failed`, and no file is written or changed:

- `estimate_new.create_cost_case`: after the check that the estimate exists, load it; past work returns
  `_refused("cost-case.create", ...)`.
- `estimate_cost_case.refresh`: after loading the source estimate, `result(CheckStatus.FAILED, PRIVATE_CALCULATION)`.
- `estimate_rounds.next_round`: right after the estimate is loaded, `return failed(PRIVATE_CALCULATION)`, before
  requirements are looked at.
- `estimate_approval.approval_problems`: for an `estimate` that loads and is past work, add a result with id
  `APPROVAL_ID`, location the file.

Tests build the past-work file with `create_estimate(..., basis="past work", covered="everything")` as in
`tests/test_estimate_new.py`, and assert that every file is unchanged.

## Task 4: Commands for past work and a later run

```yaml
id: PW4
title: Add the commands traces, cover and drop, the past-work options of new, and the status lines
level: hard
depends_on: [PW2, PW3]
files: [plugins/estimate/scripts/estimate.py, core/zavisha_core/estimate_effort_edit.py, tests/test_estimate_past_cli.py]
protected: [tests/test_estimate_cli.py, tests/test_estimate_effort_edit.py, tests/test_work_traces.py, tests/test_estimate_past_refusals.py]
check: ["uv run python -m pytest -q tests/test_estimate_past_cli.py tests/test_estimate_cli.py tests/test_estimate_effort_edit.py tests/test_work_traces.py tests/test_estimate_past_refusals.py"]
criteria: [AC-30, AC-33]
```

Read `docs/superpowers/plans/2026-12-24-estimate-0-conventions.md`, the script, `estimate_effort_edit.py`,
`work_traces.py`, `estimate_rates.py` (`protected_path`, `RATES_REL`) and `estimate_spec.py` first.

Given: `work_traces.collect(root, *, since_commit, start, end, path) -> Traces | CheckResult`,
`work_traces.format_traces(traces) -> list[str]`, `work_traces.resolve_commit(root, rev) -> str | None` (full hash of a
commit that is HEAD or an ancestor, else None); `create_estimate(..., basis, covered, last_commit)`;
`Estimate.past_work`, `Estimate.context` with "Covered" and "Last commit".

In `estimate_effort_edit.py` add (same rules as the existing functions: all or nothing, frozen refused, totals rewritten):

```python
def drop_item(path, item: str, reason: str) -> list[CheckResult]
def set_last_commit(path, commit: str) -> list[CheckResult]
```

- `drop_item` (past work only, else `failed`): deletes the `work-items` line and every effort line of the item; in the
  `coverage` row of its kind sets `Items` to the remaining ids or `none`, and an empty `Reason` to "not done" when none is
  left; appends to `not-estimated` a row `Requirement` = the item's name, `Reason` = the reason (template rows of that
  table are removed). The id of the removed item must not stand in that row: an empty reason, or a name or reason holding
  the item id, fails.
- `set_last_commit` (past work only): writes the value into the `Last commit` row of the context.

`estimate.py`:

- `traces [--since-commit H] [--from D] [--to D] [--path P]`, no `--slug` (`dest` for `--from` is `start`, for `--to`
  `end`). First the project must be set up: `.zavisha/config.yml` exists and `protected_path` passes for `RATES_REL` and
  for `exports/estimates/`; otherwise one `failed` `estimate.traces` naming `/zavisha:init` or `/zavisha:upgrade`, and git
  history is not read. Then one `passed` result `estimate.traces` per line of `format_traces`, or the core's result.
- `new` gets `--basis` (only choice `past-work`, passed as "past work"), `--covered` and `--last-commit`.
- `cover --slug S --last-commit H`: `resolve_commit`; None gives `failed` "this commit is not in the history"; else
  `set_last_commit` with the full hash.
- `drop --slug S --item WI-001 --reason "..."`.
- `status` of a past-work estimate adds the lines "basis: past work", "covered: <...>", "last commit: <...>". Other
  estimates print exactly what they print today.
- `totals` of a past-work estimate does not call `store_covered`.

Tests through the command line, one per case of a later run (AC-33): `cover` then `traces --since-commit` shows only new
commits; a new item added to the file and `effort set` leaves confirmed rows byte-identical; new hours for a confirmed row
with `effort set`; `drop`; a commit lost by `git commit --amend` gives the message that asks for a day, and `--from`
works; no commit at all (`Last commit` `none`). AC-30: `traces` refused without config or without the ignore lines.

## Task 5: Excel for past work

```yaml
id: PW5
title: Write and verify a live summary by specialisation and kind of work for past work
level: hard
depends_on: [PW2]
files: [core/zavisha_core/estimate_past_xlsx.py, core/zavisha_core/estimate_xlsx.py, core/zavisha_core/estimate_xlsx_check.py, core/zavisha_core/i18n.py, core/zavisha_core/i18n/pl.yml, tests/test_estimate_past_xlsx.py]
protected: [tests/test_estimate_xlsx.py, tests/test_estimate_xlsx_check.py, tests/test_estimate_export.py, tests/test_estimate_past_basis.py]
check: ["uv run python -m pytest -q tests/test_estimate_past_xlsx.py tests/test_estimate_xlsx.py tests/test_estimate_xlsx_check.py tests/test_estimate_export.py"]
criteria: [AC-34]
```

Read `docs/superpowers/plans/2026-12-24-estimate-0-conventions.md`, `estimate_xlsx.py`, `estimate_xlsx_check.py`,
`estimate_money.py`, `estimate_people.py`, the `estimate.xlsx.*` terms in `i18n.py` and `i18n/pl.yml` first.
`estimate_people.display_name(id, root, lang)` gives the name of a specialisation and returns other ids unchanged;
`specialisations(root, lang)` gives all codes and names. `Estimate.past_work` marks the new basis.

Names, for every estimate: the root is `est.path.resolve().parents[3]` when `is_estimate_path(est.path.resolve())`, else
None. Column A of `Rates` and column E of `Hours` show `display_name`; the names given to `_Terms` also hold the
specialisations, so that "without: SPEC-developer (developer)" reads well. Workbooks of role ids stay as today.

Past work: `build_workbook` keeps the sheets `Hours`, `Other costs`, `Rates` and calls
`estimate_past_xlsx.summary_sheet(...)` for the first sheet (same title `sheet_summary`); no changes sheet. Formulas use
only cell references, `+ - *`, `SUM`, `SUMIFS` and `IF(ISNUMBER(cell), expression, "text")`; no numbers inside formulas.

- Helper columns, hidden, each with a header text in row 1. `Hours`: N = the role id (code), O =
  `=IF(ISNUMBER(J2), G2, "")`, P = `=G2 - SUM(O2:O2)` (likely hours without a rate). `Other costs`: I = the number 1,
  J = `=IF(ISNUMBER(F2), I2, "")`, K = `=I2 - SUM(J2:J2)` (1 for a cost without a price).
- Summary rows 1-6 (label A, value B): estimated, date, currency, amounts, `Covered`, `Last commit`. Rows 7 and 8: the two
  notes as today. C1 stays empty.
- Row 10 header: group, hours low, likely, high, amount low, likely, high, hours without a rate, costs without a price.
- From row 11: one row per id of the effort table, sorted, named with `display_name`; hours and amounts and column H by
  `SUMIFS` over `Hours` F/G/H, K/L/M and P with criterion column N. Then a row "other costs": amounts `SUM` of the costs
  columns E/F/G, I = `SUM` of `Costs!K`. Then "total": B-D `SUM` of the id rows, E-G `SUM` down to the other-costs row, H
  `SUM` of the id rows, I the other-costs cell.
- After one empty row the header again, one row per kind of `KINDS` that has an effort row (criterion column C, the word
  `t.code(kind)`), the same "other costs" row and "total".
- Number formats give the live behaviour: amounts `#,##0;-#,##0;"<no data word>"` (shows `no data` while nothing is
  priced, the partial sum afterwards), H `#,##0.00;-#,##0.00;;`, I `0;-0;;` (both show nothing when everything has a rate
  or price).

`estimate_past_xlsx` also offers `expected_cells(est, rates) -> dict[str, Decimal]` (address -> value), computed from
`Estimate` and `RateSet` without the formulas. `check_workbook` uses it for past work: every listed cell holds a formula
with that value (tolerance as today); then, in memory, every text cell of `Rates!B` and of the costs E-G gets 1, and every
H and I cell of the summary must evaluate to 0; and adding 1 to one `Hours!G` cell moves the likely total hours by 1.
Restore the cells. Other estimates are checked as today.

New terms in `EN_TERMS` and `pl.yml` (en / pl), under `estimate.xlsx.`: `group` Group / Pozycja, `amount_low`,
`amount_likely`, `amount_high` (Amount low, likely, high / Kwota niska, prawdopodobna, wysoka), `without_rate` Hours still
without a rate / Godziny bez stawki, `without_price` Costs still without a price / Koszty bez ceny, `total_row` Total /
Razem, `covered` Covered / Zakres, `last_commit` Last commit covered / Ostatni ujęty commit, `code` Code / Kod,
`with_rate` Hours with a rate / Godziny ze stawką, `past_draft` DRAFT, hours not confirmed / ROBOCZE, godziny
niepotwierdzone. Use the existing terms for hour columns and `sheet_costs` where they fit.

Tests (AC-34): no rates file (rates cells say `no data`, checker passes); some roles with a rate; all; an unpriced cost;
no costs at all; a code `SPEC-developer` and `SPEC-developer-ai` summed separately; Polish; an own specialisation whose
name starts with `=` or holds `"`; `build_workbook` saved and `check_workbook` passing for each; a broken formula failing.

## Task 6: Export of past work

```yaml
id: PW6
title: Export past work to Excel only, with the draft mark while hours are proposed
level: hard
depends_on: [PW4, PW5]
files: [core/zavisha_core/estimate_export.py, plugins/estimate/scripts/estimate.py, tests/test_estimate_past_export.py]
protected: [tests/test_estimate_export.py, tests/test_estimate_past_cli.py, tests/test_estimate_cli.py]
check: ["uv run python -m pytest -q tests/test_estimate_past_export.py tests/test_estimate_export.py tests/test_estimate_past_cli.py tests/test_estimate_cli.py"]
criteria: [AC-35]
```

Read `docs/superpowers/plans/2026-12-24-estimate-0-conventions.md`, `estimate_export.py` and the script first.
`Estimate.past_work`, `estimate_spec.PRIVATE_CALCULATION` and the term `estimate.xlsx.past_draft` (read with
`i18n.text(id, lang)`) exist.

- `_export`: read the estimate first; when it is past work and `docx` is among the kinds, refuse with
  `PRIVATE_CALCULATION` before any cost case is looked for.
- Past work is a draft when any effort row has a status other than `confirmed` (markup removed), not by the frontmatter
  status. A draft has the usual name prefix and the mark of `_mark_draft` with the `past_draft` words; a finished one is
  `estimate-r1.xlsx` without a mark. The written message of a draft says "as a draft, hours are not all confirmed".
  Other estimates are unchanged.
- `estimate.py export` without `--only`: past work passes `("xlsx",)`.

Tests (AC-35): export with and without a rates file, the file read back with `openpyxl` (names of specialisations, C1
mark while proposed, none when all confirmed); `--only docx` refused and nothing written.
