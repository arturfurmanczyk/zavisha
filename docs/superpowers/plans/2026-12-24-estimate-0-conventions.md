# Estimate plugin, past work and specialisations: conventions for every task

Design: `docs/superpowers/specs/2026-12-24-estimate-past-work-design.md`; it extends
`docs/superpowers/specs/2026-12-22-estimate-plugin-design.md` (built). Runs 4 to 6 (worked hours) follow
`docs/superpowers/specs/2026-12-24-estimate-hours-report-design.md`. Where a task and a design differ, the task wins.

- Shared code lives only in `core/zavisha_core/`. Never edit `plugins/*/lib`; a script copies it. You cannot run commands.
- Python 3.11, `from __future__ import annotations`, type hints, lines up to 120 characters, English names, comments and
  messages. Read and write files with `encoding="utf-8"`; write with LF (`path.write_bytes(text.encode("utf-8"))`).
  A changed file keeps its own line endings and every byte that the change does not concern.
- Every number is a `decimal.Decimal`, never a float. The program computes; nothing is guessed.
- A check returns `list[CheckResult]` (`core/zavisha_core/results.py`): `CheckResult(check_id, CheckStatus.X, message, location)`;
  location is `f"{path}:{line}"`. One result per problem, or one `passed` result when there is none.
- Estimate files are read with `load_estimate(path)` (`estimate_spec.py`), rows are edited with
  `edit_row(text, section, line, {column: value})` and `replace_rows(text, section, rows)` (`estimate_tables.py`), files
  are written with `write_text(path, text)` (same module, atomic).
- Ids of who does the work: `ROLE-<digits>`, `STK-<digits>` or a specialisation `SPEC-...` (module `estimate_people.py`).
  `SPEC` is never added to `knowledge_checks.ID_PREFIXES`.
- An estimate whose context row `Basis` says `past work` prices finished work. A missing row means requirements. Files
  without the row, and their checks and exports, behave exactly as before.
- New modules import `openpyxl` and `docx` only inside functions. `yaml` may be imported at the top.
- Tests: pytest, `tmp_path`, no network, no real git remote; git tests make their own temporary repository and set
  `GIT_CEILING_DIRECTORIES`. A test of the command line copies the script and the current core into `tmp_path`, as the
  class `Project` in `tests/test_estimate_cli.py` does. Every test that proves a criterion names its id in a comment
  directly above it, for example `# AC-27`. Test wrong input as well as right input.
- Never print, log or put into an exception message a rate, an amount computed from rates, or a key or value of the
  rates file that breaks a rule.
- No personal names, real rates or names of real projects anywhere, also in tests: use `ROLE-001`, `STK-001`.
- A work log (`knowledge/work-log/<period>.md`) records hours actually worked: modules `work_log_*.py`, script
  `plugins/estimate/scripts/work_log.py`. Every hour comes from the user; no code proposes, fills or rounds one. A closed
  (approved) work log is never changed. The work log holds no rate and no amount.

## Modes and scenarios

Design: `docs/superpowers/specs/2026-12-25-estimate-working-modes-design.md`; plans `2026-12-25-estimate-modes-*.md`.

- An hour row and a rate key may carry a mode: `SPEC-developer+ai` (with AI's help) or `SPEC-developer+native`
  (AI-Native); no ending means without AI. `estimate_people.split_code` gives (base, mode). A person (`Confirmed by`,
  `--by`, `--owner`, feedback role, work log) is checked with `is_known` and never has an ending; an hour row or a rate
  key with `is_hour_code`.
- A scenario (section `scenarios` of an estimate, the first one is the main one) names the mode of each specialisation.
  `estimate_scenarios.view(est, name=None)` is an ordinary `Estimate` with the rows and costs of one scenario (default
  the main one); without the section it is `est` itself. Totals and money call `view`; writing, confirming and checking
  single rows work on all rows; the search for leaks goes through every scenario.
- `estimate_rates.rate_of(rate_set, code)` is the only way to find the rate of a code: its own rate, else the rate of
  the base code.
- A file without the section `scenarios` and without endings behaves exactly as before. Never derive hours of one mode
  from another, and never write a figure "saved thanks to AI".

## Tracks that run at the same time (for the person who starts the runs)

Two runs may go at the same time only when no file is in `files` of both. The coordinating session alone merges.

| Wave | Runs side by side | Starts from |
|---|---|---|
| 1 | `1-specialisations`; `2a-traces` | the commit of this plan |
| 1b | `4-hours` | the last commit of task SP1 |
| 2 | `2-past-work`; `3a-effort-skill`; `4b-hours-traces` | waves 1 and 1b merged |
| 3 | `3-skills`; `5-report` | wave 2 merged |
| 4 | `6-hours-skills` | wave 3 merged |
