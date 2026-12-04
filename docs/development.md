# Atelier development guide

Atelier is a spec-driven development workshop distributed as a Claude Code plugin marketplace. "Atelier" is a working name; identifiers (`atelier`, `.atelier/`, `atelier_core`) are kept in few places so a rename is a search-and-replace.

## Repository layout

| Path | Purpose |
| --- | --- |
| `.claude-plugin/marketplace.json` | Marketplace manifest listing every plugin |
| `core/atelier_core/` | Shared Python package (single source of truth) |
| `plugins/<plugin>/` | `atelier`, `analyst`, `architect`, `publish`, `privacy` |
| `plugins/<p>/skills/<skill>/SKILL.md` | Skills |
| `plugins/<p>/evals/<skill>/` | `card.md` and eval cases (`<case>/case.yaml`) |
| `plugins/<p>/lib/atelier_core/` | Vendored copy of `core/` (generated) |
| `plugins/atelier/templates/` | Knowledge-base templates |
| `scripts/` | `sync_core.py`, `check_all.py`, `install.ps1`, `update.ps1` |
| `tests/` | pytest suite |

## Vendoring

Installed plugins cannot see the repo's `core/`, so every plugin carries a byte-exact copy in `plugins/<p>/lib/atelier_core/`.

- Edit only `core/atelier_core/`.
- Run `uv run python scripts/sync_core.py` after every change to `core/`.
- Never edit `plugins/*/lib` by hand. `uv run python scripts/sync_core.py --check` (also part of the full check) fails on drift.

## Running tests on Windows

```powershell
uv run pytest
```

Use `uv run`: the system Python lacks `pyyaml` and the other dependencies. Plugin scripts put `<plugin>/lib` on `sys.path`; subprocess tests run `sys.executable` with `PYTHONPATH=<repo>/core`. Use `python`, not `python3`, and always pass `encoding="utf-8"` when reading or writing files.

## Evals

Evals use the native runner:

```powershell
claude plugin eval ./plugins/<plugin>
```

- Cases live inside the plugin: `plugins/<p>/evals/<skill>/<case>/case.yaml`; the case directory name equals the case `name`.
- Graders use regex `match:` with `contains`, `not_contains` or `count:N`. Put regex flags in the `flags` field, not inline `(?i)`.
- Inputs are inline in the prompt; cases do not reference external fixtures.
- Skills that use Bash need a WSL2 or Linux sandbox to run.
- A skill with no cases yet is reported as `skipped` by the full check, not passed.

## Approval model

Only a human approves an artifact (`status: approved`), through `/atelier:approve` (script `plugins/atelier/scripts/approve.py`).

The `PreToolUse` guard (`guard_hook.py`, matcher `Write|Edit|MultiEdit|NotebookEdit|Bash|PowerShell`) does the following:

- it blocks agent edits (`Write`, `Edit`, `MultiEdit`, `NotebookEdit`) to any existing file whose frontmatter has `status: approved`, whatever the extension and whether the file is inside or outside the project;
- it blocks new Markdown content that sets `status: approved`;
- it blocks `Bash` and `PowerShell` commands whose text mentions `approve.py` or `atelier_core.approval`. This is a best-effort text match, not a guarantee.

Approving is done only by the human, with the `!` prefix: bash mode runs outside the tool pipeline, so the guard never sees it.

`approve.py` finds the project root from `CLAUDE_PROJECT_DIR` (if the artifact is inside it), else the nearest ancestor of the artifact that holds a `knowledge` directory, else the current directory. It appends a row to `knowledge/log.md` with the columns `Date | Action | File | By | Commit | Note`; `Commit` is the short git HEAD of the project (`-` outside a git repo). A log that still has the old five-column header keeps getting five-column rows.

Limits, stated plainly:

- Arbitrary shell writes (`sed`, `echo`, `mv`, `Set-Content`) and MCP file tools are not covered. A later gate check will detect approved files changed without a version bump.
- It fails open if `uv` or `lib` is missing. At `SessionStart` the plugin runs the guard on a sample `approve.py` command and warns if it is not blocked ("approval guard is NOT active").

## Updates

- A marketplace added from a local path loads plugins in place at every session start. No version bump is needed locally; use `/reload-plugins` in a running session.
- For a published (git) marketplace, bump the plugin `version` on every release. Installs are cached copies and update only when the version changes.

## Local install (both accounts)

```powershell
pwsh -File scripts/install.ps1                          # current account
scripts/install.ps1 -ConfigDir <other-dir>   # another Claude account
scripts/install.ps1 -DryRun                  # print commands only
scripts/update.ps1                           # update after pulling changes
```

Both scripts are idempotent. Run them for each account that should have the plugins.

## Full check

```powershell
uv run python scripts/check_all.py
```

Runs, in order: pytest, vendoring drift, i18n lint, skill lint, and eval case coverage. It prints a results table and exits `0` (no failed/unverified/error), `1` (any failed) or `2` (unverified or error). Pass `--no-pytest` to skip the test run. The check is offline and does not run `claude plugin validate`.
