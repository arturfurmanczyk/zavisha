# Estimate plugin: conventions for every task

Design: `docs/superpowers/specs/2026-12-22-estimate-plugin-design.md`. Where a task and the design differ, the task wins.

- Shared code lives only in `core/zavisha_core/`. Never edit `plugins/*/lib`; a script copies it. You cannot run commands.
- Python 3.11, `from __future__ import annotations`, type hints, lines up to 120 characters, English names, comments and
  messages. Read and write files with `encoding="utf-8"`; write with LF (`path.write_bytes(text.encode("utf-8"))`).
- Every number is a `decimal.Decimal`, never a float. The program computes; nothing is guessed.
- A check returns `list[CheckResult]` (`core/zavisha_core/results.py`): `CheckResult(check_id, CheckStatus.X, message, location)`;
  location is `f"{path}:{line}"`. One result per problem, or one `passed` result when there is none.
- Tables are read with `table_rows(path, section)` from `core/zavisha_core/knowledge_checks.py` (cells already split and
  unescaped, `row.header`, `row.line`). Columns are found by header name, case-insensitively, never by position.
  Template rows are not data: skip a row whose first cell starts with `<` or whose id ends with `-NNN`.
- New modules import `openpyxl` and `docx` only inside functions. `yaml` may be imported at the top.
- Tests: pytest, `tmp_path`, no network, no real git remote. Every test that proves a criterion names its id in a comment
  directly above it, for example `# AC-7`. Test wrong input as well as right input.
- Never print, log or put into an exception message a rate or an amount computed from rates, unless the task says so.
- No personal names anywhere, also in tests: use `ROLE-001`, `STK-001`.
