# Estimate: worked hours, run 2 of 3: closing, rates and the report

Design: `docs/superpowers/specs/2026-12-24-estimate-hours-report-design.md`. Follows run `2026-12-24-estimate-4-hours`.

| Criterion | Meaning |
|---|---|
| AC-46 | a period is closed only by the approval click; a closed log is frozen and a change is noticed |
| AC-47 | a set of client rates is taken knowingly and cannot change once a closed period names it |
| AC-48 | no rate and no amount computed from the work log is shown under knowledge/ |
| AC-49 | the Word report for the client |
| AC-50 | the Excel report with live formulas and only the client's rates |
| AC-51 | reports are marked draft until closed, never overwritten silently, and clash with no estimate |

## Task 1: Closing through approval

```yaml
id: RP1
title: Extend approval, digest and frozen check to the work log
level: expert
why: this is the one path that freezes what a client was sent, shared by every plugin; a wrong change still looks like a passed approval
files: [core/zavisha_core/estimate_approval.py, core/zavisha_core/estimate_digest.py, core/zavisha_core/approval.py, tests/test_work_log_approval.py, tests/test_work_log_calc.py]
protected: [tests/test_estimate_approval.py, tests/test_estimate_digest.py, tests/test_approval.py, tests/test_approval_click.py, tests/test_work_log_entries.py]
check: ["uv run python -m pytest -q tests/test_work_log_approval.py tests/test_estimate_approval.py tests/test_estimate_digest.py tests/test_approval.py tests/test_approval_click.py tests/test_work_log_calc.py tests/test_work_log_entries.py"]
criteria: [AC-46]
```

Read `docs/superpowers/plans/2026-12-24-estimate-0-conventions.md`, `approval.py`, `estimate_approval.py`,
`estimate_digest.py`, `gates._analysis_checks`, `guard.py` (approved files), `work_log_spec.py` and `work_log_checks.py`
first. Estimates and cost cases must behave exactly as before, messages included.

Given: a work log has `artifact: work-log` and lies at `knowledge/work-log/<period>.md`;
`work_log_spec.is_work_log_path(path)`, `load_work_log(path) -> WorkLog | CheckResult`; the check functions of
`work_log_checks` and `check_work_log(art, root, lang)`.

- `estimate_approval`: `is_digest_type(art)` is True for `estimate`, `cost-case` and `work-log`; `is_estimate_type` keeps
  its meaning. `approval_problems` for a work log: load it (an error result stops), then the checks for entries, hours,
  settings, periods and totals, `check_no_rates`, `check_frozen`, each through `_guarded`; `failed`, `error` and
  `unverified` become `failed` (so a billed entry without hours, stale totals, amounts without a rate set and a draft with
  an unreadable rates file all refuse). Labels: a file in `knowledge/work-log/` with a period name must have exactly
  `artifact: work-log` (also through a link, case ignored); `Work-Log`, `worklog`, `work log` are refused; a work log
  outside the project root cannot be approved.
- `approval.py`: every place that now asks `is_estimate_type` for the digest and the re-read asks `is_digest_type`. No other
  change. Approval needs no `rates.yml`.
- `estimate_digest.check_frozen`: for a work log the check id is `work-log.frozen` and the messages say "the period is
  closed but has no digest" / "the file differs from its recorded digest; a correction is an entry in the next period".
  `tests/test_work_log_calc.py::test_ac41_other_failing_checks` still expects the old id: in its row `("status: draft",
  "status: approved", "estimate.frozen")` change the id to `work-log.frozen`. Change nothing else in that file.

Tests (AC-46), in the form of `test_estimate_approval.py`: approve a good log (status, `verified_by`, `digest`); each
refusal leaves the file byte for byte and writes no log line; a changed closed log fails `work-log.frozen` in the gate and
cannot be edited by the script (`add`, `settings`, `cover`, `totals`); approval of the previous log makes the next one's
totals stale when carry-over is on; wrong label, other folder, outside the root; a file changed during approval.

## Task 2: Client rates and the leak search

```yaml
id: RP2
title: Name a client rate set safely, keep closed sets unchanged and find amounts of the work log in knowledge/
level: expert
why: an internal cost rate shown to a client, or a rate left in the repository, cannot be taken back and looks like a passed check
depends_on: [RP1]
files: [core/zavisha_core/work_log_edit.py, core/zavisha_core/work_log_spec.py, core/zavisha_core/work_log_checks.py, core/zavisha_core/estimate_leaks.py, plugins/estimate/scripts/work_log.py, plugins/estimate/scripts/estimate.py, tests/test_work_log_rates.py]
protected: [tests/test_estimate_leaks.py, tests/test_estimate_rates.py, tests/test_estimate_rate_codes.py, tests/test_estimate_cli.py, tests/test_work_log_approval.py, tests/test_work_log_entries.py, tests/test_work_log_calc.py]
check: ["uv run python -m pytest -q tests/test_work_log_rates.py tests/test_estimate_leaks.py tests/test_estimate_rates.py tests/test_estimate_rate_codes.py tests/test_estimate_cli.py tests/test_work_log_approval.py tests/test_work_log_entries.py tests/test_work_log_calc.py"]
criteria: [AC-47, AC-48]
```

Read `docs/superpowers/plans/2026-12-24-estimate-0-conventions.md`, `estimate_leaks.py`, `estimate_rates.py`
(`load_rates`, `RateSet`, `set_rates(..., used_sets=...)`), `estimate_money.py`, `plugins/estimate/scripts/estimate.py`
(`_rates_set`, `_all_rounds`) and the work_log modules first.

- `work_log_spec.closed_rate_sets(root) -> frozenset[str] | CheckResult`: the `Rate set` of every closed log; an unreadable
  log gives the result (fail closed: it may be closed).
- `estimate.py rates set`: add these names to `used_sets`; on the result, stop with it. Messages of `set_rates` stay, and
  its words "approved or sent round" may stay. `set_rates` lets a used set replace `no data`; for a set of a closed log
  whose report has amounts, refuse that too for every specialisation billed in that log ("a closed period already uses
  this set; use a new set"), or a later export would differ from the report that was sent.
- `change_settings` accepts `amounts` (`yes`/`no`) and `rate_set`, with a keyword `client_confirmed: bool = False`. A named
  set must exist in `load_rates` and have the currency of the log. When the context of any round of any estimate names it
  (an unreadable estimate counts as naming it) and `client_confirmed` is False: `failed`, "this set is named by an
  estimate and may hold costs, not prices; name another set, or confirm that it is meant for the client". The confirmation
  writes `Client rates confirmed` = `yes`, any other set clears it. `amounts = no` clears `Rate set` and the confirmation.
  A rate or an amount appears in no message.
- `work_log_checks`, `work-log.settings` (failed): amounts `yes`, the set is named by an estimate and the confirmation is
  not `yes`. So a hand-edited cell cannot be closed. A closed log is not judged by estimates made later.
- `work_log.py settings`: `--amounts-in-report yes|no`, `--rate-set NAME`, `--client-rates-confirmed`.
- `estimate_leaks`: `check_no_rates` works for a work-log file (currency from its settings; no estimate round). `_secrets`
  also gets, for every work log and every rate set in its currency: hours times rate of every billed entry, the sum per
  specialisation, the total, and the sums of work, earlier and correction entries (absolute values), rounded as the other
  amounts. All hours of entries and of totals tables are exempt like hour totals. This holds when checking an estimate, a
  cost case or a work log, also for the other files under `knowledge/`. An unreadable work log gives `unverified`.

Tests: AC-47 refusal without confirmation and with it; hand edit refused at approval; `rates set` cannot change a closed
log's set, also not a `no data` rate of a specialisation billed there, and fails closed on a broken log. AC-48: without rates a money value or a price per time in a
work description fails; with rates the rate and each kind of amount is found in the log, in `assumptions.md` and in an
estimate; entry hours equal to a rate pass; no number in any message.

## Task 3: Report data and the Word file

```yaml
id: RP3
title: Build the report of one period and its Word document
level: hard
depends_on: [RP2]
files: [core/zavisha_core/work_log_report.py, core/zavisha_core/work_log_docx.py, core/zavisha_core/i18n.py, core/zavisha_core/i18n/pl.yml, tests/test_work_log_docx.py]
protected: [tests/test_estimate_docx.py, tests/test_i18n.py]
check: ["uv run python -m pytest -q tests/test_work_log_docx.py tests/test_estimate_docx.py tests/test_i18n.py"]
criteria: [AC-49]
```

Read `docs/superpowers/plans/2026-12-24-estimate-0-conventions.md`, `work_log_spec.py`, `work_log_calc.py`,
`estimate_docx.py` (`_table`, `_mark_draft`), `estimate_people.display_name(id, root, lang)` and the `estimate.docx.*`
terms first.

```python
@dataclass(frozen=True) class Row: number: int; date: str; work: str; code: str; name: str; hours: Decimal | None; kind: str; corrected_date: str
@dataclass(frozen=True) class SpecLine: code: str; name: str; hours: Decimal; rate: Decimal | None; amount: Decimal | None
@dataclass(frozen=True) class Report: period: Period; rows: tuple[Row, ...]; specs: tuple[SpecLine, ...]; work: Decimal; earlier: Decimal; corrections: Decimal; total: Decimal; state: PoolState; amounts: bool; currency: str; net_or_gross: str; amount_total: Decimal | None; missing: tuple[str, ...]; closed: bool
def report_data(root: Path, log: WorkLog, logs: list[WorkLog], rates: RateSet | None, lang: str, include_not_billed: bool = False) -> Report
def build_document(report: Report, lang: str) -> docx.document.Document
```

- `kind`: `work`, `earlier`, `correction`, `not billed` (not billed wins). Rows in order of date, then id, numbered from 1;
  not billed rows only with `include_not_billed`. Totals and specialisations count billed hours only, all kinds.
- Amounts only when the log says `yes` and `rates` is given (else ValueError when the log says `yes`): billed hours times
  the rate of the specialisation, hours above the pool at the same rate, no fixed fee, unused hours not charged. A missing
  rate: that line has no amount, `amount_total` is the partial sum and `missing` names the specialisations (names, not
  codes). Sums are exact, shown rounded half up to two decimals.
- Word: title with the period; summary (total hours, and earlier work and corrections on their own lines when not zero);
  table number, date, work, specialisation, hours (a correction reads "Correction of <date of the corrected entry>: <work>",
  earlier work is marked "from an earlier period"); totals per specialisation (with rate and amount when amounts; "no data"
  and the sentence naming what is missing); pool: agreed, carried over, used, above the pool on its own line (left out
  without a pool); with amounts, "net" or "gross" and the currency. Closed: no mark; otherwise the draft mark.
- The document holds no `WL-`, `SPEC-`, `ROLE-` id, no evidence, no hash and no file path, also not in its properties.
- New terms under `work_report.` in `EN_TERMS` and `pl.yml`; numbers and no-data words follow the content language.

Tests (AC-49), reading the file back: English and Polish, with and without amounts, missing rate, above the pool, carry-over,
correction and earlier rows, not billed with and without the option, draft and closed, no id or evidence anywhere, rates of
another set nowhere.

## Task 4: The Excel file

```yaml
id: RP4
title: Write the Excel report with live formulas and verify it
level: hard
depends_on: [RP3]
files: [core/zavisha_core/work_log_xlsx.py, core/zavisha_core/estimate_xlsx_check.py, core/zavisha_core/i18n.py, core/zavisha_core/i18n/pl.yml, tests/test_work_log_xlsx.py]
protected: [tests/test_estimate_xlsx.py, tests/test_estimate_xlsx_check.py, tests/test_estimate_past_xlsx.py, tests/test_work_log_docx.py]
check: ["uv run python -m pytest -q tests/test_work_log_xlsx.py tests/test_estimate_xlsx.py tests/test_estimate_xlsx_check.py tests/test_estimate_past_xlsx.py tests/test_work_log_docx.py"]
criteria: [AC-50]
```

Read `docs/superpowers/plans/2026-12-24-estimate-0-conventions.md`, `work_log_report.py`, `estimate_xlsx.py` (`_put_text`,
`_put`, `_header`, `_layout`, `_fill`, `_quoted`) and `estimate_xlsx_check.py` (`evaluate`) first. Given: `Report`, `Row`,
`SpecLine` (fields in `work_log_report.py`).

`build_workbook(report: Report, lang: str)` and `check_report_workbook(path: Path, report: Report) -> list[CheckResult]`
(id `work-log.workbook`).

- Sheets: Summary, Work, and Rates only when `report.amounts`. Rates lists only the specialisations of the report's rows,
  with the client rate or the no-data word. No other set, role or name from the rates file reaches the workbook.
- Work: number, date, work, specialisation, hours, kind, and with amounts `=IF(ISNUMBER(Rates!B2), E2*Rates!B2, "<no data>")`
  (quoted sheet title) for billed rows with hours. Hidden columns with a header: the code of billed rows (empty otherwise)
  and the kind code (`work`, `earlier`, `correction`). Text always as text cells (`_put_text`).
- Summary: per specialisation hours `SUMIFS(Work hours, code column, code)` and amounts likewise (zero shows the no-data
  word by number format); total `SUM`; work, earlier, corrections by `SUMIFS` on the kind code of billed rows; agreed and
  carried over as numbers; used = the total cell; left `=MAX(B5 + B6 - B7, H1)` and above `=MAX(B7 - B5 - B6, H1)` with
  real addresses, H1 a hidden cell holding 0; amount total `SUM`, and the sentence naming missing rates. No pool: no pool
  rows. C1 is free; a draft gets the draft words there and in the page header.
- `estimate_xlsx_check`: the evaluator learns exactly `MAX(a, b)` with two expressions separated by ", "; `MAX(A1:A2)` stays
  refused.
- `check_report_workbook`: recompute with `evaluate`; every total equals the report (tolerance as there); adding 1 to one
  hours cell of a billed row moves the total by 1 (restore it).

Tests (AC-50): the cases of the Word task, formulas present, the checker passing and failing on a damaged formula, the
client's set only (compare every cell), a description starting with `=`.

## Task 5: Export the report

```yaml
id: RP5
title: Export the Word and Excel report of one period, all or nothing
level: hard
depends_on: [RP4]
files: [core/zavisha_core/work_log_export.py, core/zavisha_core/estimate_new.py, plugins/estimate/scripts/work_log.py, tests/test_work_log_export.py]
protected: [tests/test_estimate_export.py, tests/test_estimate_new.py, tests/test_work_log_entries.py, tests/test_work_log_rates.py]
check: ["uv run python -m pytest -q tests/test_work_log_export.py tests/test_estimate_export.py tests/test_estimate_new.py tests/test_work_log_entries.py tests/test_work_log_rates.py"]
criteria: [AC-51]
```

Read `docs/superpowers/plans/2026-12-24-estimate-0-conventions.md`, `estimate_export.py` (reuse `_File`, `_targets`,
`_temporary`, `_replace_all`, `_Refused`, `_refusal`, `_DRAFT_PREFIX`; do not change it), the work_log modules and the
script first. Given: `report_data(root, log, logs, rates, lang, include_not_billed) -> Report`, `build_document(report,
lang)`, `build_workbook(report, lang)`, `check_report_workbook(path, report)`, `load_all`, `load_rates`, `closed`.

`export_report(root, period, kinds=("docx", "xlsx"), overwrite=False, include_not_billed=False, run=run_bounded)`:

- Targets `exports/estimates/work-log/<period>/work-report-<period>.docx` and `.xlsx`; `_targets(root, f"work-log/{period}",
  ...)` requires that git ignores them. A log that is not closed gets the draft prefix (`DRAFT-`, Polish `ROBOCZE-`).
- Refused: no such log, a failed or error result of the checks for entries, settings, periods, totals, no-rates or frozen
  (`unverified` hours are allowed in a draft only); amounts `yes` when the rates file or the set cannot be used.
- An existing file is replaced only with `overwrite`; both files or none; the workbook is checked before it replaces
  anything; a source changed during the export stops it. No rate or amount in any message; the workbook with rates is named
  as holding the client's rates.
- `estimate_new.create_estimate` refuses the slug `work-log` ("this name is taken by the work reports").

`work_log.py export --period P [--only docx|xlsx] [--include-not-billed] [--overwrite]`.

Tests (AC-51): draft and closed names, no silent overwrite, not ignored folder, open file, each refusal leaves nothing, both
files read back after approval, the slug.
