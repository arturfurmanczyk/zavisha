# Estimate plugin, run 2 of 5: calculation and rates

| Criterion | Meaning |
|---|---|
| AC-7 | hour totals are computed by the program and a hand edit is noticed |
| AC-8 | only the script turns a proposal into a confirmed range |
| AC-9 | rates are kept per role in a file git ignores, or not written at all |
| AC-10 | money is computed with ranges; unknown values give "at least", never a clean sum |
| AC-11 | rates and amounts computed from them are found in the knowledge base |

## Task 1: Hour totals

```yaml
id: C1
title: Compute the hour totals, write them into the file and check them
level: hard
files: [core/zavisha_core/estimate_calc.py, core/zavisha_core/estimate_tables.py, core/zavisha_core/estimate_checks.py, tests/test_estimate_totals.py]
protected: [tests/test_estimate_checks.py]
check: ["uv run python -m pytest -q tests/test_estimate_totals.py tests/test_estimate_checks.py"]
criteria: [AC-7]
```

Read `core/zavisha_core/estimate_spec.py`, `core/zavisha_core/estimate_checks.py`, `core/zavisha_core/diagram_table_write.py` and `core/zavisha_core/chain.py` (`_atomic_write`, `_cell`) first.

`estimate_calc.py`:

- `hour_totals(est) -> list[tuple[str, str, Range]]`: for each scope `first`, `later`, `all`, three rows: `own` (kinds other than `business-time` and `maintenance`), `business`
  (`business-time`) and `yearly` (`maintenance`, hours per year). Nine rows, always, in this order; zero ranges are written as `0 / 0 / 0` values.
  Low, likely and high are summed separately from `Effort.hours()`. A row whose hours are None raises `ValueError` naming role and item.
- `widest(est, count=5) -> list[tuple[str, str]]`: `(id, reason)` of the items and costs that drive the range. First every cost with `no data`, by id. Then items and costs by
  share: `(high - low)` divided by the sum of all likely values of the same unit (hours of all items, or prices of all known costs); largest first, equal shares by id; a zero
  sum gives share 0; share 0 is left out. The reason of an item is the reason of its effort row with the largest spread; of a cost, its source. No rate is used, so everybody gets the same list.

`estimate_tables.py`:

- `replace_rows(text, section, rows: list[dict[str, str]]) -> str` replaces all body rows of the first table of a section; `edit_row(text, section, line, values: dict[str, str]) -> str`
  changes named cells of one row, where `line` is the 1-based line number in the file. Everything else, also CRLF line endings, stays byte-identical. Cells are escaped (`|`, line breaks).
  A missing section, table or column raises `ValueError`.
- `write_text(path, text)`: atomic replace in the same folder, UTF-8, line endings as given.

`write_totals(path) -> list[CheckResult]` in `estimate_calc.py` puts the nine rows into `totals`. It refuses a file with `status: approved` (`estimate.frozen`, failed).

Check `estimate.totals`: the table equals `hour_totals` cell by cell as numbers; a difference fails naming scope and hours and says to run `estimate.py totals`. Hours that cannot be read make this
check `skipped`, because `estimate.range` already fails.

## Task 2: Confirm hours

```yaml
id: C2
title: Write a person's confirmation of hours, unchanged or corrected
level: hard
depends_on: [C1]
files: [core/zavisha_core/estimate_confirm.py, tests/test_estimate_confirm.py]
check: ["uv run python -m pytest -q tests/test_estimate_confirm.py"]
criteria: [AC-8]
```

Read `core/zavisha_core/estimate_spec.py`, `estimate_tables.py` and `estimate_calc.py` in the same folder first.

`confirm(path, rows: list[tuple[str, str]], by: str, hours: str | None = None) -> list[CheckResult]`; a row is `(role id, work item id)`.

- `hours=None` means accepted as proposed: `Confirmed` gets the text of `Proposed`. With `hours` exactly one row must be given and the text must be an ordered range.
- `Status` becomes `confirmed`, `Confirmed by` becomes `by`. `Proposed` and `Reason` never change, so a later reader sees how good the proposal was. A row already confirmed may be confirmed again; the new
  answer replaces the old one.
- All or nothing: an unknown row, a repeated row, an empty list, a `by` that is not one `ROLE-` or `STK-` id defined in `knowledge/`, a bad range, or a file with `status: approved` writes nothing and returns `estimate.confirm` failed for
  each problem.
- After writing, the totals are written again. The `passed` message says how many rows were accepted as proposed, how many corrected and how many are still proposed.
- There is no way to confirm everything at once: a call that names more than 12 rows fails with "confirm in groups the person has seen".

## Task 3: Rates

```yaml
id: C3
title: Keep hourly costs per role in a file that git must ignore
level: expert
why: a mistake here puts salaries or rates into the git history, which cannot be undone once pushed
files: [core/zavisha_core/estimate_rates.py, tests/test_estimate_rates.py]
check: ["uv run python -m pytest -q tests/test_estimate_rates.py"]
criteria: [AC-9]
```

Read `core/zavisha_core/spec_engine.py` (`run_bounded`), `core/zavisha_core/gates.py` (`_git`) and `core/zavisha_core/chain.py` (`_atomic_write`) first.

File `.zavisha/estimate/rates.yml`: a mapping `sets`, and under each set name (`^[a-z0-9][a-z0-9-]{0,39}$`) the keys `date` (ISO), `currency` (three capital letters), `amounts` (`net` or `gross`) and
`rates`: `{ROLE-001: "150", ROLE-002: no data}`.

- `protected_path(root, rel, run=run_bounded) -> CheckResult`, id `estimate.git-ignored`: `passed` only when git runs, the project is in a repository, no file at or under `rel` is tracked (`git ls-files`), and
  `git check-ignore -q` accepts a file under it. Every other outcome, also git missing, a timeout or no repository, is `failed` with the reason and the advice to run `/zavisha:upgrade`. Fail closed. A path that leaves the
  project through `..` or a link fails too.
- `load_rates(root) -> dict[str, RateSet] | CheckResult`: `RateSet(name, date, currency, amounts, rates: dict[str, Decimal | None])`, None for `no data`. No file gives an empty dict. A malformed file, a duplicate key, a key that is not a `ROLE-` or `STK-` id,
  a negative or zero rate or a rate that is a YAML float with an exponent gives an `estimate.rates` error that names the set and the role, never the value. `RateSet.__repr__` hides the rates.
- `set_rates(root, set_name, values: dict[str, str], now, currency=None, amounts=None, used_sets=frozenset(), run=run_bounded) -> list[CheckResult]`: calls `protected_path` for `.zavisha/estimate/rates.yml` before anything is written, also before the folder is made. A new
  set needs a currency. Changing a rate, currency or amounts of a set in `used_sets` (sets of approved or sent rounds) fails with "make a new set"; adding a missing role or replacing `no data` is allowed. Comments in the file may be lost; other sets keep
  their values. The result names roles and the set only.
- `rates_digest(rate_set) -> str` is not part of this task and must not be added: a digest of few numbers can be guessed.

Tests use real temporary git repositories: ignored; not ignored; ignored but already tracked; no repository; a `run` that raises `FileNotFoundError` or `TimeoutExpired`; a linked folder (skip when links cannot be made).
Prove that a rate never appears in any returned message, `repr` or exception.

## Task 4: Money

```yaml
id: C4
title: Compute money for the options and split a change into scope and rates
level: hard
depends_on: [C1, C3]
files: [core/zavisha_core/estimate_money.py, tests/test_estimate_money.py]
check: ["uv run python -m pytest -q tests/test_estimate_money.py"]
criteria: [AC-10]
```

Read `core/zavisha_core/estimate_spec.py`, `estimate_calc.py` and `estimate_rates.py` in the same folder first.

- `@dataclass(frozen=True) class Amount(value: Range, missing: tuple[str, ...])`: `missing` holds the role and cost ids without a value, sorted, no repeats; `+` adds values and joins `missing`; `complete` is `not missing`.
- `labour(est, rates: RateSet | None, scope, yearly: bool) -> Amount`: hours times the rate of the role; a role without a rate adds nothing and goes to `missing`; with `rates=None` every role is missing. `yearly` takes only `maintenance`, otherwise everything
  else, `business-time` included. A role whose hours are all zero is not missing.
- `other_costs(est, scope, yearly) -> Amount` in the same way for the cost table.
- `options(est, rates) -> dict[str, dict[str, Amount]]`: keys `first` and, only when an item or a cost has release `later`, `all`; each with `one-off`, `yearly` and `total`, where `total` is one-off plus yearly times `est.running_years`. No discounting.
  Scope `all` is `first` plus `later`.
- `round_change(old, old_rates, new, new_rates) -> dict[str, Amount]`: `scope` is the new estimate minus the old one, both at the old rates; `rates` is the new estimate at the new rates minus the new estimate at the old rates; `total` is their sum; all for the
  `total` value of scope `all`. Values may be negative here. A role that has no old rate goes to `missing` of `scope` and `rates`.
- `amount_text(amount, currency, lang, at_least, without) -> str`: low, likely and high rounded half up to whole units, thousands separated by a no-break space; with missing values `<at_least> <text>, <without>: ROLE-002, COST-001`; when nothing
  is known at all, `no data` or `brak danych`. `at_least` and `without` are words the caller passes.
- A rate set whose currency or net/gross differs from the estimate's context raises `ValueError` without values.

Work one example by hand in a comment and assert its exact numbers, with fractions of an hour and of a rate.

## Task 5: Find rates in the knowledge base

```yaml
id: C5
title: Refuse files under knowledge that show a rate or an amount computed from rates
level: expert
why: a missed leak looks like a passed check, and the amounts would stay in the shared repository for good
depends_on: [C1, C3, C4]
files: [core/zavisha_core/estimate_leaks.py, core/zavisha_core/estimate_checks.py, tests/test_estimate_leaks.py]
protected: [tests/test_estimate_checks.py, tests/test_estimate_totals.py]
check: ["uv run python -m pytest -q tests/test_estimate_leaks.py tests/test_estimate_checks.py tests/test_estimate_totals.py"]
criteria: [AC-11]
```

Read the modules `estimate_spec.py`, `estimate_rates.py`, `estimate_money.py`, `estimate_checks.py` and `knowledge_checks.py` in `core/zavisha_core/` first.

`check_no_rates(art, root) -> list[CheckResult]`, id `estimate.no-rates`, for both types, added to `check_estimate_artifact`. The whole text counts, also frontmatter, code blocks and comments. Messages name file and line, never the number.

Without `rates.yml` (a colleague must be able to approve):

1. A money value is a number next to a currency: the context currency, `PLN`, `EUR`, `USD`, `GBP`, `CHF`, `CZK`, `zł`, `€`, `$`, `£`, before or after it, with thousands separators, decimal parts, `k`, `tys.`, `mln`, `m`. It passes only when the same number stands in a cost row
   (`Low`, `Likely`, `High`) of the estimate of the same round, or in a file under `knowledge/analysis/problems/`. Any other money value fails.
2. A price per time (`/h`, `per hour`, `hourly`, `/ godz`, `za godzinę`, `per day`, `/ MD`, `za dzień`, `stawka`, `rate` followed by a number) always fails. "Rate set" with a name is allowed.
3. A table with a column named `Rate`, `Stawka`, `Salary`, `Wynagrodzenie` or `Hourly cost` fails.

With a readable `rates.yml` also:

4. Every known rate and every amount of `options` and `round_change` (low, likely, high; exact and rounded to whole units, tens, hundreds and thousands) is searched for in this file, with and without separators, also without a currency.
   Whole numbers below 1000 without a currency are not reported, because they are usually hours; neither are numbers that equal a cost row or a total of hours.
5. The other Markdown files under `knowledge/` are searched for the same values next to a currency or a price per time; a hit is reported at that file.
6. An unreadable `rates.yml` gives `unverified` and the checks 1 to 3 still run.

Placeholders such as `{{money.first.total}}` pass. Test at least: each currency form, a leak in frontmatter, in a comment and in a code block, a problem-frame quote that passes, a cost price that passes, a rate in `assumptions.md`, and hours that equal a rate.

## Task 6: Ignored folders

```yaml
id: C6
title: Add the folders with rates and exported files to the ignored paths of a project
level: medium
files: [plugins/zavisha/templates/project/gitignore-block.txt, tests/test_estimate_ignored.py]
protected: [tests/test_scaffold.py, tests/test_upgrade.py]
check: ["uv run python -m pytest -q tests/test_estimate_ignored.py tests/test_scaffold.py tests/test_upgrade.py"]
criteria: [AC-9]
```

Add the lines `.zavisha/estimate/` and `exports/estimates/` at the end of the block. Tests: `plan_init` (see `tests/test_scaffold.py`) puts both into a new `.gitignore`; a project whose block is the old one gets an update with only these two lines added and its own
lines outside the block kept; in a real temporary git repository `git check-ignore -q` accepts `.zavisha/estimate/rates.yml` and `exports/estimates/shop/estimate-r1.xlsx`.
