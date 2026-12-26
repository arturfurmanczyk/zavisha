# Estimate: past work, run 1 of 3: specialisations

| Criterion | Meaning |
|---|---|
| AC-25 | a fixed list of specialisations with English and Polish names and one shared id pattern |
| AC-26 | a project adds its own specialisations in the config, by a command that keeps the rest of the file |
| AC-27 | specialisation codes hold rates, and no rate written with such a code gets past the check |
| AC-28 | a specialisation is allowed wherever a role id is; an unknown one fails |
| AC-29 | a changed choice sets only the affected rows back to proposed |

## Task 1: Catalog, own specialisations and the config

```yaml
id: SP1
title: Add the catalog of specialisations, the shared id pattern and the own specialisations of a project
level: hard
files: [core/zavisha_core/estimate_people.py, core/zavisha_core/config.py, core/zavisha_core/config_schema.json, tests/test_estimate_people.py]
protected: [tests/test_config.py]
check: ["uv run python -m pytest -q tests/test_estimate_people.py tests/test_config.py"]
criteria: [AC-25, AC-26]
```

Read `docs/superpowers/plans/2026-12-24-estimate-0-conventions.md`, `core/zavisha_core/config.py` (how
`legal.extra_areas` is defined and checked) and `core/zavisha_core/diagram_pictures.py` (`_edit`, `_set_key`: how one
key of the config is written without touching the rest) first.

New module `estimate_people.py`. At the top it imports only the standard library, `yaml` and `results`; it imports
`load_config` / `validate_config` inside functions, because `config.py` imports this module.

```python
CATALOG: tuple[tuple[str, str, str], ...]   # (code, English name, Polish name), in this order
SPEC_ID = r"SPEC-[a-z][a-z0-9-]{0,34}"      # the whole id has at most 40 characters
PERSON_ID = rf"(?:(?:ROLE|STK)-[0-9]+|{SPEC_ID})"
PERSON_ID_RE = re.compile(PERSON_ID)         # used with fullmatch
def specialisations(root: Path | None, lang: str = "en") -> dict[str, str]
def is_known(ident: str, root: Path | None) -> bool
def display_name(ident: str, root: Path | None, lang: str) -> str
def add_specialisation(root: Path, code: str, name: str) -> list[CheckResult]
```

Catalog (code: English / Polish): `SPEC-analyst`: analyst / analityk; `SPEC-product-manager`: product manager / product
manager; `SPEC-architect`: architect / architekt; `SPEC-developer`: developer / programista; `SPEC-developer-ai`:
developer with Claude Code / programista z Claude Code; `SPEC-designer`: UX/UI designer / projektant UX/UI;
`SPEC-tester`: tester / tester; `SPEC-devops`: administrator / DevOps, the same in both; `SPEC-project-manager`: project
manager / kierownik projektu.

- `specialisations`: code -> name, the catalog first, then the project's own in config order. `lang == "pl"` gives the
  Polish catalog name, every other language the English one. An own specialisation has one name for every language.
  `root=None`, no config, or a config that cannot be loaded (`ConfigError`, `OSError`, `UnicodeDecodeError`) gives the
  catalog only.
- `is_known`: True for a `ROLE-` or `STK-` id of the right form (whether `knowledge/` defines it is checked elsewhere, as
  today) and for a `SPEC-` code that `specialisations(root)` holds. Everything else is False, never an exception.
- `display_name`: the name of a known specialisation; otherwise `ident` unchanged.

Config: a new top-level block `estimate: {extra_specialisations: [{id, name}]}`, no other keys on any level. Schema:
`id` pattern `^SPEC-[a-z][a-z0-9-]{0,34}$`, `name` a string of 1 to 60 characters with pattern `^[^|\u0000-\u001f]+$`;
both required. In `_validate`, as for `legal.extra_areas`, an id that is in the catalog or repeated raises `ConfigError`
naming `estimate.extra_specialisations.<n>.id`. `WorkshopConfig.estimate_extra_specialisations: list[dict]`, filled by
`load_config`, empty by default.

`add_specialisation` (check id `estimate.specialisations`) writes `.zavisha/config.yml` by a minimal text insert, so that
comments, order, a BOM and CRLF stay. The item is two lines, `- id: SPEC-x` and `name: <name as a JSON string,
ensure_ascii=False>`. Cases: no top-level `estimate:` key: append the whole block at the end; a block `estimate:` without
`extra_specialisations`: insert the key and the item as its first child; an `extra_specialisations:` block list: append
the item after its last line, with the indentation of the existing items. Anything else (flow style such as `[]`, a
quoted or repeated key) is `failed` with "add it by hand under estimate.extra_specialisations", nothing written. Before
writing, parse the new text and require that it equals the old data plus exactly this item and passes `validate_config`;
write atomically (`chain._atomic_write`). `failed`, nothing written: no config file (advise `/zavisha:init`), a code or
name that breaks the rules above, a code that already exists. `passed` message: "added SPEC-x".

Tests: the catalog and both languages; the pattern (40 and 41 characters, capitals, `SPEC-1`); own codes; each config
error; every insert case with comments and CRLF, compared byte for byte.

## Task 2: Rates and the leak search know specialisation codes

```yaml
id: SP2
title: Accept specialisation codes in the rates file and find rates written beside such a code
level: expert
why: a rate the search misses stays in the shared repository for good, and a wrong change still looks like a passed check
depends_on: [SP1]
files: [core/zavisha_core/estimate_rates.py, core/zavisha_core/estimate_leaks.py, tests/test_estimate_rate_codes.py]
protected: [tests/test_estimate_rates.py, tests/test_estimate_leaks.py]
check: ["uv run python -m pytest -q tests/test_estimate_rate_codes.py tests/test_estimate_rates.py tests/test_estimate_leaks.py"]
criteria: [AC-27]
```

Read `docs/superpowers/plans/2026-12-24-estimate-0-conventions.md`, `estimate_rates.py`, `estimate_leaks.py` and
`estimate_people.py` in `core/zavisha_core/` first.

`estimate_people.py` gives `SPEC_ID`, `PERSON_ID_RE` and `is_known(ident, root) -> bool` (True for a `ROLE-`/`STK-` id of
the right form and for a specialisation of the catalog or of the project's config).

`estimate_rates.py`: replace `_ROLE_RE` with `is_known(key, root)`, both when the file is read (`_parse` gets `root`) and
in `set_rates`. The two messages become "a key must be a ROLE- or STK- id or a known specialisation code" and "the key of
entry N must be a ROLE- or STK- id or a known specialisation code". A `SPEC-` key that is not known is an
`estimate.rates` error like any other wrong key: the message never repeats it, because it may be a rate typed in the
wrong place.

`estimate_leaks.py`: today ids are masked (`_ID_OR_DATE_RE`) so that `rate ROLE-001: 150` is found. Without the same for
specialisations `rate SPEC-developer-ai: 150` is not found. Mask also `SPEC-[a-z][a-z0-9]*(?:-[a-z][a-z0-9]*)*`, case
sensitive, not preceded by a letter, with the same `#` replacement; a part that starts with a digit is not swallowed, so
that no number is hidden. Change nothing else in the patterns.

Tests (AC-27): load and set rates with a catalog code and an own code; an unknown code and `SPEC-150` fail and appear in
no message, `repr` or exception; without a rates file, a `knowledge/` estimate with `rate SPEC-developer: 150`,
`stawka SPEC-analyst 150`, `| SPEC-developer-ai | 150 PLN |`, `SPEC-tester: 150/h` and a table with a `Rate` column fails
each time; a row `| SPEC-developer | WI-001 | 8 / 16 / 30 | ... |` of hours passes; with a rates file keyed by codes, the
rate and an amount computed from it are found, also in another file under `knowledge/`.

## Task 3: Specialisations wherever a role id is taken

```yaml
id: SP3
title: Accept specialisation codes in checks, confirmation, feedback and the command line, and add the commands for the list
level: hard
depends_on: [SP2]
files: [core/zavisha_core/estimate_checks.py, core/zavisha_core/estimate_confirm.py, core/zavisha_core/estimate_rounds.py, plugins/estimate/scripts/estimate.py, tests/test_estimate_codes.py]
protected: [tests/test_estimate_checks.py, tests/test_estimate_confirm.py, tests/test_estimate_rounds.py, tests/test_estimate_cli.py, tests/test_estimate_people.py]
check: ["uv run python -m pytest -q tests/test_estimate_codes.py tests/test_estimate_checks.py tests/test_estimate_confirm.py tests/test_estimate_rounds.py tests/test_estimate_cli.py tests/test_estimate_people.py"]
criteria: [AC-28]
```

Read `docs/superpowers/plans/2026-12-24-estimate-0-conventions.md`, the listed files and `estimate_people.py` first. It
gives `PERSON_ID_RE`, `is_known(ident, root)`, `specialisations(root, lang) -> {code: name}` and
`add_specialisation(root, code, name) -> list[CheckResult]`.

Remove every private `(?:ROLE|STK)-...` pattern of these four files and use the shared ones.

- `estimate_checks.py`: `Role` and `Confirmed by` pass when `is_known(value, root)`. `_check_confirmed` already gets
  `root`. Messages: "Role must be a ROLE- or STK- id or a known specialisation code", "Confirmed by must be exactly one
  ROLE- or STK- id or a known specialisation code".
- `estimate_confirm.py` (the project root is `path.resolve().parents[3]`): `by` is valid when it is a known `SPEC-` code,
  or a `ROLE-`/`STK-` id defined in `knowledge/` as today; message "'<by>' is not a specialisation code, or a ROLE- or
  STK- id defined in knowledge/". A named row whose role is not known fails too.
- `estimate_rounds.add_feedback`: the role passes with `is_known` (root `path.parents[3]`); keep the words "the role must
  be a ROLE- or STK- id" in the message and add "or a specialisation code".
- `estimate.py`: `--by`, `--rows`, `rates set` values and the filter of `rates status` accept specialisation codes (help
  texts and messages say "ROLE-, STK- or SPEC-"). New commands, with `--root` like the others:
  `specialisations list [--lang xx]` (one `passed` result `estimate.specialisations` per code:
  "SPEC-analyst: <name> (built-in)" or "(project)"; default language `project_language(root)`) and
  `specialisations add --code SPEC-x --name "<name>"` (returns `add_specialisation`). Use a sub-parser group as `rates`
  does.

Tests (AC-28): an estimate whose effort rows and `Confirmed by` use catalog and own codes passes all checks without
`knowledge/domain.md` defining them; an unknown code fails the check and `confirm`; `confirm --by SPEC-developer` through
the command line; `rates set SPEC-developer=<rate>` and `rates status`; both new commands.

## Task 4: Change the choice after confirmation

```yaml
id: SP4
title: Add, replace and remove a specialisation on named work items
level: hard
depends_on: [SP3]
files: [core/zavisha_core/estimate_effort_edit.py, plugins/estimate/scripts/estimate.py, tests/test_estimate_effort_edit.py]
protected: [tests/test_estimate_cli.py, tests/test_estimate_codes.py]
check: ["uv run python -m pytest -q tests/test_estimate_effort_edit.py tests/test_estimate_cli.py tests/test_estimate_codes.py"]
criteria: [AC-29]
```

Read `docs/superpowers/plans/2026-12-24-estimate-0-conventions.md`, `estimate_spec.py`, `estimate_tables.py`,
`estimate_confirm.py` (the pattern "all or nothing, then totals"), `estimate_calc.py` (`write_totals`),
`estimate_digest.py` (`is_frozen`), `diagram_table_write.py` (`_locate`, `_row_text`) and
`plugins/estimate/scripts/estimate.py` first. `estimate_people.is_known(ident, root)` says whether an id is valid.

New module `estimate_effort_edit.py`, check id `estimate.effort`:

```python
def set_hours(path, item: str, role: str, proposed: str, reason: str) -> list[CheckResult]
def replace_role(path, items: list[str], source: str, target: str) -> list[CheckResult]
def remove_role(path, items: list[str], role: str) -> list[CheckResult]
```

Common rules: a frozen file, an unreadable file, a path outside `knowledge/estimates/<slug>/`, an empty or repeated list,
an item that is not a work item, or an unknown role gives `failed` results and nothing is written. All named items or
none. An affected row ends with `Status` `proposed` and empty `Confirmed` and `Confirmed by`; no other row changes by a
byte. Removed and appended rows are single lines (do not rewrite the table). After the edit `write_totals(path)`; when it
does not pass, the original text is written back.

- `set_hours`: replaces `Proposed` and `Reason` of the row (role, item), or appends a row after the last effort row;
  template rows (first cell starting with `<`) are removed. `proposed` must be an ordered `low / likely / high`; `reason`
  has at least 3 words. This also proposes new hours for a confirmed row.
- `replace_role`: every named item must have a row of `source`; `source != target`. Without a row of `target` on the
  item, only `Role` changes (`Proposed` and `Reason` stay). With one, the work is merged: the target row gets
  `Proposed` = the sum of the two rows' current hours (`Effort.hours()`, `Range` addition, `.text()`) and `Reason` =
  "<target reason>; <source reason>", and the source row is removed.
- `remove_role`: deletes the rows; fails when an item would have no effort row left.

`passed` message: how many rows are now proposed and how many were removed.

`estimate.py`, a group `effort` like `rates`, newest round, each with `--slug`:
`effort set --item WI-001 --role X --proposed "8 / 16 / 30" --reason "..."`,
`effort replace --items WI-001,WI-002 --from X --to Y` (`dest="source"`, `dest="target"`),
`effort remove --items WI-001 --role X`. Roles are checked by argument type with `PERSON_ID_RE` of `estimate_people`,
items with `_ITEM_RE`; a wrong value is not repeated.

Tests (AC-29): each command on confirmed rows, compared line by line; merge arithmetic; refusals; CRLF file; the command
line.
