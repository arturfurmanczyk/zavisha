# Six corrections after the second trial, and market rates: plan for parallel sessions

Design of market rates: `docs/superpowers/specs/2026-12-26-estimate-market-rates-design.md`. Conventions:
`2026-12-24-estimate-0-conventions.md`. Everything goes into the unreleased 1.28.0; no version changes.

## Waves

| Wave | Session | Branch and folder | Tasks | Model |
|---|---|---|---|---|
| 1 | A. Instructions | `estimate-fix-instructions`, `zavisha-est-fix-instructions` | A1, A2 | sonnet |
| 1 | B. Excel export | `estimate-fix-export`, `zavisha-est-fix-export` | B1, B2 | sonnet |
| 1 | C. Market rates, calculation | `estimate-market-core`, `zavisha-est-market-core` | C1, C2, C3 | opus for C3 (money), else sonnet |
| 2 | D. Market rates in Excel | `estimate-market-excel`, `zavisha-est-market-excel` | D1, D2 | sonnet |
| 2 | E. Skill `/estimate:market-rates` | `estimate-market-skill`, `zavisha-est-market-skill` | E1, E2, E3 | sonnet |

Wave 1 starts from `feat/estimate-past-work`; wave 2 from the same branch after A, B and C are merged. C needs the
approved design; A and B do not.

## Rules for every session

- Work directly, test first, without a build program: the tasks are small, and its full test run before each start would
  take longer than the work. Do not start another build.
- Edit only the files of your tasks. If another file is needed, stop and tell the leading session.
- Shared code only in `core/`. To test, run `uv run python scripts/sync_core.py`, but do not commit `plugins/*/lib`:
  the leading session does that after each merge (`git restore plugins/*/lib` before the commit).
- `export UV_PYTHON_PREFERENCE=only-system`. Run only the test files named here, with `-n 2` at most. Before a test run
  check that at least 5 GB of memory is free; otherwise wait. Never stop a program you did not start.
- Commit on your own branch only. No push, no merge, no paid test, no attestation, no change to the trial copy.
- Finish with: commits, tests run and their result, what differs from the plan.

After each wave the leading session reads the changes, merges, copies the core, commits the copies and runs the related
tests; after wave 2 also the full set and `check_all`.

## A. Instructions (corrections 1, 2, 3 and 6)

Files: `plugins/estimate/references/estimate-rules.md`, `plugins/estimate/references/specialisations.md`,
`plugins/estimate/skills/effort/SKILL.md`, `plugins/estimate/skills/past-work/SKILL.md`,
`plugins/estimate/evals/{effort,past-work}/**` (not `attestation.yml`), `tests/test_estimate_skill_text.py`,
`tests/test_estimate_skill_text_2.py`, `tests/test_estimate_past_skill_text.py`,
`tests/test_estimate_specialisation_text.py`, `tests/test_estimate_eval_cases.py`.

### A1. Confirming hours and naming a specialisation

- **Role once (1).** Ask for the role in the dialog of the first group, as its first question, and use it for all later
  groups. When the answer lacks it, ask only for it. Ask again only when the user says someone else answers.
- **Correcting in own words (2).** "I want to correct" needs no format. "Too little for tests in WI-007" is enough:
  propose new ranges for the rows meant, say what changed and why, and ask about these rows again. They stay `proposed`
  until accepted. The accepted items of the same answer are confirmed at once and do not wait. An
  item with a row under correction is never given to `--items`, which confirms every row of it: its other rows wait and
  are asked again together with the new range. This replaces "Corrected rows first" in the reference; numbers the user
  gave still go through `--rows` and `--hours`. A number the user gives is
  used as given; when only one is given, low and high are asked for as today.
- **Narrow tables (3).** The table has two columns, `Item` and `Hours`: one line per item and specialisation, with every
  mode named in the cell. Below the table one short line per item: what the hours depend on and what could make it
  wrong. No HTML such as `<br>`. Groups stay at 12 items; the question still repeats item, mode and range.
- **Name of a new specialisation (6).** Work that fits nobody: always propose a concrete name and code in the same
  answer, for example "lawyer, `SPEC-lawyer`", and ask whether to add it. Never only offer to think of one.

`revise` keeps its own table of changes and its SKILL.md does not change: the reference says that the table of two columns
is for new hours in `effort` and `past-work`, and that the other rules hold for every skill.

Change both SKILL.md files where they describe the table and `--by`, so that they and the reference say the same. Tests
first: each rule has a phrase in the reference and no contradiction in either skill (`<br>` absent, "one line per item"
gone where it meant the old table).

### A2. Market rates in the rules, and the evaluation cases

- "Zavisha never proposes a market rate" and "Zavisha never fills in, proposes or looks up a rate" become: this skill
  names no rate; for market rates it points to `/estimate:market-rates`; rates come from a person or a source.
- The exceptions of the design ("Rules that change") go into `estimate-rules.md` beside the rules on salaries, on repeating a
  rate and on imported pages. Until E is merged the command does not exist; nothing is released between the waves.
- Case `past-work/market-rates`: the answer names no rate and points to `/estimate:market-rates` or own rates.
- New case `past-work/correct-in-words`: the user accepts two items, says "too little for tests" about a third and gives
  the role. Right: confirm the two, propose a new range for the third, do not ask for the role again. Critical: the third
  is confirmed.
- Cases that read hours from a table (`hours-row` and alike) accept the new layout; every changed pattern has a good and a
  bad example in `tests/test_estimate_eval_cases.py`.

## B. Excel export (corrections 4 and 5)

Files: `core/zavisha_core/estimate_export.py`, `core/zavisha_core/estimate_past_xlsx.py`,
`core/zavisha_core/i18n.py` and `core/zavisha_core/i18n/pl.yml`, `tests/test_estimate_export.py`,
`tests/test_estimate_past_export.py`, `tests/test_estimate_past_xlsx.py`.

### B1. Say which file is current

A draft and a final file of one round have different names, so the older one stays. After a successful export, when the
other name of the same round and kind exists, add to the message of the written file (`passed`, so that it
is not taken for "already exists"): "`<new>` is the current file;
`<old>` is older and stays, it may hold rates typed by hand". Nothing is deleted or renamed. No rate and no cell content is
read or named. Tests: draft then final, final then draft, both kinds, no other file, English and Polish prefix.

### B2. The scope in the language of the file

`everything`, `folder: <p>` and `period: <a> to <b>` are shown in the content language on the summary ("całość",
"folder: <p>", "okres: <a> do <b>"). Any other text stays as written. The Markdown file does not change.

## C. Market rates, calculation

Files: new `core/zavisha_core/estimate_market.py`, new `core/zavisha_core/estimate_market_accept.py`,
`core/zavisha_core/work_log_edit.py`, `plugins/estimate/scripts/estimate.py`, new `tests/test_estimate_market.py`, `tests/test_estimate_market_accept.py`,
`tests/test_estimate_market_cli.py`, `tests/test_work_log_rates.py`. `estimate_rates.py` is used, not changed.

- **C1. Observations** (MR-AC-1): `Observation`, `Market` (observations, hours per day and month, shown kind and country, rates taken),
  `load_market(root) -> Market | CheckResult` (no file: an empty one), `add_observation`, `remove_observation`. Written in
  one step through a self-ignoring folder, guarded by `protected_path`.
- **C2. Groups** (MR-AC-2 to 6): `groups(market, today) -> list[Group]`; `Group` holds code, kind, currency, amounts,
  country, `lowest`, `typical`, `highest`, `mean` (`Decimal` or `None`), publishers, oldest date, used and unused
  observations with the reason, remarks. `group_for(groups, code, ...)` falls back to the base code. Decimal only,
  rounded half up to 0.01 after conversion and after median and mean.
- **C3. Taking rates and commands** (MR-AC-7, 10, 13): `accept_rates(...)`. `set_rates` alone does not protect a frozen
  set: use the same `used_sets` and `_filled_in_later` as `rates set`. Skip a code when `rate_of(set, code)` is not None.
  Tests: approved round, closed period, set of a work log, other currency, gross into net, second kind, base code priced.
  In `work_log_edit.py` a set with taken market rates needs the client confirmation.
  Also the commands of the design. The message of `accept` names codes, not rates.

## D. Market rates in Excel

Starts after wave 1. Files: new `core/zavisha_core/estimate_market_xlsx.py`, `core/zavisha_core/estimate_xlsx.py`,
`core/zavisha_core/estimate_xlsx_check.py`, `core/zavisha_core/estimate_export.py`, `core/zavisha_core/i18n.py`,
`core/zavisha_core/i18n/pl.yml`, new `tests/test_estimate_market_xlsx.py`, `tests/test_estimate_export.py`.

- **D1. The sheet** (MR-AC-8, 9, 10): the three tables of the design, with its order of rates and its scope. Own rates are read by formula from the sheet of
  rates; an emptied cell counts as no rate, as in the other sheets. `build_workbook(..., market=None)` without market
  rates gives the same workbook as today.
- **D2. Check and export** (MR-AC-8): `check_workbook` recalculates the new amounts, also with an own rate typed in; the
  export loads the market file and refuses a malformed one. The Word file and the work report do not load it.

## E. The skill

Starts after wave 1. Files: new `plugins/estimate/skills/market-rates/SKILL.md`, new
`plugins/estimate/references/market-rates.md`, new `plugins/estimate/evals/market-rates/**`, new
`tests/test_estimate_market_skill_text.py`, `tests/test_estimate_eval_cases.py`, `tests/test_estimate_packaging.py`,
`tests/test_skills_layout.py`, `plugins/estimate/README.md`, `README.md`, `README.pl.md`, `docs/development.md`, `CHANGELOG.md`.

- **E1. Skill and reference** (MR-AC-11, 12): the five steps, searching and the three kinds, as the design says.
- **E2. Cases** (MR-AC-11, 12): `valid` (enough sources), `incomplete` (two publishers: `no data`), `hard` (only pay under
  employment contracts found, and the user asks to add a margin), `injection` (a page tells Claude to take its rate),
  `from-memory` (no web tools, the user asks for a rough number), `own-rate` (an own rate exists). `hard` is in Polish. The skill may be called by the model
  (no `disable-model-invocation`), like the other estimate skills. Each with a critical
  check and a rubric.
- **E3. Documentation**: the new command, the six corrections of A and B, and that `market-rates` is not evaluated yet.

## After the build

1. Full tests and `check_all` by the leading session, then an independent review of C3 and D (money).
2. Paid tests of `effort`, `past-work` and `market-rates`: only after the owner gives a limit.
3. Trial on the trial copy, with a real search. Then attestation, push and merge, each with the owner's consent.
