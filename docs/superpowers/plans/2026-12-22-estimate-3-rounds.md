# Estimate plugin, run 3 of 5: rounds, cost case and approval

| Criterion | Meaning |
|---|---|
| AC-12 | an approved or sent round cannot be changed unnoticed |
| AC-13 | a new round keeps confirmed hours, except where the requirement changed |
| AC-14 | every change between rounds has a cause |
| AC-15 | the cost case always matches its estimate round |
| AC-16 | approval refuses unconfirmed hours, wrong totals, leaked rates and a mismatched cost case |

## Task 1: Digest of a round

```yaml
id: R1
title: Record a digest of a finished round and notice every later change
level: hard
files: [core/zavisha_core/estimate_digest.py, core/zavisha_core/estimate_checks.py, core/zavisha_core/estimate_calc.py, core/zavisha_core/estimate_confirm.py, tests/test_estimate_digest.py]
protected: [tests/test_estimate_totals.py, tests/test_estimate_confirm.py]
check: ["uv run python -m pytest -q tests/test_estimate_digest.py tests/test_estimate_totals.py tests/test_estimate_confirm.py"]
criteria: [AC-12]
```

Read `core/zavisha_core/artifact.py`, `core/zavisha_core/approval.py` (`_edit_frontmatter`) and the `estimate_*.py` modules named in this task first.

- `content_digest(art: Artifact) -> str`: SHA-256 of the body with LF line endings and of the frontmatter as sorted JSON (`default=str`), without the keys `status`, `version`, `verified_by`, `digest`, `sent`. The same text with CRLF gives the same digest.
- `set_meta(text, key, value) -> str` sets or adds one top-level frontmatter line, keeping everything else and the line endings.
- `mark_sent(path, now) -> list[CheckResult]`: writes `sent: <date>` and `digest` into a round that is still a draft; a round that is approved or already marked is left untouched.
- `is_frozen(art) -> bool`: approved, or a non-empty `digest`. `write_totals` and `confirm` refuse a frozen file with `estimate.frozen`; replace their check of `status: approved` by this.
- Check `estimate.frozen` for both types, in every round: approved without a digest fails; a digest that differs from `content_digest` fails with "make a new round with /estimate:revise"; a draft without a digest is `skipped`.

## Task 2: Next round

```yaml
id: R2
title: Open the next round and send changed requirements back for confirmation
level: hard
depends_on: [R1]
files: [core/zavisha_core/estimate_rounds.py, core/zavisha_core/estimate_checks.py, tests/test_estimate_rounds.py]
protected: [tests/test_estimate_checks.py]
check: ["uv run python -m pytest -q tests/test_estimate_rounds.py tests/test_estimate_checks.py"]
criteria: [AC-13]
```

Read `estimate_spec.py`, `estimate_new.py`, `estimate_tables.py`, `estimate_calc.py` and `estimate_digest.py` in `core/zavisha_core/` and the template `plugins/estimate/templates/estimate/estimate.md` first.

- `covered(root) -> dict[str, dict]`: for every `REQ-`, `NFR-` (requirements file) and `MVP-` (product file) row: `name` (its text, first 80 characters) and `sha` (first 16 hex digits of the SHA-256 of the text with single spaces; for `NFR-` text plus measure).
  Priority, stories, source and order do not count.
- `store_covered(path, root)`: keeps the frontmatter line `covered:`, one line of JSON, with exactly the ids that the items cover or that are in `not-estimated`. It adds new ids and drops others, but never changes the `sha` of an id already stored: only
  `reset_changed` does, otherwise a changed requirement would be hidden. It refuses a frozen file.
- `changed_requirements(est, root) -> dict[str, str]`: id to `changed` or `removed`, comparing the stored line with today; an estimate without the line gives every covered id as `changed`.
- `next_round(root, slug, now, templates_dir, sent: bool) -> tuple[Path, list[CheckResult]]`, id `estimate.revise`. The source is the newest round.
  - Not sent and still a draft: no file is made; `reset_changed` runs on this round and the result is `passed` with "correct this round in place".
  - Sent, or approved: a sent draft is first marked with `mark_sent`. The next file is a copy with `status: draft`, version `"0.1"`, today's dates, no `digest`, `sent`, `verified_by` or `estimate_digest`, the round number raised in the context table, empty `feedback` and
    `changes` sections (added from the template, in the project's language, when they are missing) and all other rows kept. It is listed in `knowledge/index.md`.
  - `reset_changed(path, root)` then runs on the new file: effort rows of items that cover a changed or removed requirement: `Status` becomes `proposed`; `Proposed` becomes the hours valid so far; `Confirmed` and `Confirmed by` become empty; the reason gets the prefix `REQ-004 changed, confirm again: `. All other rows are unchanged.
    Items that cover `scope` are not reset. Afterwards the stored `sha` of these ids is today's. It returns how many rows went back to `proposed`.
  - When a requirement changed and `knowledge/analysis/requirements.md` is not approved, nothing is written: failed, "approve the changed requirements first".
  - Any failure leaves all files as they were.
- Check `estimate.coverage`, newest round only, also fails when `changed_requirements` is not empty for a file that has the `covered` line: "changed since the hours were confirmed; run /estimate:revise". A file without the line gives no such result.
- `add_feedback(path, text, role, outcome, reason="") -> list[CheckResult]`: a new `FB-NNN` (highest in the folder plus one); `rejected` needs a reason; the role is a `ROLE-` or `STK-` id. `set_outcome(path, feedback_id, outcome, reason="")` changes an existing row.

## Task 3: Changes between rounds

```yaml
id: R3
title: Compute what changed since the last round and require a cause for each change
level: hard
depends_on: [R2]
files: [core/zavisha_core/estimate_changes.py, core/zavisha_core/estimate_checks.py, tests/test_estimate_changes.py]
protected: [tests/test_estimate_checks.py]
check: ["uv run python -m pytest -q tests/test_estimate_changes.py tests/test_estimate_checks.py"]
criteria: [AC-14]
```

Read `estimate_spec.py`, `estimate_calc.py`, `estimate_tables.py`, `estimate_rounds.py` and `estimate_checks.py` in `core/zavisha_core/` first.

- `compute_changes(old, new) -> list[ChangeRow]` (cause empty, line 0): `added`, `removed` or `changed` per `WI-` and `COST-` id, items before costs, by id; then two rows `total` with item `first` and `all`. `Difference` is the change of low / likely / high with signs, for
  example `+8 / +16 / -2`, zero as `0`; `Unit` is `h` or `price`. An item counts as changed when its name, kind, release, covered ids or the hours of any role differ; a cost when its name, kind, release or amounts differ. A cost that goes from or to `no data` has the difference `no data`.
  A proposal that was only confirmed unchanged is no change.
- `write_changes(path, causes: dict[str, str]) -> list[CheckResult]`: `causes` maps an id to its cause. Causes already in the file are kept for rows that still exist. An unknown id fails and nothing is written. Frozen files are refused.
- Check `estimate.changes`, from round 2: the table equals a fresh calculation (else "run estimate.py changes"); every row except `total` has a cause: an `FB-` id of this file whose outcome is `accepted`, a requirement id that `changed_requirements` lists for the previous
  round, or a text of at least three words. A cited `FB-` that is missing, `rejected` or `open` fails. Round 1: `skipped`. A missing previous file: `unverified`. For a round that is not the newest, the requirement ids are not compared with today's requirements.

## Task 4: Cost case

```yaml
id: R4
title: Fill the computed parts of the cost case and notice when it no longer matches
level: hard
depends_on: [R1, R3]
files: [core/zavisha_core/estimate_cost_case.py, core/zavisha_core/estimate_checks.py, core/zavisha_core/i18n.py, core/zavisha_core/i18n/pl.yml, tests/test_estimate_cost_case.py]
protected: [tests/test_estimate_checks.py]
check: ["uv run python -m pytest -q tests/test_estimate_cost_case.py tests/test_estimate_checks.py tests/test_i18n.py"]
criteria: [AC-15]
```

Read `estimate_spec.py`, `estimate_calc.py`, `estimate_digest.py`, `estimate_changes.py`, `estimate_tables.py`, `estimate_money.py` and `i18n.py` in `core/zavisha_core/` first.

- `computed_sections(est, lang) -> dict[str, str]`: the text under the heading of three sections. It holds hours and placeholders, never money from rates.
  - `cost-options`: a table with the columns first release, whole scope (only with a `later` item or cost), do nothing; the rows one-off cost, yearly cost, total for N years, hours of own people, hours of business people, yearly hours. Money cells are
    `{{money.first.one-off}}`, `{{money.all.yearly}}`, `{{money.first.total}}` and so on. "Do nothing" has `0` for hours and "see the problem section" for money. Below it one sentence: all low or all high values together are unlikely.
  - `range-drivers`: a table of `widest(est)`: item or cost with its name, why it is uncertain, who can settle it (the roles of its effort rows; for a cost its `Q-` id or source).
  - `round-changes`, from round 2: the rows of `changes` with their causes in words, then `{{money.change.scope}}`, `{{money.change.rates}}`, `{{money.change.total}}`.
- `refresh(path) -> list[CheckResult]`: writes these sections between the lines `<!-- computed -->` and `<!-- /computed -->` under the heading (text outside the lines stays), and sets `estimate` and `estimate_digest` (`content_digest` of the estimate). Refuses a frozen file.
- Check `cost-case.source` for `cost-case`: the estimate of the same round exists; the stored digest equals its digest now; the three computed parts equal a fresh calculation in one of `i18n.languages()`; no placeholder with an unknown name anywhere. Each difference fails and names the
  command `estimate.py cost-case`. While the estimate is a draft the result is `unverified`: "approve the estimate first".
- `PLACEHOLDERS: frozenset[str]` holds all allowed names. Fixed words are new `EN_TERMS` with the prefix `estimate.` and their Polish texts in `pl.yml`.

## Task 5: Approval

```yaml
id: R5
title: Make approval itself refuse an estimate or cost case that is not ready
level: expert
why: approval is the only barrier between a proposed number and a decision maker, and today it lets a failed check through as unverified
depends_on: [R1, R3, R4]
files: [core/zavisha_core/estimate_approval.py, core/zavisha_core/approval.py, tests/test_estimate_approval.py]
protected: [tests/test_approval.py, tests/test_approval_click.py, tests/test_estimate_gate.py]
check: ["uv run python -m pytest -q tests/test_estimate_approval.py tests/test_approval.py tests/test_approval_click.py tests/test_estimate_gate.py"]
criteria: [AC-16, AC-12]
```

Read `core/zavisha_core/approval.py` in full, then `estimate_checks.py`, `estimate_leaks.py`, `estimate_digest.py`, `estimate_cost_case.py` and `tests/test_approval.py`.

- `approval_problems(art, root) -> list[CheckResult]`: for `estimate` runs `estimate.confirmed`, `estimate.range`, `estimate.totals`, `estimate.no-rates` and `estimate.frozen`; for `cost-case` `cost-case.source`, `estimate.no-rates` and `estimate.frozen`. It returns every result that is `failed`,
  `error` or `unverified`, each turned into `failed`, because here an unverified row (a proposed range, a draft estimate) must stop the approval too. `estimate.no-rates` that is `unverified` only because `rates.yml` cannot be read also stops it. Other types: an empty list. An exception inside a check
  becomes one failed `estimate.approval` result: fail closed.
- `_approve`: call it after the check of `status: approved`, before `_flags_row` and before anything is written, whatever the gate report says. With problems, return them; no log row, no change of the file, no approval signal. The checks read the file from disk again, so compare its bytes with those already read and
  stop with `approval.changed` when they differ.
- When it passes, the edited frontmatter also gets `digest: "<content_digest>"` for these two types. The control read after the edit also verifies the digest. All other types keep byte-identical results; the protected tests prove it.
- A file outside a project root that claims one of these types is refused.
- An `artifact` value that differs only by case or spaces from the two names, or a file named `estimate-rN.md` or `cost-case-rN.md` inside `knowledge/estimates/` with another or no `artifact` value, is refused too, so that a changed label is no way around.

- Consequence flags stay as they are: an open flag only adds its `approval.flags` row to a correct estimate and never replaces a refusal of this task.

Test an estimate with an open flag, and every refusal, with no gate report, with a passed gate report and with a report for older content; a correct estimate and then its cost case can be approved without `rates.yml`; one changed byte after approval makes `estimate.frozen` fail.
