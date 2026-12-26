# Estimate: past work, the trace script (can run beside run 1)

| Criterion | Meaning |
|---|---|
| AC-30 | a script prints a bounded summary of the git history without generated files or authors, for any period |

## Task 1: The trace script

```yaml
id: PW1
title: Summarise the git history and the uncommitted files of a project
level: hard
files: [core/zavisha_core/work_traces.py, tests/test_work_traces.py]
check: ["uv run python -m pytest -q tests/test_work_traces.py"]
criteria: [AC-30]
```

Read `docs/superpowers/plans/2026-12-24-estimate-0-conventions.md`, `core/zavisha_core/gates.py` (`_git`: runs git as a
list of arguments with a timeout, returns `(process, None)` or `(None, reason)`) and `spec_engine.run_bounded` first.

New module, used later also by a record of worked hours, so it knows nothing about estimates except the excluded folder.

```python
MAX_SCAN = 5000; MAX_GROUPS = 30; MAX_SUBJECTS = 15; MAX_FILES = 10; MAX_LIST = 50; MAX_TEXT = 120
@dataclass(frozen=True) class CommitGroup: folder: str; commits: tuple[tuple[str, str], ...]; total_commits: int; files: tuple[str, ...]; total_files: int; days: tuple[str, ...]
@dataclass(frozen=True) class Traces: head: str | None; groups: tuple[CommitGroup, ...]; total_groups: int; reverts: tuple[str, ...]; gone: tuple[str, ...]; uncommitted: tuple[str, ...]; totals: dict[str, int]; excluded: int; notes: tuple[str, ...]
def collect(root, *, since_commit: str | None = None, start: str | None = None, end: str | None = None, path: str | None = None, run=run_bounded) -> Traces | CheckResult
def format_traces(traces: Traces, days: bool = False) -> list[str]
def resolve_commit(root, rev: str, run=run_bounded) -> str | None   # full hash of a commit that is HEAD or its ancestor
```

Arguments, checked before git runs, so that no value can become an option: `since_commit` and `rev` match
`[0-9a-fA-F]{4,40}`; `start` and `end` are `YYYY-MM-DD` dates (`date.fromisoformat`), `start <= end`; `since_commit` is
not combined with `start`; `path` is relative, without `..`, drive, leading `/` or `-`, or control characters, and is
passed only after `--` as `:(literal)<path>`. Only reading git commands, never a shell string; `log` with
`--no-ext-diff --no-textconv --no-show-signature`. A wrong argument, no git, no repository or a timeout is an
`estimate.traces` result with status `error`; the message names the problem, not the value.

- A `since_commit` that is unknown, or not an ancestor of HEAD (rewritten history), is status `unverified`: "the last
  commit covered is not in this history; ask from which day to look".
- A repository without commits: `head=None`, no groups, a note "no commits yet: use documents and files"; uncommitted
  files are still listed. A shallow clone gives a note too.
- Commits: no merges, newest first, at most `MAX_SCAN` read (a note says when there were more). Parse NUL-separated output
  (`-z`, `--name-status -M`) so that no subject or file name can be read as the start of another commit. The period is
  filtered in Python by the committer date (`%cs`), both ends included. `days` of a group holds its distinct committer dates, sorted, for the record of worked hours.
  `format_traces` prints them only with `days=True`; by default no date is in the output, so that nobody derives hours
  from it. No author goes into the result.
- All paths are relative to `root` and only files under `root` count (`rev-parse --show-prefix`, pathspec `.`).
- Excluded files, counted in `excluded`: names `package-lock.json`, `yarn.lock`, `pnpm-lock.yaml`, `go.sum` or ending in
  `.lock`; endings `.min.js`, `.min.css`, `.map`, `.pyc`; a folder part `node_modules`, `vendor`, `dist`, `build`,
  `__pycache__`, `.venv` or `venv`; paths `plugins/*/lib/...`; `knowledge/estimates/...` and `exports/...`; files whose
  `git check-attr -z linguist-generated linguist-vendored` value is `set` or `true` (call in batches of 200 paths); and
  copies: tracked files (`ls-files -s -z`) with the same non-empty blob, where only the shortest path (then the first
  alphabetically) that no other rule excludes stays.
- A commit belongs to the group of the folder (first two parts, `.` for the root) that holds most of its remaining files,
  ties alphabetically. A commit with no remaining file is left out. Groups are sorted by number of commits, then name.
- `reverts`: "<short hash> <subject>" of subjects starting with "revert" in any case. `gone`: files touched by the chosen
  commits that HEAD no longer has. `uncommitted`: `status --porcelain=v1 -z --untracked-files=all`.
- Subjects and paths are data: every character of a Unicode category starting with `C` becomes a space, an e-mail address
  becomes `[email]`, then cut to `MAX_TEXT`.
- `totals` holds the full counts of `reverts`, `gone`, `uncommitted` under these names. `format_traces` starts with
  "head: <full hash or none>", then the notes, the groups (folder, "n commits, showing k", subjects, files), the three
  lists (uncommitted as "not covered until committed") and "left out: n generated, vendored or lock files". Every cut list
  says "... n more not shown". At most about 1000 lines by construction.

Tests with real temporary repositories: reverts, a deleted and a renamed file, every exclusion rule, a copy, a subject
holding `\x01` and a fake header, a file name starting with `-`, a path argument, a period, a since commit, a rewritten
history, no commits, not a repository, more commits than the limits (lower the constants with monkeypatch), no author name
or e-mail in the output, days only with `days=True`, the project in a subfolder of the repository.
