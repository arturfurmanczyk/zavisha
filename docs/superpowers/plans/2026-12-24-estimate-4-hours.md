# Estimate: worked hours, run 1 of 3: the work log, the pool and planning

Design: `docs/superpowers/specs/2026-12-24-estimate-hours-report-design.md` (where this run's tasks say "design"). Built
after the runs `2026-12-24-estimate-1` to `-3`, whose code exists.

| Criterion | Meaning |
|---|---|
| AC-40 | a work log per period, with its own ids; periods never overlap |
| AC-41 | the program computes totals and the pool, with exact thresholds, no pool and carry-over |
| AC-42 | hours are written only as given, one entry per date and specialisation, with the rules for corrections |
| AC-43 | every change of hours prints the state of the pool |
| AC-45 | planned work is sorted into fits, uncertain and move without writing anything |

## Task 1: The work log file

```yaml
id: WH1
title: Add the work-log file type, its periods, settings, ids and creation
level: hard
files: [core/zavisha_core/work_log_spec.py, core/zavisha_core/work_log_edit.py, core/zavisha_core/knowledge_checks.py, plugins/estimate/templates/work-log/work-log.md, core/zavisha_core/i18n.py, core/zavisha_core/i18n/pl.yml, scripts/check_all.py, plugins/estimate/scripts/work_log.py, tests/test_work_log_file.py]
protected: [tests/test_estimate_ids.py, tests/test_knowledge_checks.py, tests/test_i18n.py, tests/test_i18n_localize.py, tests/test_i18n_paragraphs.py, tests/test_check_all.py]
check: ["uv run python scripts/sync_core.py", "uv run python -m pytest -q tests/test_work_log_file.py tests/test_estimate_ids.py tests/test_knowledge_checks.py tests/test_i18n.py tests/test_i18n_localize.py tests/test_i18n_paragraphs.py tests/test_check_all.py"]
criteria: [AC-40]
```

Read `docs/superpowers/plans/2026-12-24-estimate-0-conventions.md`, the design, `core/zavisha_core/estimate_new.py`
(template, `_save`, index line), `estimate_spec.py` (how tables are read into rows), `knowledge_checks.py` (`ID_PREFIXES`,
`_scan_file`), `plugins/estimate/templates/estimate/estimate.md`, `plugins/estimate/scripts/estimate.py` and
`plugins/estimate/scripts/chain.py` first.

A work log is `knowledge/work-log/<period>.md`, frontmatter `artifact: work-log`, `layer: product`, `version: "0.1"`,
`date`, `owner`, `review_by`, `status: draft`, `ai_generated: true`, `sources: ["hours stated by the user"]`,
`inputs: []`. Three sections with markers:

- `settings`: table `| Field | Value |` with rows `Period`, `Pool hours` (number or `none`), `Warn at` (`70, 90`, percent),
  `Step` (`0.25`), `Carry over` (`yes`/`no`), `Currency`, `Amounts in report` (`no`), `Rate set` (empty),
  `Client rates confirmed` (empty), `Last commit covered` (`none`).
- `entries`: `| ID | Date | Work | Specialisation | Hours | Billed | Corrects | Earlier | Evidence |`, ids `WL-001`.
- `totals`: `| Line | Specialisation | Hours |`, empty, written only by the script.

`work_log_spec.py`:

```python
FOLDER = "knowledge/work-log"
FIELDS: tuple[str, ...]   # the ten setting names above
@dataclass(frozen=True) class Period: name: str; start: date; end: date
def parse_period(name: str) -> Period          # ValueError
def log_path(root: Path, name: str) -> Path
def is_work_log_path(path: Path) -> bool       # knowledge/work-log/<valid period>.md
def log_files(root: Path) -> list[tuple[Period, Path]]   # sorted by start
@dataclass(frozen=True) class Settings: pool: Decimal | None; warn: tuple[Decimal, ...]; step: Decimal; carry_over: bool; currency: str; amounts: bool; rate_set: str; client_confirmed: bool; last_commit: str
@dataclass(frozen=True) class Entry: id: str; date: str; work: str; spec: str; hours: str; billed: str; corrects: str; earlier: str; evidence: str; line: int
@dataclass(frozen=True) class TotalLine: name: str; spec: str; hours: str; line: int
@dataclass class WorkLog: path: Path; art: Artifact; period: Period; settings: Settings; entries: list[Entry]; totals: list[TotalLine]
def load_work_log(path: Path) -> WorkLog | CheckResult
def load_all(root: Path) -> list[WorkLog] | CheckResult   # by period start; the first unreadable file gives the result
```

`Entry.value() -> Decimal | None` (None for an empty cell or a text that is no number). `WorkLog.closed` is
`estimate_digest.is_frozen(art)`. Period name: `YYYY-MM` (first to last day) or `YYYY-MM-DD--YYYY-MM-DD` with start <= end;
a range that is exactly one calendar month is refused (use `YYYY-MM`). A missing table or column, an unreadable setting, or a
`Period` that differs from the file name is a `work-log.format` error result, never an exception. Template rows (first cell
starting `<` or ending `-NNN`) are not data.

`work_log_edit.py`: `create_log(root, period, templates_dir, now, *, currency, owner, pool=None, warn=None, step=None,
carry_over=None) -> list[CheckResult]`, check id `work-log.create`. A setting that is None is taken from the newest earlier
log (pool, warn, step, carry over; never amounts, rate set or confirmation), else warn `70, 90`, step `0.25`, carry over
`no`; `pool` has no default when there is no earlier log ("state the pool in hours, or none"). Refused: a bad period, an
existing file, a period that overlaps any log, currency not three capitals, a pool not above zero, thresholds not between 1
and 100 ascending, a step not above zero, `owner` not matching `estimate_people.PERSON_ID_RE`. The file is listed in
`knowledge/index.md` (created when missing) as estimates are.

`knowledge_checks.py`: add `"WL"` to `ID_PREFIXES`. In files of `knowledge/work-log/` only the `entries` section defines
ids; a `WL-` reference is checked only in files of that folder (elsewhere it is ignored, like `WI-` outside estimates).

`templates/work-log/work-log.md`: the form of the estimate template (title `# Work log`, headings `## Settings`,
`## Entries`, `## Totals`, one hint sentence each, no em dashes). Add their Polish translations (`Ewidencja pracy`,
`Ustawienia`, `Wpisy`, `Sumy`) to `i18n/pl.yml` (`titles`, `sections`, `paragraphs`) in the way the estimate template is
translated, and the template folder to `I18N_TEMPLATE_DIRS` in `scripts/check_all.py`.

`scripts/work_log.py`: a new command line with the same frame as `estimate.py` (its own `_Parser` without echoing wrong
values, `--root`, exit codes, no traceback; copy, do not import from `estimate.py`, and do not change `estimate.py`). One
command in this task: `new --period P --currency C --owner X [--pool N|none] [--warn 70,90] [--step 0.25] [--carry-over yes|no]`.

Tests (AC-40): both period forms and every refusal; overlap by one day; a new file parses in English and Polish; settings
carried from the earlier log; `lint_knowledge` passes; `WL-` uniqueness across two files; a ticket text `WL-7` outside the
folder is ignored.

## Task 2: Totals, pool and checks

```yaml
id: WH2
title: Compute totals and the pool, and check a work log in the gate
level: hard
depends_on: [WH1]
files: [core/zavisha_core/work_log_calc.py, core/zavisha_core/work_log_checks.py, core/zavisha_core/gates.py, plugins/estimate/scripts/work_log.py, tests/test_work_log_calc.py]
protected: [tests/test_work_log_file.py, tests/test_gates.py, tests/test_estimate_gate.py, tests/test_gate_mutations.py]
check: ["uv run python scripts/sync_core.py", "uv run python -m pytest -q tests/test_work_log_calc.py tests/test_work_log_file.py tests/test_gates.py tests/test_estimate_gate.py tests/test_gate_mutations.py"]
criteria: [AC-41]
```

Read `docs/superpowers/plans/2026-12-24-estimate-0-conventions.md`, `work_log_spec.py`, `estimate_checks.py`
(`check_estimate_artifact`), `gates.py` (`_analysis_checks`), `estimate_leaks.check_no_rates` and
`estimate_people.is_known` first. Given: `load_work_log`, `load_all`, `WorkLog`, `Entry.value()`, `WorkLog.closed`.

`work_log_calc.py`:

```python
@dataclass(frozen=True) class PoolState: agreed: Decimal | None; carried: Decimal; used: Decimal; left: Decimal | None; above: Decimal | None; without_hours: tuple[str, ...]; passed: tuple[str, ...]; note: str
def carried_over(log: WorkLog, logs: list[WorkLog]) -> tuple[Decimal, str]     # (hours, note)
def pool_state(log: WorkLog, logs: list[WorkLog]) -> PoolState
def total_lines(log: WorkLog, logs: list[WorkLog]) -> list[tuple[str, str, str]]   # (line, spec, hours)
def write_totals(path: Path) -> list[CheckResult]                              # work-log.totals; frozen refused
def pool_lines(state: PoolState) -> list[str]
```

- Billed entries (`Billed` = `yes`) with hours make `used`; corrections (non-empty `Corrects`) may be negative. Entries
  with an empty `Hours` count nothing and are listed in `without_hours` (billed or not).
- Carry-over only when the setting is `yes` and there is a pool: the previous log is the one whose end is the day before
  this start. It must be closed and have a pool, else 0 with a note saying why. Its own unused pool is
  `agreed - max(0, used - carried_in)` clipped to 0..agreed, where `carried_in` and `used` come from its stored totals.
  Carried hours are used first and never carried twice. For a closed log `carried` is read from its own stored totals.
- With a pool: `total = agreed + carried`, `left = max(0, total - used)`, `above = max(0, used - total)`. `passed` holds
  "70%" for a threshold when `used >= threshold / 100 * total` (exactly on the limit counts), in ascending order, and
  "above the pool" when `used > total`. Without a pool: `left`, `above` None, `passed` empty.
- `total_lines`, in this order: `specialisation` once per code with billed hours (all billed entries), `work` (billed,
  neither correction nor earlier), `earlier`, `corrections`, `total`, `not billed`, `agreed` (`none` without pool),
  `carried over`, `used`, `left`, `above pool` (both empty without pool), `without hours` (a count). Numbers with
  `estimate_spec.format_number`.
- `pool_lines`: agreed, carried over, used, left, entries without hours (ids), thresholds passed, the note.

`work_log_checks.check_work_log(art, root, lang) -> list[CheckResult]`: required sections `settings`, `entries`, `totals`,
`check_inputs`, `check_no_rates(art, root)`, `estimate_digest.check_frozen(art)`, then when the file loads:

- `work-log.entries` (failed): `ID` `WL-<digits>`; `Date` `YYYY-MM-DD` inside the period, except: with `Corrects` it is a
  date in the period too, with `Earlier` = `yes` it is before the start; never both; `Billed`, `Earlier` `yes`/`no`
  (`Earlier` may be empty = no); `Work` not empty; `Specialisation` a known `SPEC-` code; `Hours` empty or a non-zero
  multiple of the step; negative only with `Corrects`. `Corrects` names an entry of a closed log that is itself no
  correction, with the same specialisation and `Billed`; the named entry plus all its corrections in all logs is >= 0.
- `work-log.hours`: each billed entry without hours is `unverified` ("no hours yet"); a not billed one is a `passed` row
  "no hours yet (not billed)", so it is always reported and does not block closing.
- `work-log.settings` (failed): `Amounts in report` `yes` without a `Rate set`.
- `work-log.periods` (failed): overlap with another log.
- `work-log.totals` (failed, "run work_log.py totals"): the stored table differs from `total_lines`; `skipped` when entries
  cannot be read.

For a closed log the step, dates and specialisations are checked as above; nothing is recomputed from the previous period.
In `gates._analysis_checks`, a parsed file with `artifact: work-log` returns `check_work_log(art, root, lang)` (import late,
as for estimates). `work_log.py` gets `totals --period` and `check --period`.

Tests (AC-41): sums by hand with quarters; used exactly at 70%, one step below, exactly the pool, one step above; no pool;
a two-month period; carry-over on, previous open, previous closed (set `status: approved` and a `digest` with
`estimate_digest.content_digest`), previous that used carried hours, a gap between periods; each failing check; stale
totals; `run_b1` returns the work-log rows.

## Task 3: Entries and settings

```yaml
id: WH3
title: Add, change and remove entries and settings, printing the pool after each change
level: hard
depends_on: [WH2]
files: [core/zavisha_core/work_log_edit.py, plugins/estimate/scripts/work_log.py, tests/test_work_log_entries.py]
protected: [tests/test_work_log_file.py, tests/test_work_log_calc.py]
check: ["uv run python scripts/sync_core.py", "uv run python -m pytest -q tests/test_work_log_entries.py tests/test_work_log_file.py tests/test_work_log_calc.py"]
criteria: [AC-42, AC-43]
```

Read `docs/superpowers/plans/2026-12-24-estimate-0-conventions.md`, the work_log modules, `estimate_tables.py`,
`diagram_table_write.py` (`_locate`, `_row_text`) and `estimate_confirm.py` (all or nothing) first.

```python
MAX_ENTRIES = 12
def parse_entry(text: str) -> dict[str, str]          # "DATE|SPEC|HOURS|WORK|EVIDENCE[|billed=no][|corrects=WL-001][|earlier=yes]"
def add_entries(root, period: str, entries: list[dict[str, str]]) -> list[CheckResult]
def edit_entry(root, period: str, entry_id: str, changes: dict[str, str]) -> list[CheckResult]
def remove_entry(root, period: str, entry_id: str) -> list[CheckResult]
def change_settings(root, period: str, changes: dict[str, str]) -> list[CheckResult]
```

- Check id `work-log.edit`. Every function works on an existing open log; a closed one is refused: "this period is closed;
  add a correction to the next period". All or nothing: with any problem no byte changes. At most 12 entries a call.
- Rules of an entry are those of the check `work-log.entries` (use one shared function, do not write them twice); in
  addition `Work` has at most 200 characters and no `|`, control character, knowledge id (`knowledge_checks.ID_RE`),
  `SPEC-` code or commit hash (7 to 40 hex characters holding both a digit and a letter). `HOURS` may be empty; zero is
  refused; the value is written exactly as given (`,` becomes `.`), never rounded. Specialisation: a known `SPEC-` code.
- New ids continue the highest `WL-` number of all logs, three digits. Rows are appended; template rows are removed; no
  other row changes. `edit_entry` changes named cells only; `remove_entry` deletes one line.
- After every change `write_totals`; when it fails the original bytes are restored. The results end with `passed` rows
  `work-log.pool`, one per line of `pool_lines(pool_state(log, load_all(root)))`. `remove_entry` and `edit_entry` print
  them too.
- `change_settings` accepts pool, warn, step, carry over, currency (not amounts or rate set; a later task adds them) with the
  validation of `create_log`; a new step must fit every entry.

`work_log.py`: `add --period P --entry "..."` (repeatable), `edit --period P --id WL-001 [--date --work --spec --hours
--billed --evidence]`, `remove --period P --id WL-001`, `settings --period P [--pool --warn --step --carry-over --currency]`,
`status [--period P]` (default the log with the latest start; settings, closed or open, pool lines). Messages never repeat
a description.

Tests: AC-42 every refusal (13 entries, zero, not a multiple, negative without `corrects`, `corrects` of an open period,
sum below zero over two corrections, bad description), an entry without hours, forgotten work, byte comparison, CRLF,
rollback. AC-43: each changing command prints the pool lines, also the passed threshold.

## Task 5: What still fits

```yaml
id: WH5
title: Sort planned work into fits, uncertain and move against the hours left
level: hard
depends_on: [WH3]
files: [core/zavisha_core/work_log_fit.py, plugins/estimate/scripts/work_log.py, tests/test_work_log_fit.py]
protected: [tests/test_work_log_entries.py]
check: ["uv run python scripts/sync_core.py", "uv run python -m pytest -q tests/test_work_log_fit.py tests/test_work_log_entries.py"]
criteria: [AC-45]
```

Read `docs/superpowers/plans/2026-12-24-estimate-0-conventions.md`, `work_log_calc.py`, `estimate_spec.py`
(`load_estimate`, `Range`, `parse_range`, `Effort.hours()`, `round_files`) first.

```python
@dataclass(frozen=True) class Planned: name: str; hours: Range; mark: str     # "confirmed" | "proposed" | "given"
def parse_planned(text: str) -> Planned          # "name|low|likely|high[|proposed]", ordered, else ValueError
def from_estimate(root, slug: str, items: list[str] | None) -> list[Planned] | CheckResult
def fit(left: Decimal, works: list[Planned]) -> list[tuple[Planned, str]]     # "fits" | "uncertain" | "move"
```

- In the given order, with running sums of the work not moved: `fits` when the sum of high including this one is <= left;
  else `uncertain` when the sum of likely including it is <= left; else `move` (its hours are not added).
- `from_estimate`: the newest round; per work item the sum of its effort rows (`Effort.hours()`); `confirmed` when all its
  rows are confirmed, else `proposed`. Without `items`: all items of release `first` whose kind is not `maintenance`, in
  file order. An unknown item fails.
- `work_log.py fit --period P (--work "..." repeatable | --estimate slug [--items WI-001,WI-002])`: `failed` without a pool.
  `left` comes from `pool_state`. One `passed` line `work-log.fit` per work: verdict, name, "low / likely / high", mark; then
  the hours left and the entries without hours. Nothing is written.

Tests (AC-45): exact limits, order matters, both sources, the mark, nothing left, no byte of any file changes.
