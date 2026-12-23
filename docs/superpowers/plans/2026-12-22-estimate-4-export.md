# Estimate plugin, run 4 of 5: Word, Excel and the commands

| Criterion | Meaning |
|---|---|
| AC-17 | the workbook has live formulas that point at the right cells and give the program's totals |
| AC-18 | the Word file holds the cost case with amounts and no rates |
| AC-19 | files are written only to an ignored folder, drafts are marked, nothing is overwritten silently |
| AC-20 | one script gives every command the skills need |

## Task 1: Workbook

```yaml
id: E1
title: Build the Excel workbook with live formulas
level: hard
files: [core/zavisha_core/estimate_xlsx.py, core/zavisha_core/i18n.py, core/zavisha_core/i18n/pl.yml, tests/test_estimate_xlsx.py]
protected: [tests/test_i18n.py]
check: ["uv run python -m pytest -q tests/test_estimate_xlsx.py tests/test_i18n.py"]
criteria: [AC-17]
```

Read `estimate_spec.py`, `estimate_calc.py`, `estimate_rates.py`, `estimate_money.py`, `estimate_changes.py` and `i18n.py` in `core/zavisha_core/` first.

`build_workbook(est, rates: RateSet | None, lang, previous: tuple[Estimate, RateSet | None] | None = None) -> openpyxl.Workbook`. Sheets, with fixed internal order and titles from new `EN_TERMS` with the prefix `estimate.xlsx.` (Polish in `pl.yml`; titles of at most 31 characters):

1. Summary: what is estimated, round, date, currency, net or gross, years; then one-off, yearly and total for `first`, `later` and all, and own, business and yearly hours; each low, likely, high.
2. Hours: one row per effort row: item id, name, kind, release, role, hours low / likely / high, status, the rate looked up from Rates, cost low / likely / high.
3. Other costs: id, name, kind, release, low, likely, high, source.
4. Rates: role and rate; the years and the hours per day also stand here as input cells.
5. Changes, only with `previous`: the rows of `changes`, then the change caused by scope and the change caused by rates.

Formulas use only these forms, so that the next task can check them: a cell reference, `+`, `-`, `*`, `SUM(range)`, `SUMIFS(sum range, criteria range, "text", ...)` and
`IF(ISNUMBER(cell), expression, "no data text")`. Every cost and every total is a formula; hours, rates, prices and years are plain input cells with one fill colour that the Summary explains. The change caused by scope and by rates may be
written as numbers from `round_change`, marked as calculated by the program.

An unknown rate or cost is the text `no data` (in the content language), never 0. Next to each total with a missing value stands "at least, without: ..." with the ids. A proposed row shows the status "proposed, not confirmed" and has another fill colour.

Text from the project is always written as a string: set `data_type = "s"` when it starts with `=`, `+`, `-` or `@`. Sheet names in formulas are quoted. Set `wb.calculation.fullCalcOnLoad = True`, freeze the header rows, set column widths and number formats, and
set landscape printing one page wide.

Tests save the file, load it again with openpyxl and read cells: English and Polish, no rates, one missing rate, one missing cost, no `later` items, a name that starts with `=`.

## Task 2: Check of the formulas

```yaml
id: E2
title: Recalculate the workbook from its formulas and compare it with the program's totals
level: hard
depends_on: [E1]
files: [core/zavisha_core/estimate_xlsx_check.py, tests/test_estimate_xlsx_check.py]
check: ["uv run python -m pytest -q tests/test_estimate_xlsx_check.py"]
criteria: [AC-17]
```

Read `core/zavisha_core/estimate_xlsx.py`, `estimate_money.py` and `estimate_calc.py` first.

- `evaluate(workbook) -> dict[tuple[str, str], Decimal | str | None]`: values by sheet title and cell. A small parser for exactly the forms listed in `estimate_xlsx.py`; never `eval`. `SUM` and `SUMIFS` skip text, like Excel; `*`, `+` and `-` with text raise
  `ValueError`. An unknown form, a reference outside the used cells of a sheet, or a circular reference raises `ValueError` naming the cell.
- `check_workbook(path, est, rates) -> list[CheckResult]`, id `estimate.workbook`: loads the saved file, evaluates it and compares every total of the Summary with `options` and `hour_totals` (difference below 0.005). It also changes in memory one hours cell and one rate cell and checks
  that the total moves by the expected amount: this proves that the formulas are live. A failure names sheet and cell, never the amount.
- Tests damage a good workbook: a formula shifted by one row, a range that misses the last row, a number in place of a formula, a wrong criterion text; each must fail.

## Task 3: Word file

```yaml
id: E3
title: Build the Word file of the cost case with amounts filled in
level: hard
depends_on: [E1]
files: [core/zavisha_core/estimate_docx.py, core/zavisha_core/i18n.py, core/zavisha_core/i18n/pl.yml, tests/test_estimate_docx.py]
protected: [tests/test_i18n.py]
check: ["uv run python -m pytest -q tests/test_estimate_docx.py tests/test_i18n.py"]
criteria: [AC-18]
```

Read `core/zavisha_core/estimate_cost_case.py`, `estimate_money.py`, `estimate_spec.py`, `markdown_scan.py` and the template `plugins/estimate/templates/estimate/cost-case.md` first.

`build_document(cost_case: Artifact, est, rates, lang, previous=None, draft: bool) -> docx.document.Document`:

- Markdown to Word with the built-in styles: title, headings, paragraphs, `-` and numbered lists, tables (header row repeated, style "Table Grid"), bold, italic, code text and links (text only). Comments, section markers and frontmatter do not appear. The status line of the template is replaced by
  round, date, version and status. Anything not known is written as plain text, never dropped.
- Every placeholder of `PLACEHOLDERS`, also with spaces inside the braces (`{{ money.first.total }}`), becomes `amount_text`; without rates it becomes `no data`. An unknown placeholder raises `ValueError`. After building, no `{{` is left.
- The document never holds a rate: after building, the text is searched for every rate of the set next to a currency or a price per time; a hit raises `ValueError` without the value.
- `draft=True`: the first paragraph is "DRAFT, not approved" (Polish: "WERSJA ROBOCZA, niezatwierdzona"), large, and the same words stand in the header of every page.
- Core properties: title only; author and last modified by are empty.

Tests save and reopen the file and read paragraphs, table cells, headers and properties, in both languages.

## Task 4: Safe export

```yaml
id: E4
title: Write both files only to the ignored folder, mark drafts and never overwrite silently
level: expert
why: the workbook holds rates; written to a folder that git follows, it would leave the company with the next push
depends_on: [E2, E3]
files: [core/zavisha_core/estimate_export.py, tests/test_estimate_export.py]
check: ["uv run python -m pytest -q tests/test_estimate_export.py"]
criteria: [AC-19]
```

Read `core/zavisha_core/estimate_rates.py` (`protected_path`), `estimate_xlsx.py`, `estimate_xlsx_check.py`, `estimate_docx.py`, `estimate_cost_case.py`, `estimate_digest.py` and `approval.py` first.

`export(root, slug, round_number, kinds=("docx", "xlsx"), overwrite=False, run=run_bounded) -> list[CheckResult]`, id `estimate.export`:

- Order: the checks of the files; `protected_path(root, "exports/estimates/<slug>/")`; targets; build in memory; write to a temporary file in the same folder; `check_workbook` on it; `os.replace`. Any failure leaves no new file, no temporary file and no changed old file, also when only the second of two files fails.
- Names `cost-case-rN.docx` and `estimate-rN.xlsx`. When the source is not approved, the name starts with `DRAFT-` (Polish `ROBOCZE-`). The workbook is a draft when the estimate is; the document when the cost case or its estimate is. A file whose digest does not match is refused, never exported
  as approved. A draft with failed `estimate.range`, `estimate.totals`, `estimate.no-rates` or `cost-case.source` is refused; `proposed` rows are allowed in a draft.
- An existing target without `overwrite` gives `unverified` "already exists; ask the user", and nothing is written.
- The rate set is the one named in the context. No name or no rates file: money is `no data`, with an `unverified` result saying so. A name that the rates file does not have, or a different currency, is refused.
- `previous` is the round before, with its own rate set, when it exists.
- The slug must match `^[a-z0-9][a-z0-9-]*$`; the target must resolve inside `exports/estimates/`, also through links.
- The result for the workbook always says that it holds rates and is confidential. A locked target (open in Excel) gives a plain message to close it.

## Task 5: One script

```yaml
id: E5
title: Give the skills one script with every command
level: hard
depends_on: [E4]
files: [plugins/estimate/scripts/estimate.py, tests/test_estimate_cli.py]
check: ["uv run python scripts/sync_core.py", "uv run python -m pytest -q tests/test_estimate_cli.py"]
criteria: [AC-20]
```

Read `plugins/analyst/scripts/analysis_new.py`, `plugins/zavisha/scripts/approve.py` and every `core/zavisha_core/estimate_*.py` first. The script only parses arguments, calls the core and prints `format_results`.

PEP 723 header with `pyyaml>=6`, `jsonschema>=4`, `openpyxl>=3.1.5`, `python-docx>=1.2.0`; only `export` may need the last two. Project root: `--root`, else `CLAUDE_PROJECT_DIR`, else the current folder. Exit code from `exit_code`. Output in UTF-8. A problem never shows a traceback.

- `new --slug S --estimated TEXT --currency PLN [--amounts net|gross] [--years 3] [--hours-per-day 8] [--way-of-working TEXT]`
- `status --slug S`: newest round, status, sent or not, rows proposed and confirmed, open feedback, exported files
- `confirm --slug S --rows ROLE-001:WI-001,ROLE-002:WI-001 --by ROLE-003 [--hours "10 / 20 / 30"]`
- `totals --slug S`: hour totals and the covered requirements
- `check --slug S [--round N]`: every check of the estimate and, when it exists, the cost case
- `rates set --set NAME [--currency PLN] [--amounts net|gross] ROLE-001=150 ...` and `rates status`: which roles have a rate and which do not, never a value; `used_sets` comes from the frozen rounds of all estimates
- `use-rates --slug S --set NAME`: writes the name into the context of a round that is not frozen
- `feedback add --slug S --text T --role ROLE-001 --outcome open [--reason R]` and `feedback set --slug S --id FB-001 --outcome accepted [--reason R]`
- `revise --slug S --sent yes|no` (required; there is no default)
- `changes --slug S [--cause WI-001=FB-001 ...]`
- `cost-case --slug S`: creates the cost case of the newest round, or refreshes its computed parts
- `export --slug S [--round N] [--only docx|xlsx] [--overwrite]`

Tests run the script as a process on a temporary project with a real git repository: one full pass from `new` through `confirm`, `rates set`, `totals`, `cost-case`, approval by the function `approve`, `export`, `revise --sent yes`, `feedback add`, `changes` to the export of round 2, then wrong arguments. No output of any
command contains a rate.
