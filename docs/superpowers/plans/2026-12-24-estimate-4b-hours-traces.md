# Estimate: worked hours, traces not yet recorded (after 2a and 4)

| Criterion | Meaning |
|---|---|
| AC-44 | traces list work not yet recorded |

## Task 4: Traces of work not yet recorded

```yaml
id: WH4
title: List traces since the last commit covered without the recorded ones, and store that commit
level: hard
files: [core/zavisha_core/work_traces.py, core/zavisha_core/work_log_edit.py, plugins/estimate/scripts/work_log.py, tests/test_work_log_traces.py]
protected: [tests/test_work_traces.py, tests/test_work_log_entries.py]
check: ["uv run python -m pytest -q tests/test_work_log_traces.py tests/test_work_traces.py tests/test_work_log_entries.py"]
criteria: [AC-44]
```

Read `docs/superpowers/plans/2026-12-24-estimate-0-conventions.md`, `work_traces.py`, `work_log_spec.py`,
`work_log_edit.py` and the script first. Given: `work_traces.collect(root, *, since_commit, start, end, path, run) -> Traces
| CheckResult`, `format_traces(traces, days=False)`, `resolve_commit(root, rev) -> str | None`.

- `work_traces`: add `collect(..., skip: Collection[str] = ())`; a commit whose full hash starts with a value of `skip` is
  left out of the groups and reverts before counting. Exclude `knowledge/work-log/...` like `knowledge/estimates/...`.
  Default behaviour is otherwise unchanged.
- `work_log_edit.recorded_hashes(logs) -> set[str]`: every `[0-9a-f]{7,40}` token of all Evidence cells, lower case.
  `set_last_commit(root, period, commit) -> list[CheckResult]` writes `Last commit covered` of an open log.
- `work_log.py traces [--from D] [--to D] [--path P]`: without `--from`, `since_commit` is the last commit covered of the
  newest log that has one; without such a commit, `start` = the start of the newest log. `skip` = recorded hashes. Refused
  without `.zavisha/config.yml` or without any log. Output: `format_traces(traces, days=True)`, preceded by "days show
  when there are traces; they are not an amount of time". A lost commit returns the core's `unverified` result.
- `work_log.py cover --period P --last-commit H`: `resolve_commit`, None fails; stores the full hash.

Tests (AC-44): recorded commits are not offered again; cover then only new commits; lost commit, then `--from`; no commit
yet; days are printed; the log file itself is not a trace; existing trace tests pass.
