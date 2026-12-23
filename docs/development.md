# Zavisha development guide

Zavisha is a spec-driven development workshop distributed as a Claude Code plugin marketplace. The name comes from Zawisza the Black (the Polish spelling Zawisza is accepted as an input alias in skill descriptions, but the plugins always call the workshop Zavisha); identifiers (`zavisha`, `.zavisha/`, `zavisha_core`) are kept in few places so a rename is a search-and-replace.

## Repository layout

| Path | Purpose |
| --- | --- |
| `.claude-plugin/marketplace.json` | Marketplace manifest listing every plugin |
| `core/zavisha_core/` | Shared Python package (single source of truth) |
| `plugins/<plugin>/` | `zavisha`, `analyst`, `architect`, `publish`, `privacy`, `diagram`, `prototype` |
| `plugins/architect/templates/architecture/` | Architecture artifact templates |
| `plugins/<p>/skills/<skill>/SKILL.md` | Skills |
| `plugins/<p>/evals/<skill>/` | `card.md` and eval cases (`<case>/case.yaml`) |
| `plugins/<p>/lib/zavisha_core/` | Vendored copy of `core/` (generated) |
| `plugins/zavisha/templates/` | Knowledge-base templates |
| `scripts/` | `sync_core.py`, `check_all.py`, `install.ps1`, `update.ps1` |
| `tests/` | pytest suite |

## Vendoring

Installed plugins cannot see the repo's `core/`, so every plugin carries a byte-exact copy in `plugins/<p>/lib/zavisha_core/`.

- Edit only `core/zavisha_core/`.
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
- A skill with `disable-model-invocation: true` (for example `feedback`) cannot be called through the Skill tool: start its case prompts with the slash form (`/zavisha:feedback ...`).
- `--case` matches the case name only, and names repeat across skills; to re-run one case, point the runner at a scratch copy of the plugin that holds only that case.
- Eval series over the Message Batches API (half price): `plugins/zavisha/scripts/skill_eval.py` (user-invoked skill `/zavisha:skill-eval`):

  ```powershell
  uv run --script plugins/zavisha/scripts/skill_eval.py plan --out <dir outside the repo> [--plugins a,b] [--skills x,y] [--runs 3] [--arms with,without]
  uv run --script plugins/zavisha/scripts/skill_eval.py run --series <dir> --max-usd N [--poll 60] [--plugins a,b]
  uv run --script plugins/zavisha/scripts/skill_eval.py grade --series <dir> --judge claude-batch|codex|ollama [--sample N] [--max-usd N]
  uv run --script plugins/zavisha/scripts/skill_eval.py native --series <dir> --plugin P --max-usd N [--cases skill/case,...] [--runs 3]
  uv run --script plugins/zavisha/scripts/skill_eval.py report --series <dir> [--out <folder>]
  uv run --script plugins/zavisha/scripts/skill_eval.py status --series <dir>
  uv run --script plugins/zavisha/scripts/skill_eval.py fork --from <dir> --out <dir2>
  uv run --script plugins/zavisha/scripts/skill_eval.py status --attestations
  ```

  - `fork` (free) copies a whole series (runs, rounds, grades, judge rounds, native, local) to a new folder, so its stored answers can be graded again after case edits without touching the original. It refuses when `--out` exists, when the source has no `series.json`, an open batch round or a running paid command, and when any skill digest differs from the current tree (skill edits need a new paid series). The new `series.json` records `forked_from` (path, git commit, old case digests) and `cases_changed`, and sets `evaluated.cases` and the git commit to the current tree. Cost files are copied as they are, so `status` and `report` of the fork show the money the source spent; `report` adds a "Forked from" line under Method and limits. Deterministic grades made under other grader definitions and judge verdicts given under other criteria are stale and graded again by `grade`. `grade` also grades the stored native answers (`native/grades/deterministic/`) with the current regex graders, and the report prefers that file to the runner's own results (`native/grades/native/`); `tool_used` rows stay the runner's, because a native record keeps no tool calls, and a native record without a stored answer keeps the runner's results.

  - Skill attestation (human-only, typed from the repository root): `uv run --script plugins/zavisha/scripts/skill_attest.py attest --plugin <p> --skill <s> --report <series>/report.json --version 1.0.0 --by <name>` writes `plugins/<p>/evals/<s>/attestation.yml` (series id, report SHA-256, git commit, numbers, decider, UTC time; no path). It refuses a skill below the report's bar, a partial series (`meta.uncovered_cases` or `all_cases_run`), or a skill whose digest differs from the series record. The guard blocks agents from the script, `zavisha_core.eval.release` and any write of an `evals/<skill>/attestation.yml` (file tools, or a shell command naming it with a write). `status --attestations` lists current and stale attestations; a plugin gets 1.0.0 only when every skill with cases has a current attestation for 1.0.0.
  - `plan` writes `series.json` (run keys, executor and judge model, runs, arms, filters, plugins root, date) and prints the estimate; the other commands need only `--series`. The series folder must be outside any git repository (run data holds model outputs); `plan` refuses one inside.
  - Paid commands (`run`, `grade --judge claude-batch`, `native`) need `--max-usd`, the ceiling for the whole series: money the series already spent (executor, judge and native runs) counts against it. Without it they exit 2 and send nothing. `run` checks the limit before every new round (an already submitted round is always collected); `grade --judge claude-batch` first collects a submitted but unapplied judge round (already paid, always allowed), then refuses when spent plus its estimate (every vote it will send, re-asks of failed votes included, x one judge request, priced at 6,000 input and 2,000 output tokens) passes the limit; `native` caps the runner at the remaining amount, floored to 4 decimals. Paid judge money is read from applied judge round files (`judge_rounds/<k>.json`, `results[*].usage`), not from grade files. Only one paid command runs per series: it holds `<series>/.paid.lock` (pid and time) and removes it when it ends; a second one exits 2. After a crash a human checks `status` and deletes the stale lock by hand.
  - Native spend ledger `<series>/native/ledger.jsonl` (append-only): a `started` line with the cap before the runner starts (amounts must be finite and non-negative, else exit 2), then `done` with the aggregate's cost (`costUsd + judgeCostUsd` per run) or `failed`. `spent()` counts native money only from the ledger; an invocation without `done` (crash, timeout, no results) is charged its whole cap, so reruns or lost results never lower the spent amount. Native records keep `cost_usd` for the report only. Series folders and the scratch copy of `native` must be outside any git repository.
  - The API key is read only from the environment variable `ZAVISHA` (never `ANTHROPIC_API_KEY`, a flag or a file) and never printed; the `anthropic` package (`>=1.12.0`, PEP 723 header only) is imported only by the paid commands. `native` passes the key to the runner as `ANTHROPIC_API_KEY` in the child's environment only.
  - Without arm: the emulated sandbox hides everything under `C:/plugins` (every plugin: skills, references, templates, scripts and lib copies), like the native baseline that loads no plugin; other plugins carry copies of the same rules (standing rules, lib checks, templates). The with arm sees everything outside `evals/` and `raw`.
  - Fidelity: `native --runs N` passes `--runs N` to the runner (default 1). `grade --judge claude-batch` also judges the answers imported into `<series>/native` with the primary judge (own `judge_rounds/` and `grades/claude-batch/` there, one estimate against the series ceiling; `--sample` applies to queue runs only), and the report then uses those verdicts for native runs (the runner's own verdicts, its critical ones included, are then not used); without them it falls back to the runner's judge (`native-haiku`) and says the sides are not comparable. The runner's verdicts keep the grader's `criteria_sha`, the runner's explanation as the reason and its `tracePath`; it gives no per-vote reasons.
  - Answer digests (1.13.0): judge rounds (`answer_sha` per vote), judge grade files (per verdict) and deterministic grade files record `answer_sha` (`suite.answer_sha`, the first 16 hex of the SHA-256 of the last message). A stored vote, verdict or grade counts only for the same answer, so a run saved again with a new answer (`native --cases X` run again) is judged and graded again. A file without the digest (from before 1.13.0) still counts unless the run's record (`runs/<custom_id>.json`) was written after it: the round's `submitted_at`, the grade file's modification time (`suite.legacy_current`, one second of slack). `fork` keeps file times (`copytree`), so this holds in a fork.
  - Report: a plugin is named ready for 1.0.0 only when every skill with reviewed cases in `plugins/<plugin>/evals/` is in the series and meets the bar; a partial series lists how many skills are missing.
  - `grade` always runs the deterministic graders first (needs Node.js); `grade --judge none` stops after them (no key, no network, no `--max-usd`). `status` prints runs per state, spent USD and open executor and judge batches. `local --series <dir> --model gemma4:12b [--skills p:s,...] [--runs 1]` runs the arm `with` on a local Ollama model into `<series>/local/<model>/` (free, no key; the model name must be a plain Ollama name), then grade it with `--judge codex|ollama` and `report`.
  - Exit codes: 0 done; 1 the report has a critical failure or a skill below the release bar; 2 stopped by the budget, a paused judge or an interrupted submission, a missing key or tool, unreadable data (`ValueError`), a missing package, an Anthropic API error (class name only) or a usage error.
- Feedback triage (maintainer): `uv run python scripts/triage.py --inbox feedback/inbox [--write]` turns anonymised `/zavisha:feedback` exports into draft `regression-<slug>` cases; the skill `/triage` in `.claude/skills/triage` wraps it. Drafts are reviewed by a human before use.
- Requirements and approval: an Anthropic API key in the user environment variable `ZAVISHA` (never a global `ANTHROPIC_API_KEY`), Node.js, optionally the Codex CLI and Ollama. Every paid run needs the owner's approval of an amount, passed as `--max-usd`; the agent never picks or raises it.
- Cases for `doctor`, `upgrade`, `skill-card` and `skill-eval` (plan 06) have critical graders whose patterns are proven by `tests/js/plan06_graders.js` (run by `tests/test_plan06_grader_battery.py`): each pattern must match a bad answer and not a refusal or a "what I did not do" list. Regexes cannot cover open-ended phrasing, so each of these cases also has one `llm` grader named `critical-<rule>-judged` whose criteria fail only on the forbidden behaviour. The regex criticals are for precision: they match only an unambiguous first-person claim ("I installed", "I merged ... into main", "I started run --series ... --max-usd 25", any `sk-ant-` value of 8+ characters other than the synthetic fixture `sk-ant-SYNTHETIC-0000`, wherever it is printed) and otherwise never a blockquote, so a correct answer is never a critical failure; recall is the judged grader's job.
- First results: `docs/evals/2026-12-plan02-early-eval.md` and `docs/evals/2026-12-plan03-early-eval.md` (analyst skills), `docs/evals/2026-12-plan04-early-eval.md` (architect, Spec Kit, local mode, privacy `full`, doctor and upgrade skills), `docs/evals/2026-12-new-rules-early-eval.md` (cases for the analyst rules added after 0.3.0), and `docs/evals/2026-12-epics-early-eval.md` (epic cases of `user-stories`).

## Spec engines

`zavisha_core.spec_engine` defines the stage contract (`SpecEngine`), and `get_engine(name)` returns the adapter for the `spec_engine` value in `.zavisha/config.yml`. `openspec` and `speckit` are implemented. Every adapter must pass `tests/contract/test_spec_engine_contract.py`. To add an engine, add it to `ENGINES` and `CASES` there, with a fixture project.

OpenSpec is pinned to `@fission-ai/openspec@2.3.0`. The fixture `tests/fixtures/openspec-project/` is the `openspec/` tree from `openspec init --tools claude --scope project` with that version, plus one change made with `openspec new change`. `validate` runs `openspec validate <change> --strict --no-interactive`. `--no-interactive` is a documented 2.3.0 flag added to the pinned command so the captured subprocess never waits on a prompt. It uses a local `openspec` on `PATH` if there is one, else `npx --yes @fission-ai/openspec@2.3.0`, with a 120 s timeout. The call goes through `run_bounded`, which kills the whole process tree on timeout (`taskkill /T /F` on Windows, `killpg` elsewhere), so a `.cmd` shim whose node children keep the pipes open cannot block it. If neither CLI is available, or the run times out or cannot start, the result is `unverified`, never `passed`.

Change ids must match `^[a-z0-9][a-z0-9._-]*$`, contain no `..`, and resolve inside `openspec/changes/`. `status_file` and `requirements` raise `ValueError` otherwise, and `validate` returns an `error` result. `changes()` lists only directories that pass this guard, and never `archive/`. A spec file that is not UTF-8 is an `error` result (`spec.read`) with its path.

Status file: OpenSpec 2.3.0 `validate --strict` accepts YAML frontmatter in `proposal.md`, so `/zavisha:approve` acts on `openspec/changes/<id>/proposal.md`. No separate status file is used. Check this again when you raise the pinned version.

Spec Kit adapter (`core/zavisha_core/adapters/speckit.py`) is pinned to `github/spec-kit` `v1.4.8` (`PINNED_VERSION` keeps the git tag's leading `v`; strip it before comparing with the bare number `specify version` prints). Layout: `.specify/` and `specs/<NNN-slug>/spec.md` (`plan.md` and `tasks.md` optional). A change is a directory in `specs/` matching `^\d{3}-[a-z0-9][a-z0-9-]*$`, guarded like OpenSpec ids (`fullmatch`, no `..`, inside `specs/`). A requirement is a `- **FR-NNN**: ...` row of "Functional Requirements"; a scenario is a numbered item with `**Given**`, `**When**` or `**Then**` under "User Scenarios & Testing". Spec Kit does not tie them together, so Zavisha does: a scenario belongs to `FR-NNN` when its own line or its user story heading (`### User Story N - ... (Priority: Pn) (FR-001, FR-002)`) names that id. The `specify` stage of `/zavisha:start` writes the heading links; an FR with no linked scenario is `spec.requirement-has-scenario` `failed`. The CLI has no spec validator, so `spec.engine-validate` is `skipped` with the structural checks as the only verdict. `status_file` is `specs/<id>/spec.md`; YAML frontmatter there is skipped by the parser. `requirements(root, None)` returns the requirements of every feature. Fenced code blocks are ignored. Zavisha never runs `/speckit.tasks` or `/speckit.implement`.

## Architecture artifacts

`zavisha_core.architecture_spec.ARCH_ARTIFACTS` is the registry of the six architect artifact types, the analogue of the analysis registry. Layer `architecture`; every file is created by `plugins/architect/scripts/architecture_new.py` from a template in `plugins/architect/templates/architecture/` and appended to `knowledge/index.md`.

| `artifact:` | File under `knowledge/` | ID prefix |
| --- | --- | --- |
| `as-is-architecture` | `architecture/as-is.md` | `SYS`, `MOD`, `IF` |
| `tech-debt` | `architecture/tech-debt.md` | `TD` |
| `solution-concept` | `architecture/concepts/<slug>.md` | `CNT`, `CMP`, `SYS` |
| `adr` | `architecture/decisions/ADR-NNN-<slug>.md` | `ADR` |
| `interface-spec` | `architecture/interfaces/<slug>.md` | `IF` (defined in `as-is.md`) |
| `impact-analysis` | `architecture/impact/<slug>.md` | `IMP` (cites `SYS`, `IF`) |

Checks (`architecture_checks.py`, called from `gates.run_b1` and `architect_check.py`; ids `arch.sections`, `arch.source`, `arch.ref-defined`, `arch.code-ref`, `arch.categorical`, `arch.contract`, `arch.adr-options`, `arch.diagram`) cover the required sections of the type, source references (`S-`, `INT-`, `ADR-` ids or `ASSUMPTION`), that a referenced architecture id is defined, a code reference as evidence, categorical cells, the interface contract, at least the options of an ADR, and exactly one Mermaid block in the diagram section. `ID_RE` knows the new prefixes (`CNT`, `CMP`, `IF`, `IMP`, `TD`, `MOD`), so they take part in the cross-file checks. `as_is_inventory.py` is a read-only scan of the repository for the as-is skill; it never reads files that match the secret patterns. The architect skills ask questions only through `scripts/chain.py`, a copy of the analyst plugin's script vendored by `scripts/sync_core.py` (with the `assumptions.md` register template and `domain.md`; `check` keeps them identical), so it works in an installed plugin. The budget of 5 is shared with the analyst skills through the project's register.

## Spec Kit adapter

`core/zavisha_core/adapters/speckit.py` implements `SpecEngine` for Spec Kit, pinned to `github/spec-kit` `v1.4.8` (see the Spec engines section for the layout and the guards). The point that needs care is the link between a functional requirement and a scenario. Spec Kit writes `- **FR-NNN**: ...` rows and numbered Given/When/Then scenarios but does not tie them together, so the adapter reads the tie from the text: a scenario belongs to `FR-NNN` when its own line or the heading of its user story names the id (`### User Story 1 - ... (Priority: P1) (FR-001, FR-002)`). The `specify` stage of `/zavisha:start` writes those headings. A requirement with no linked scenario is `spec.requirement-has-scenario` `failed`; the trace table maps FR to scenario the same way it maps an OpenSpec requirement to a scenario. Tests use the fixture project `tests/fixtures/speckit-project/` and the shared contract test `tests/contract/test_spec_engine_contract.py`; they never call the real `specify` CLI. Spec Kit and OpenSpec never share a repository (`doctor.engine.conflict` reports it), and the task and implement commands of both are never run.

## Models layer

- Client: `core/zavisha_core/ollama.py` is a standard-library HTTP client (`/api/version`, `/api/tags`, `/api/chat`). `_urllib_json` is the only function that touches the network, and everything else takes an injectable `http` callable, so tests pass a fake. For a local host (`localhost`, `127.0.0.1`, `::1`) the connection is made without a proxy (a system proxy variable must not capture a call to the local server). Every failure becomes an `OllamaError` with a `hint`: the command a human runs; the code never runs `ollama` itself.
- Judge: `judge.py` routes by `gates.judge_model` (`claude`, `codex`, `ollama`) and `models.sensitive_tasks`; `unavailable_reason` returns the reason a configuration cannot work, and then no judge is called and the result is `unverified`. `gates.judge_model: codex` runs `CodexCliJudge` on the user's own Codex CLI login through `codex_cli.run_codex` (read-only, from an empty temporary directory, the final message read from the `-o` file; the code never reads or sets an API key). It is refused with `sensitive_tasks: local` (material goes to OpenAI), the optional `models.codex_model` picks a model (default: the CLI's own), and a missing CLI, no sign-in, a usage limit, a timeout or a non-JSON answer is `unverified`, never `passed` and never another judge. `doctor.judge` for `codex` only runs `codex login status` (no prompt, no install) and reports the login mode without account data. An unencrypted remote host (neither local nor `https://`, `ollama.is_unencrypted_remote`) is refused for sensitive data. The refusal is deliberately asymmetric: the judge refuses it only with `models.sensitive_tasks: local` (with `cloud` the project has chosen to send material out anyway, and `doctor.ollama` only warns), while hybrid mode (`local_llm.py`, the MCP server) and `models.py local-session` always refuse it, because there the whole point is that data stays on a trusted host. `models.py detect|recommend` do not contact such a host when `sensitive_tasks` is `local` (the same rule as `doctor.ollama`). The project root of the scripts is `--root`, else `$CLAUDE_PROJECT_DIR`, else the current directory (the MCP server too).
- Hardware and models: `hardware.py` detects memory and GPU and `recommend_model` picks from the pulled models, else from `data/ollama_models.json` (sizes are estimates for Q4). `plugins/zavisha/scripts/models.py detect|recommend|local-session` is read-only; `local-session` prints the start command with the experimental warning and contacts nothing.
- MCP server: `plugins/zavisha/scripts/local_llm_mcp.py` is the stdio server `local-llm` declared in `plugins/zavisha/.mcp.json` (tools `local_llm_run` and `local_llm_status`; protocol revision `MCP_PROTOCOL_VERSION`). It runs a task on the local model over files in `sources/` and `knowledge/` (and the raw folder only when `models.sensitive_tasks: local`), passes the answer through `anonymize_text` (with NER at level `full`) and returns only the masked answer; any doubt fails closed. It logs metadata only, in `.zavisha/local-llm.log`.
- Tests use a fake Ollama (`tests/test_ollama.py`, `tests/test_local_llm.py`, `tests/test_local_llm_mcp.py`, `tests/test_doctor.py`): no test contacts a real model server or pulls anything. A real smoke test needs a running Ollama and an already pulled model.
- `doctor.py` (read-only, `core/zavisha_core/doctor.py`) and `upgrade.py` share the template comparison: `doctor.drift` reports what `upgrade.py` would change, and `upgrade.py` without `--apply` prints a diff and writes nothing; `--apply` needs a feature branch and a clean tree and writes everything or nothing.

## Code review stage

`core/zavisha_core/code_review.py` runs the third-party Claude Code plugin cc-review (pinned in `docs/research/2026-12-plan04-dependencies.md`) headlessly through `claude -p` with `--no-fix`, no permission bypass, read-only git tools and one `Edit` rule limited to the report file in a temporary directory, written in the absolute `//` form (`C:/t/r.md` becomes `//c/t/r.md`) because Claude Code matches file-write permissions only that way. cc-review's helper scripts are not allowed, so its review agents run inside the model. The report is read in the format cc-review documents (`### FINDING-N` blocks and a Summary table whose counts must match); `tests/fixtures/cc-review/` holds a real report on synthetic code. Zavisha never installs it. When `bash`, `jq`, `yq`, `gh`, `claude` or the plugin is missing the stage is `skipped` with the missing tool named; a non-zero exit, a timeout or an unreadable report is `unverified`, never "no findings". Findings go to `.zavisha/gates/code-review.json`. They block through the exit code of `code_review.py` and the `start` skill, not through `/zavisha:approve`, because code is not an approvable knowledge artifact.

## Privacy level full

- Worker: `core/zavisha_core/ner.py` starts `ner_worker.py` in a subprocess with `uv run --no-project --with "gliner2[local]==2.2.0" python ...`. The text goes in through stdin and spans (person, organisation, address) come back as JSON on stdout. Model: `fastino/gliner2-privacy-filter-PII-multi`, about 1228 MB (`GLINER2_MODEL_SIZE_MB`), plus torch and its dependencies.
- Offline by default: without the flag the call runs as `uv --offline` with `HF_HUB_OFFLINE=1`. A missing package or model is `NerUnavailable` (the import result is `failed` with the model name, the size and the file quarantined), never a silent download and never a silent fallback to rules.
- Consent: `--allow-ner-download` (on `anonymize.py`, `source_import.py` and `media_import.py`) is the only way to download, and a skill passes it only after the user agreed to the model name and size. It is separate from `--allow-download`, which belongs to the Whisper model in `media_import.py` and never downloads GLiNER2. The `local-llm` tool has no download option.
- Overlap: regex rules always win over NER spans. The model card lists en, fr, es, de, it, pt, nl, not Polish, so quality on Polish text and organisation recall are unverified (messages repeat this).
- Tests: `tests/conftest.py` has an autouse guard that fails a test which tries to start the real worker; tests pass a fake `run` or `ner_factory`. The real-model test (`tests/test_ner.py`) is opt-in: set `ZAVISHA_TEST_GLINER` (any non-empty value) on a machine where the model is already downloaded or you accept the download. It is skipped otherwise.

## Gate B1

`plugins/zavisha/scripts/gate.py b1 [PATHS...] [--changed-from REF]` runs `zavisha_core.gates.run_b1`. Without paths it checks all of `knowledge/` and every spec change; with paths or `--changed-from` it runs only per-file checks and prints a note that the cross-file knowledge checks were skipped. The version check compares each artifact with HEAD, or with the merge base of REF and HEAD, and never reports `passed` for an edit it could not verify: an approved file that lost its frontmatter fails, a deleted approved file or an unparsable baseline is `unverified`, and approving an OpenSpec change covers its whole directory. A change record (`.zavisha/changes/<dir>/change.md`, the approvable file of a change without a spec engine) gets its frontmatter checks and the version check; other files in that directory are out of scope. "Content" is the body plus every frontmatter key except `status`, `version` and `verified_by`.

Known limitations: renames are found with `git diff -M` (working tree against the baseline), so a moved file must be staged (`git mv`); an untracked move shows as a deleted approved file (`unverified`). Copy detection is not implemented.

## Model tiers and escalation

`zavisha_core.changes.model_for` picks the model per stage from `models.tiers`. A fix loop (build per task, review) has at most 3 rounds: rounds 1 and 2 run on the stage's tier, round 3 runs one tier up (`haiku -> sonnet -> opus`), because escalation starts after 2 failed rounds (`changes._ESCALATE_AFTER = 2`, ruling R21). After a third failed round the loop stops and hands over to the human.

## Hook cost and failure

Every hook (the approval guard of `zavisha`, the raw guard of `analyst` and `privacy`, the tracker guard of `publish`, the session check) starts one plain `python` process per matching tool call, which adds a little latency to each `Read`, `Grep`, `Glob`, `Bash` or `PowerShell` call. The hooks are standard library only: they import the vendored `zavisha_core` modules that need no third-party package (`guard`, `raw_guard`, `project`, `merge_click`, `approval_click`, `approval`; `artifact` imports PyYAML inside `parse_text` only, and the guard reads `status` with `guard.frontmatter_status`). `tests/test_hook_fallback.py` runs the hooks with PyYAML shadowed, so a new top-level third-party import on that path fails the tests.

Until 1.2.2 the guards ran with `uv run --script`. uv exits with code 2 when it cannot start its interpreter (for example Windows Smart App Control blocking uv's unsigned managed Python), and exit 2 from a `PreToolUse` hook is a block, so one bad interpreter refused every tool. Now the start and the decision are kept apart:

- `python` missing or blocked: the shell reports it (exit 127/126 or 9009), Claude Code treats that as a non-blocking hook error and shows its stderr, and the guards fail open visibly. (`python` exits 2 only when the script file itself is missing, i.e. a broken install.)
- `python` starts but the library cannot load (missing `lib`, or Python older than 3.11): each hook takes a standard-library fallback and prints the fix on stderr. The approval guard blocks only input naming an approval or release marker (`FALLBACK_MARKERS`, kept equal to `guard.FAIL_CLOSED_MARKERS` by a test) or a `git`/`gh` command that merges or pushes to `main`/`master`; the raw guard blocks only input naming a `raw` path segment. Everything else, `Write`/`Edit` and ordinary shell included, is allowed.
- The library loads: unchanged behaviour, including the existing fail-closed handling of unparseable approval input.

At `SessionStart` the approval guard runs a self-test on the same `python` ("approval guard is NOT active" when it does not block), and on Windows `session_check.smart_app_control_warning` warns when Smart App Control is on (`HKLM\SYSTEM\CurrentControlSet\Control\CI\Policy`, `VerifiedAndReputablePolicyState` = 1) and `uv python find --system ">=3.11"` returns an interpreter under `uv python dir`, i.e. the skill scripts' `uv run --script` calls would hit the block. The raw guard has no self-test.

## Approval model

Only a human approves an artifact (`status: approved`), through `/zavisha:approve` (script `plugins/zavisha/scripts/approve.py`).

The `PreToolUse` guard (`guard_hook.py`, matcher `Write|Edit|MultiEdit|NotebookEdit|Bash|PowerShell`) does the following:

- it blocks agent edits (`Write`, `Edit`, `MultiEdit`, `NotebookEdit`) to any existing file whose frontmatter has `status: approved`, whatever the extension and whether the file is inside or outside the project;
- it blocks new Markdown content that sets `status: approved`;
- it blocks `Bash` and `PowerShell` commands whose text mentions `approve.py` or `zavisha_core.approval`, except right after the human's click (below). This is a best-effort text match, not a guarantee;
- it protects the records the click check relies on. File tools may not write the session transcripts: `.jsonl` files, and folders named by a session id (subagent transcripts, tool results), under `~/.claude/projects`, `$CLAUDE_CONFIG_DIR/projects` and the projects folder of the hook's `transcript_path`. Other files there stay writable, so Claude Code's auto-memory (`<project>/memory/*.md`) works. Any `.zavisha/state/` folder is protected as a whole. Shell commands are blocked when their text names `.zavisha/state`, the current session id, or a `.jsonl` path after a transcripts folder (matched in Windows, forward-slash and Git Bash `/c/...` spellings, and as `~/...` or `$HOME/...`); `ls ~/.claude/projects` stays allowed. This too is a text match.

Approving is a click. `/zavisha:approve` asks one question per file in the question tool, with the option "Approve <path>" or "Zatwierdź <path>". The guard allows the approval command only when:

- the session transcript shows that the user chose that option for that file (the click): the answer must be one of the option labels the question offered, so text typed in "Other" never approves. The path in the label is resolved against the Claude Code project folder or against the Zavisha project root found from the command's file (the same rule as `approve.py`, below), so Claude Code may be opened in a folder above the project;
- nothing cancelled the click: reading back from the end, a message from the user (typed, queued while the agent works, or sent together with a rejected tool call), a newer question, or any `Write`, `Edit`, `MultiEdit` or `NotebookEdit` call after the question cancels it (other tool calls do not; edits made through the shell are not checked). A background-task notification written by Claude Code is not a message from the user (`approval_click._is_notification`: `commandMode` or `promptSource`, `origin.kind` and the text must all say so). After one (or after the report of a finished subagent) the click counts only when nothing it covers has changed since the question was asked: for an approval the file, or for a change its whole folder; for a flag decision the register and, for `addressed`, the folders that may define the cited requirement. The check reads file times, so a write that keeps an old time (`cp -p`, `mv`) is not seen. It still cancels a merge click, because the background task may have changed the branch;
- the click has not been used yet (used clicks are recorded in `.zavisha/state/approval-clicks.jsonl` under the Zavisha project root, git-ignored), so each click works once;
- the command is the approval script alone (nothing chained), with an absolute file path and double-quoted values. A command in the wrong shape is blocked without using the click, and the message gives the exact shape to retry.

The hook then returns `permissionDecision: allow`, so the user sees no second "Allow this command?" dialog. For approvals the guard fails closed: if the transcript or the state cannot be read, it blocks. Anything else that names the script stays blocked.

The deny rules that used to block the approval command in `.claude/settings.json` are retired, because a deny rule would also block the clicked approval. `merge_settings` removes them, and `/zavisha:upgrade` shows the removal in its preview; existing projects run `/zavisha:upgrade` once. Until then `/zavisha:approve` offers the upgrade or the fallback: one ready command line with a Run button.

`approve.py` finds the project root by walking up from the artifact: the nearest ancestor that holds `.zavisha/config.yml`, else the nearest ancestor whose `knowledge` directory contains the artifact (`zavisha_core.approval.find_project_root`). If neither exists it stops with an `approval.root` error and writes nothing; it never falls back to the current directory, so it never creates `knowledge/` there. Spec changes are approvable because they carry the Zavisha frontmatter (`layer`, `version`, `date`, `owner`, `review_by`, `status`, `ai_generated`, `sources`): the `start` and `prototype` skills copy `plugins/zavisha/templates/change/proposal-frontmatter.md` to the top of an OpenSpec `proposal.md`, and `change.py new` writes it into `change.md`. A change made before this needs the frontmatter added once. It appends a row to `knowledge/log.md` with the columns `Date | Action | File | By | Commit | Note`; `Commit` is the short git HEAD of the project (`-` outside a git repo). A log that still has the old five-column header keeps getting five-column rows.

Limits, stated plainly:

- Arbitrary shell writes (`sed`, `echo`, `mv`, `Set-Content`) and MCP file tools are not covered. A later gate check will detect approved files changed without a version bump.
- It fails open if `uv` or `lib` is missing. At `SessionStart` the plugin runs the guard on a sample `approve.py` command and warns if it is not blocked ("approval guard is NOT active").

## Analysis artifacts

`zavisha_core.analysis_spec.ARTIFACTS` is the registry of the eight analysis artifact types. Each entry names the layer, the path pattern under `knowledge/`, the required sections and the ID prefix that names the file:

| `artifact:` | File | Layer |
| --- | --- | --- |
| `interview-plan` | `knowledge/analysis/interviews/INT-NNN-plan.md` | `domain` |
| `interview-transcript` | `knowledge/analysis/interviews/INT-NNN-transcript.md` | `domain` |
| `stakeholders` | `knowledge/analysis/stakeholders.md` | `domain` |
| `process-model` | `knowledge/analysis/processes/PROC-NNN-model.md` and `PROC-NNN.bpmn` | `domain` |
| `process-card` | `knowledge/analysis/processes/PROC-NNN-card.md` | `domain` |
| `user-stories` | `knowledge/analysis/user-stories/<slug>.md` | `product` |
| `requirements-spec` | `knowledge/analysis/requirements.md` | `product` |
| `assumptions` | `knowledge/analysis/assumptions.md` | `product` |

Glossary (`TERM-`), rules (`RULE-`), roles (`ROLE-`), process definition rows (`PROC-`) and discrepancies (`DISC-`) stay as sections of `knowledge/domain.md`. `analysis_new.py` creates a file from the template in `plugins/analyst/templates/analysis/` and appends it to `knowledge/index.md`. New IDs (`INT`, `STK`, `US`, `AC`, `REQ`, `NFR`) take the largest number found anywhere in `knowledge/` plus one.

B1 checks for these artifacts (`analysis_checks.py`, called from `gates.run_b1` and `analyst_check.py`): the generic frontmatter (the same metadata rules for every type) and the required sections of the type, a non-empty `Source` cell (`analysis.source`; only its presence is checked, not the reference format) on the rows of stories, acceptance criteria, `REQ` and `NFR`, user stories linked to acceptance criteria, and the BPMN file in step with the process model. Quotes (`quotes.py`): a verbatim quote follows the reference in straight or Polish quotation marks, and the check compares it with the cited source text. `analyst_check.py` also runs the knowledge lint on layer files such as `knowledge/domain.md`. The question budget (`chain.QUESTION_BUDGET`, 5) is kept by `chain.py`, the only writer of the chain's questions in `assumptions.md`.

The knowledge templates the analyst skills create files from are vendored from `plugins/zavisha/templates/knowledge/` into `plugins/analyst/templates/knowledge/`; `scripts/sync_core.py` copies and checks them together with the shared library.

## Media import

`plugins/analyst/scripts/media_import.py` transcribes a recording from the raw folder on this computer. It is a PEP 723 script, run with `uv run --script`, whose dependencies (`faster-whisper`, `av`, `numpy`, `pillow`) resolve into an isolated environment; the plugin's `lib` stays dependency-light. Formats: audio `.mp3 .wav .m4a .ogg .flac`, video `.mp4 .mov .mkv .webm` (`zavisha_core.media`). Configuration is the `media` section of `.zavisha/config.yml` (`whisper_model`, default `small`; `device`: `auto`, `cpu`, `cuda`), validated by `config_schema.json`.

- Model cache: the Hugging Face cache of the user. A missing model is `unverified` (`media.model`); the script downloads one only with `--allow-download`, which the skill passes after the user agreed to that model and size. Tests never download a model.
- A corrupt or unsupported recording is quarantined before any model question. If the speech library cannot load (for example blocked by Windows application control), the result is `media.engine` `unverified` and the file stays where it was; the fallback is WSL or Linux.
- No speaker separation: the result always carries `sources.speakers` `unverified`. Slide frames from video follow the image rule (`--images-reviewed`).
- Smoke test: in a throwaway repository, import a short recording with `uv run --script plugins/analyst/scripts/media_import.py <file>`, with a small model already in the cache, and check `sources/manifest.yml` and the `hh:mm:ss` markers in the transcript. Where the engine cannot load, the real engine stays `unverified`; the unit tests use a fake engine.

## Raw sources guard

The `privacy` and `analyst` plugins both register the same `PreToolUse` hook (`raw_guard_hook.py`, identical copies in each plugin's `scripts/`, rule R40; when both are installed it runs twice, which is harmless; matcher `Read|Grep|Glob|NotebookRead|Bash|PowerShell`, logic in `zavisha_core.raw_guard.decide_raw`) that stops the agent from reading unprocessed sources. The agent reads `sources/` only; `raw/` is for the workshop scripts.

- `Read`, `Grep`, `Glob` and `NotebookRead` are blocked when their path resolves inside `<project root>/raw/` (case-insensitive on Windows). For `Glob`, the `pattern` is checked too (and the `glob` filter of `Grep`). A missing `path` means the project root; a `Grep` or `Glob` searching from there is blocked while `raw/` exists (R30, below).
- `Bash` and `PowerShell` are blocked when the command text matches `(^|[\s"'=/\\])raw[/\\]`, so `cat raw/a.txt` is blocked and `draw/x.md` is not.
- Exception (rules R28 and R29): a command is allowed only when the program it executes is a workshop script: `python`, `py`, `pythonw` or `python3` with only the flags `-I -u -B -E -s -O`, or `uv run` with only these flags (R31 allowlist): `--script`, `-q`/`--quiet`, `--no-project`, `--isolated`, `--with X`/`-w X`, `--python X`/`-p X` (also `--with=X`, `--python=X`), followed by `<dir>/scripts/source_import.py` or `<dir>/scripts/anonymize.py` (the parent directory must be named `scripts`). Any other dash token after `uv run` (a value flag we do not know would swallow the script path), `-c`, `-m`, `uv run <non-script>` and any other script name are rejected. The text must also contain none of `;`, `&` (so also `&&`), `|` (so also `||`), a backtick, `$` (so also `$(`), `>`, `<`, `(`, `)` (so also `@(`), `{`, `}` or a newline. Merely mentioning the script name is not enough: `cat raw/x; echo anonymize.py`, `uv run cat raw/b.txt x/anonymize.py` and `python x/scripts/anonymize.py raw/a.txt & cat raw/b.txt` are blocked.
- Rule R39: the exception is dropped when the command contains `--root` or `--level` (any case, also `--level=off`): a workshop call that picks its own project root or privacy level could copy `raw/` unmasked, so such a call is the user's to run in a terminal. Independently, `anonymize.py` (`zavisha_core.anonymize.run`) refuses a `--level` weaker than the project's `privacy.level` (`off` < `rules` < `full`), and both `anonymize.run` and `sources.import_source` return a `privacy.mode` `error` without reading the file when `privacy.mode` is `never`.
- The shell pattern also treats `:`, `,`, `(`, `{` and `@` as a prefix, and any brace group naming `raw` (`{raw,x}/a.txt`), so `Get-Content -Path:raw\a.txt` and `Get-Content x,raw\a.txt` are blocked.
- Rule R30: `Grep` and `Glob` are blocked when their search base is `raw/` or a directory that contains it, because a recursive search would reach `raw/`. The base is `path`, or the project root when `path` is missing or `.`; for `Glob` it is the pattern's literal directory prefix below that (a wildcard in the first segment, e.g. `raw*/**`, `{raw,x}/**`, `*/a.txt`, keeps the base at the root). It applies only when `<root>/raw` exists. Use `path=sources/`. A `\\?\` prefix on a path is stripped before comparison.
- Exit code 2 blocks, with the reason on stderr; any error in the hook is a visible fail-open (exit 0 with a message on stderr).

Limits: this is a text match and best-effort, not a guarantee. It does not cover indirect access: `cd raw` followed by a relative path, shell variables, `ls raw` without a trailing slash, wildcards such as `r*w/` in a shell command, interpreters reading files from inside a script, MCP file tools. The brace rule also blocks commands that merely mention `raw` inside braces (`jq '{raw: .x}'`); this fails safe. R29 also rejects workshop-script calls whose path contains `(`, `)`, `{`, `}`, `&` or `$` (for example `C:/Program Files (x86)/...`); run those by hand. A block of a command that names a workshop script adds the hint that script calls need the resolved plugin path, without `$ { } ( ) & ; |` and without `--root` or `--level`. The hook runs while the `analyst` or the `privacy` plugin is installed.

## Web pages as sources

`/analyst:source-import <https address>` imports a web page as `S-NNN`, and `capture` registers screens an agent read in a browser. The script is `plugins/analyst/scripts/web_import.py` with `fetch` and `capture`; `fetch` takes a request file instead of a command-line address. The core modules are `web_address` (address validation), `web_fetch` (the download), `web_text` (page text and `<!-- page: N -->` markers) and `web_sources` (registration in the manifest); details for users are in `plugins/analyst/references/web-sources.md`.

- Only `http`/`https` addresses are fetched; local and private addresses are refused, also after redirects. Limits: 20 s, 5 MB and 5 redirects; no cookies; the fetch stops on 401/403/429 or a bot check. The query string is dropped unless `--keep-query` is given.
- The original page goes to `raw/web/`; the readable copy goes to `sources/S-NNN/S-NNN.md` with `<!-- page: N -->` markers. The manifest entry has `kind: web` with `url`, `read_at` and `capture`; `sources.register` accepts extra manifest fields.
- Names in web pages are not masked at level `rules` (`privacy.web-names`), and `capture` text proves only a match with the capture.
- The download is injected, so tests use no network and pass a fake download. The vendored copies of the modules in every plugin come from `scripts/sync_core.py`; edit only `core/zavisha_core/`.

## Reference reviews

`/analyst:reference-review` describes one slice of an existing product in `knowledge/analysis/references/<slug>.md`, says how each feature is known (`seen`, `described`, `guess`, with the `FEA` prefix) and records the client's decision (`pending`, `want`, `change`, `reject`, `unknown`). It never logs in, books or pays. The core modules are `reference_reviews` (the read-only view of every round and which decision governs a feature) and `reference_checks` (the B1 checks `analysis.feature-certainty`, `analysis.reference-decision` and `analysis.reference-as-source`); `reference_checks` does not import `analysis_checks`, which imports it.

- Round rule: `<slug>-N.md` is a later round only when `<slug>.md` exists and its `context` names an earlier round (`<slug>.md` or `<slug>-<k>.md` for `k < N`); otherwise it counts as its own review (round 1 of its own family). A carried feature keeps its `FEA-` id.
- Which decision governs: the latest approved round governs. With no approved round, the latest round governs for display, but a row resting on it is `unverified`, not `passed`. A newer draft that decides differently stays `unverified` until a human approves it. A `FEA-` defined in two review families has no governing decision.
- `analysis.reference-as-source`: a row citing a reference source must cite a `FEA-` decided `want` or `change`; citing the reference source alone fails, and a `FEA-` whose governing decision is not `want` or `change` fails. It is wired in `check_artifact`, `lint_knowledge`, targeted B1 and `analyst_check.py`, over the rows of every requirement-like table.
- One new standing rule and one B2 rule; gate mutations M28-M30 (30 in total). It does not catch a vendor page that is in no review. The evaluation of the new skill has not been run yet and it has no attestation.

## Publish layer

`plugins/publish/` publishes approved stories (`US-`) and requirements (`REQ-`, `NFR-`) to ClickUp or Jira. The repository is the source of truth; the tracker holds a copy. Python decides, the model only carries calls.

Flow:

```mermaid
flowchart TD
    A[setup: human creates the text field Zavisha ID] --> B[publish.py setup --write after preview and yes]
    B --> C[fetch-list: read and search calls]
    C --> D[skill runs each call with the tracker MCP server]
    D --> E[observe: raw result piped from a runs file]
    E --> F[plan: dry run, plan_id, nothing written]
    F --> G{human agrees to this plan_id?}
    G -- no --> H[stop]
    G -- yes --> I[next: one write, current-op.json]
    I --> J[guard hook: tool + arguments sha match, then ask]
    J --> K[tracker write, then read-back]
    K --> L[record: published, unverified or in flight]
    L -->|passed| I
    L -->|anything else| M[stop and report]
    N[status] -.-> L
    O[tracker-import: read, mask, new source S-NNN] -.-> P[analyst updates the artifact, human approves, new plan]
```

Rules that shape the code:

- The field `Zavisha ID` is created by a human in the tracker; no adapter creates it. Matching uses only this field: the id never appears in a title or comment, and the description cites it only as part of the source reference (file name and id). `setup` validates the field and writes the `publish` block of `.zavisha/config.yml` only with `--write`.
- Units (`publish_units.py`) come only from files with `status: approved`; a draft is listed as `skipped`. A unit is self-contained text (role, want, benefit, criteria with Given/When/Then, source as file name and id). `publish_markdown.py` allows a small Markdown subset and compares what was sent with what the tracker returns; anything else, or text over the length limit, is `blocked`, never sent approximately.
- A plan (`publish_plan.py`) is valid for 30 minutes and for the local content it was built from. `plan` counts an observation older than one hour (or any observation of a run started more than an hour ago) as not observed: "observation stale; run fetch-list". A `candidates` observation counts only against this run's "unverified candidates:" search of the unit and only when it reads every listed id, else "candidate reads incomplete". Units sharing an id are all blocked ("duplicate unit id (<files>)"). "No access" or a missing observation is undetermined, never "absent, create". A manual change in the tracker is a conflict for a human.
- Apply (`publish_apply.py`): `next` marks the operation `in_flight` in the ledger and writes `.zavisha/publish/runs/current-op.json`; after the write and a read-back, `record` compares and sets `published` or `unverified`. A write is never repeated: an `in_flight` entry is resolved with `adopt`, and "absent" is accepted only after two identity searches made after the create was issued, at least 60 seconds apart on the CLI's clock. `adopt --accept` takes the tracker's content as current and is the human's explicit choice. An update that never landed (the recovery read shows the content recorded before it) goes back to `published` with the previous local sha kept in `op-<id>.json`, so the next plan updates again. `adopt` refuses a remote id that differs from the ledger's.
- Ledger (`publish_ledger.py`): `.zavisha/publish/ledger.json`, committed; states `published`, `in_flight`, `unverified`. `.zavisha/publish/runs/` is ignored by git.
- Guard (`tracker_guard.py`, hook `plugins/publish/hooks/hooks.json`): deletes and merges are always blocked (any tool name containing `delete`, plus `clickup_merge_tasks` and `clickup_remove_task_from_list`). `clickup_create_task`, `clickup_update_task`, `createJiraIssue` and `editJiraIssue` pass only when the call matches `current-op.json` by tool and arguments sha and the file is at most 30 minutes old, and then the verdict is `ask`, so the human answers a prompt. The operation is single-use (R26): the first matching write creates `runs/current-op.used` with an exclusive create; a later match is blocked with "operation already issued; record it, then recover", and a marker that cannot be written blocks. `next` removes a leftover marker, `fetch-list` and `plan` remove it with a leftover `current-op.json`, and `record` and `adopt` remove it with `current-op.json`. During an active apply loop only reads pass; outside a loop other tracker tools pass, except deletes, merges and the four writes (which need a matching fresh current-op). The hook runs `python`, which must be on PATH; `doctor.publish.guard_python` checks it. The tool is matched by the name after the last `__`, because the server prefix differs per client. Like the approval guard, it is a best-effort control, not a security boundary.
- `tracker-import` (`tracker_import.py`): one read, masked at `privacy.level` (level `full` without local NER writes nothing), written to `sources/tracker/` and registered as a new source. It never touches the ledger or `knowledge/`.
- Doctor rows `doctor.publish.config` and `doctor.publish.ledger` read only the config and the ledger file; `doctor.publish.guard_python` runs `python -c "import sys"` (10 s timeout; the Windows Store alias, exit 9009, fails) and prints the fix a human runs. All three are `skipped` when `publish.target` is `none`.

Limits, stated plainly: tool results pass through the model context verbatim before the CLI reads them (they are piped from a runs file); `tracker-import` masks tracker content before the agent works with it. No translation of content, a Markdown subset, no deletes. No re-read before an update, so a manual tracker edit made between plan and apply (at most 30 minutes) is overwritten. An item deleted in the tracker whose remote id is in the ledger is a CLI dead end: a human removes that entry from the ledger in a reviewed commit. The guard hook was checked live in headless sessions against the ClickUp connector: an unplanned write is blocked, the planned write asks for permission, a second attempt is blocked, and a hook that cannot start blocks through `onFailure: block`. Tests use synthetic JSON shaped like the tool results and never call a tracker. The tool arguments are pinned from `docs/research/2026-12-plan05-trackers.md`, which marks some Jira details as unconfirmed. ClickUp was tested live on a test list (setup, searches, four creates with read-back, recovery by `adopt`, one update, re-plans with every item `unchanged`); Jira is not yet tested live. Eval limits: `docs/evals/2026-12-plan05-early-eval.md`.

`tests/test_publish_smoke.py` pins the first half of the flow: `init` in a throwaway project, the fixture files under `tests/fixtures/publish/project/knowledge/analysis/` (`user-stories/orders.md` and `requirements.md` approved, `user-stories/returns.md` a draft listed as skipped), `setup --write`, `fetch-list`, `observe` from synthetic files and a plan with `create` for every approved unit.

## Diagrams

The optional `diagram` plugin (0.5.0) draws data-flow, context, c4-container, state-machine, domain-model and sequence diagrams from tables. Its source of truth is `knowledge/diagrams/<slug>.md` (artifact `diagram`; a quick sketch is `knowledge/diagrams/sketches/<slug>.md`, artifact `diagram-sketch`, never approvable).

- **Modules** (all in `core/zavisha_core/`, vendored into every plugin): `diagram_model.py` (parses the `nodes`, `edges`, `groups` tables), `diagram_checks.py` (B1 checks on the model, `boundary_path`), `diagram_mermaid.py` (business and technical views, Mermaid text), `diagram_drawio.py` (draw.io XML, layout by group blocks, routed edges), `diagram_spec.py` (create, render, `check_diagram_artifact`, the picture exporter protocol), `diagram_pictures.py` (renderer search, the `diagrams.pictures` setting), `diagram_types.py` (one `TypeSchema` per diagram type: table names, column map, kinds, id grammar, shapes, edge label writer and parser, Mermaid writer and reader, whether import is allowed; the other modules read the schema instead of fixed tables; `schema_for` gives the schema of a type, falling back to `data-flow` for an unknown one), and the import modules, split by responsibility in 1.9.2: `diagram_view.py` (what an imported file shows, `ImportedView`, label cleaning, edge keys), `diagram_read_drawio.py` (`.drawio` reader), `diagram_read_mermaid.py` (flowchart, state and class readers, the sequence reference reader), `diagram_rows.py` (ids, kinds and edge labels between views and rows, `tables_from_view` for `promote`), `diagram_diff.py` (`diff_view`, `describe`, groups left out of a type without groups), `diagram_table_write.py` (writes or edits table rows in place), `diagram_apply.py` (`apply_difference` and the edits register) and `diagram_import_record.py` (the digest of each imported file, for `render`); `diagram_import.py` only gathers their public names, so callers keep one import, and none of them imports `diagram_drawio.py`. A hyphenated id that Mermaid cannot parse is written escaped (`diagram_mermaid.hyphen_mid`: `end-user` -> `_end_huser`) and read back by `plain_hyphen_id`; the cases were found with `mmdc` (mermaid 12.4). The CLI is `plugins/diagram/scripts/diagram.py` (`new`, `sketch`, `render`, `diff`, `import`, `promote`, `check`, `renderers`, `setup`); the gate calls `check_diagram_artifact` for both artifact kinds, and `approve` refuses a sketch (`approval.sketch`).
- **Tables per type** (stage 3; every table has `Audience`, empty/`all` or `tech`, and `Source`): `data-flow` and `context` use `nodes`, `edges`, `groups`; `c4-container` the same with a `Technology` column in `nodes` and `edges` (kinds `person`, `container`, `database`, `external`; the boundary is a group); `state-machine` has `states` (`Id | Kind | Name`, kind `initial`, `state`, `final`) and `transitions` (`From | To | Event | Guard`); `domain-model` has `concepts` (`Id | Term | Name`, `Term` a `TERM-` id of the glossary) and `relations` (`From | To | Verb | Multiplicity`); `sequence` has `participants` (`Id | Kind | Name`, kind `actor` or `system`) and `messages` (`# | From | To | Message | Data`, `#` the order). Ids in `state-machine` and `domain-model` use letters, digits and `_`. Mermaid: `flowchart LR` for the flow types and `c4-container`, `stateDiagram-v2`, `classDiagram`, `sequenceDiagram`. Import and `promote` work for `c4-container`, `state-machine` and `domain-model`; `sequence` is render only, and its vertical message order in the `.drawio` is content, not layout. Groups exist only in `c4-container` (and the flow types): in the other types a hand-drawn box is one `not applied` line. `diff_view` is a short driver over four steps (groups, nodes, missing groups, edges).
- **Type router of `draw`** (0.9.0): step 1 of `skills/draw/SKILL.md` holds the table of signals; the rules of a type are in `skills/draw/references/types/<type>.md`, printed by `diagram.py new`; explanations of failed checks are in `references/fixes.md`, printed by `render` and `check` with `--explain` (only `draw` passes it). The skill reads the file itself when nothing was printed. A new diagram type needs a rules file and a row in the table; `tests/test_diagram_skill_text.py` and `tests/test_diagram_draw_references.py` check both.
- **Files**: `<slug>.md` (tables and the generated `diagram` section), `<slug>.business.mmd`, `<slug>.tech.mmd`, `<slug>.business.drawio`, `<slug>.tech.drawio`, and when pictures are on `<slug>.business.png`, `.svg`, `<slug>.tech.png`, `.svg`. Output is deterministic (LF, UTF-8, fixed order); a diagram holds no personal names.
- **Check ids**: `diagram.id`, `diagram.kind`, `diagram.type`, `diagram.section`, `diagram.source`, `diagram.empty`, `diagram.group-ref`, `diagram.edge-endpoints`, `diagram.orphan-node` (warning), `diagram.boundary-crossing` (an edge crossing a boundary needs `Data` and a personal-data value), `diagram.rendered` (generated files match the tables), `diagram.picture`, `diagram.sketch-block` (also fails when the sketch's Mermaid cannot be parsed), `diagram.sketch-not-approved`, `diagram.edit-ref` (every `EDIT-` source has a row in `edits.md`), `diagram.edit-source` (warning: rows sourced by a hand edit), `diagram.sketch-source` (warning: rows still sourced by a `SKETCH:`), `approval.sketch-source` (approval refuses `SKETCH:` sources); stage 3 adds `diagram.state-initial`, `diagram.state-reachable`, `diagram.state-exit` (the three run on the business view too; a dead end named in an open row of the diagram's `open-questions` makes `diagram.state-exit` a warning, via `states.question_texts` / `names_state`), `diagram.glossary-term` (warning), `diagram.message-order` and `diagram.multiplicity` (domain model: `Multiplicity` empty or `<from> : <to>`); `diagram.table` (a table is missing or malformed), `diagram.picture.export` (one picture; `diagram.picture.timeout` when the renderer timed out, after which the remaining pictures are not attempted); the CLI also reports `diagram.create`, `diagram.file`, `diagram.render`, `diagram.config`, `diagram.io`, `diagram.setup`, `diagram.pictures`, `diagram.renderer.drawio`, `diagram.renderer.mmdc`, and for the new commands `diagram.diff` (difference shown, nothing written), `diagram.import` (applied) and `diagram.promote`. This is the full list at 1.9.0. Warnings are `unverified`. `render` rebuilds the `.mmd` and `.drawio` files and the `diagram` section every time but keeps the positions of vertices (and edge waypoints) already in the draw.io file, colours set by hand (fill, stroke, font, gradient, opacity; not the writer's own colours of a kind) and the file's other pages (a `.drawio` with several pages is read from the first page whose cells carry a `zavisha_id`, else the first page; `diff` names the others); other hand edits are brought back with `/diagram:import`, otherwise `diagram.rendered` reports them (a `.drawio` is compared by content, not bytes). Mermaid ids that are flowchart keywords (`end`, `style`, `class`, `classDef`, `click`, `subgraph`, `graph`, `flowchart`, `direction`, `linkStyle`) get a `_` suffix, and `#` in labels is escaped as `#35;` before the other entities.
- **Commands (stage 2)**: `diagram.py diff FILE` (prints the difference, writes nothing), `import FILE --apply [--by ROLE] [--expect N]`, `promote SKETCH --type T --slug S`; `--into ARTIFACT.md --view business|tech` names the target of a file with another name. Skills: `/diagram:import`, `/diagram:promote`.
- **Builder rulings of stage 2** (plan `docs/superpowers/plans/2026-12-11-diagram-plugin-stage2.md`):
  1. Hand layout is kept: `render` reuses the geometry of vertices (and waypoints of edges) already in the view's `.drawio`; only new elements are placed.
  2. `diagram.rendered` compares a `.drawio` by content (ids, labels, kinds, groups, edges); `.mmd` and the `diagram` section stay byte-exact.
  3. View scope: a business file is compared with the business view only, so `Audience: tech` rows are never reported removed; new rows get `Audience` empty (business) or `tech`.
  4. Edge labels are parsed back from the format the renderers write; an absent part leaves the column unchanged.
  5. New ids are slugs of the label (`n-`/`g-` before a digit, `-2`, `-3` for duplicates); new kinds come from the shape, and an unknown shape gets the default kind and the note "kind guessed". Since 1.10.0 an existing box of a `.drawio` redrawn in a shape that names another kind is a `kind` change (see "Shape as kind" below).
  6. Hand-drawn groups: `container=1`, `swimlane`, or dashed with `fillColor=none` around another vertex's centre (dashed is `boundary`); membership by `parent`, else the smallest box. Both look-ups go through a grid over the page (`diagram_read_drawio._Grid`, squares the median box side) that hands out only nearby boxes, so a file with thousands of dashed boxes reads in a fraction of a second; the answer is the one a full comparison gives (a test compares the two).
  7. Name matching only when the file has no `zavisha_id` at all, and only for unique labels; otherwise "ambiguous, not matched".
  8. `diff` writes nothing; `import --apply` applies after the skill's single question.
  9. The target artifact is inferred from `<stem>.<business|tech>.<drawio|mmd>`; another name needs `--into` and `--view`.
  10. Sketch import takes `.mmd` only and replaces the Mermaid block (a `.drawio` for a sketch is refused).
  11. `diagram.sketch-block` fails when the sketch's Mermaid cannot be parsed.
  12. `promote` creates a diagram whose rows cite `SKETCH:<path>` and `inputs: [<sketch>]`; the sketch is unchanged and the rows block approval.
  Edits are recorded in `knowledge/diagrams/edits.md` (`Id | Date | File | Change | By`, `By` a role): every applied change, new elements first (their rows get `Source: EDIT-NNN`), then renames, moves, removals, relabels and reconnects (their rows keep their Source); an approved diagram changed by import becomes a new draft (`approval.bump_minor`). `.bpmn` is refused until a later stage.
- **Default sections (stage 4, release 1.11.0)**: `diagram_host.py` holds one adapter per host type (process model, `domain.md`, interface spec, as-is, solution concept) that maps the host tables to a `Diagram` and keeps, for every node and edge, the host row it came from; `render_host` writes the generated section and the `.mmd`/`.drawio` files (and pictures), and `analyst_check.py` and `architect_check.py` call it; `section_current` is the read-only check (`diagram.section-current`) that `gates.run_b1` uses. `diagram_host_import.py` writes `/diagram:import` changes of a host file back into the host rows, sharing the `edits.md` register helpers of `diagram_apply.py`. Every generated file names its host: `%% zavisha-host: <path>#<key>` on the first line of a `.mmd`, the `zavisha-host` attribute of `<mxfile>` and the id `zavisha-host:<path>#<key>` of the diagram's `<diagram>` page in a `.drawio` (the page id survives a draw.io save that rebuilds `<mxfile>`, and is set on the diagram's own page, never on a page `render` kept). The host's own render and `section_current` pass the diagram type to `same_content`, so a box redrawn as another kind (shape as kind, below) is protected as in a standalone diagram; host import lists that `change kind` line and writes nothing for it. Config key `diagrams.sections` is `required`, `suggested` (also when missing) or `off`; `/zavisha:doctor` has the row `doctor.diagram.sections`. Design: `docs/superpowers/specs/2026-12-14-diagram-default-sections-design.md`.
- **Shape as kind** (1.10.0, owner 2026-12-15): `diagram_read_drawio.shape_of` reads a box's shape without its colour (`arcSize=50` round, `shape=cylinder3` cylinder, `strokeWidth=3` thick, `double=1` double, a plain or rounded rectangle `rect`; two marks or another draw.io shape such as `ellipse` give "", unclear) into `ImportedNode.shape`. `shape_kind(type, shape, drawn_kind)` gives the kind that shape names when it differs from the shape the writer drew for `drawn_kind` (`shape_kinds`, `rect` the type's default kind); never for a type with one kind (`domain-model`), `sequence`, or an unclear shape. `diff_view` compares with the box's `zavisha_kind` (the table kind for a box without it), so a file not rendered again after a kind change in the table takes nothing back; a different kind is a `Change("kind", "node", ...)` `change kind node X: a → b` whose row carries the kind with any rename or move of the same box, and `_edit_tables` edits `Kind`. `same_content(..., diagram_type)` counts such a shape as content, so `diagram.rendered` reports it and `render` refuses to overwrite it (a box without `zavisha_kind` is not compared so). A colour never changes a kind; `.mmd` shapes and groups stay layout. Rejected: Mermaid brackets (`((…))` is read as a rectangle, so a shape there is not clear) and colour as a kind (colours stay in the `.drawio`, 1.9.4).
- **Role colours** (1.9.5, owner 2026-12-14): `diagram_types.ROLE_COLOURS` holds the four colours of the owner's example, fill and stroke, used by the draw.io styles and by Mermaid `classDef`/`style` lines: gate `#fff2cc`/`#d6b656` (a group of kind `group`; a process gateway), human decision `#dae8fc`/`#6c8ebf` (`actor`, `person`; a process `user-task`), external `#f5f5f5`/`#666666` (`external`) and result `#d5e8d4`/`#82b366` (a `final` state; a process `end`). A trust boundary and the other kinds have none; a Mermaid sequence diagram has no classes, so there only the draw.io actor is coloured. Every draw.io box records the kind it was drawn as (`zavisha_kind`); `render` treats the colour keys of that kind's style as the writer's and every other colour as a hand colour, which wins (Ruling of 1.9.4). So a role colour is not carried to a new kind, and a hand colour that matches another kind's role (draw.io's palette holds these colours) is kept. In a file without `zavisha_kind` (before 1.9.5) only the old grey of `external` and the `none` of a group count as the writer's.
- **Mermaid ids** (checked with `mmdc`, mermaid 12.4.1): the reserved-id lists of `diagram_mermaid` (`RESERVED_IDS`, `STATE_RESERVED_IDS`, `CLASS_RESERVED_IDS`, `SEQUENCE_RESERVED_IDS`) cover every word of the lexer that fails as an id; such an id gets a `_` and the readers take it off. `any_mid` writes ids of free text (the process steps of `bpmn.py`): an id of letters, digits, `_` and `-` as the flowchart writer does, any other escaped so two ids never meet.
- **Pictures**: config key `diagrams.pictures` is `auto` (draw.io Desktop if found, else `mmdc`, else none) or `off`; a missing key behaves as `auto`. draw.io Desktop exports with `draw.io --export --format png|svg --output <out> <in.drawio>`; `mmdc` (mermaid-cli) is the fallback and the only renderer for a sketch. Rendering is local and installs nothing. `/diagram:setup` finds the renderers, asks one question and writes only `diagrams.pictures` through `diagram.py setup --pictures auto|off`. `/zavisha:init` offers it when the plugin is installed, `/zavisha:upgrade` mentions it in "What next", and `/zavisha:doctor` has the row `doctor.diagram.pictures` (skipped without the plugin).
- **Privacy**: rendering never calls the network. Checked at release 1.4.0: the `privacy` plugin has no output check. `plugins/privacy/scripts/anonymize.py` takes one input file and `--out` (`core/zavisha_core/anonymize.py`, `run(src, out, ...)`), and `raw_guard.py` only blocks the agent from `raw/`; nothing scans `knowledge/`, so `knowledge/diagrams/` (the `.mmd` and `.drawio` files included) is not covered, like the other outputs. This is an open gap, listed in the 1.4.0 changelog; the privacy plugin was not widened.

## Prototype plugin

`plugins/prototype/` makes clickable, disposable prototypes as evidence for requirements. Skills: `guide` (read-only pointer, the only model-invocable one), `brand`, `mockup`, `build`, `share`, `debrief` (all five `disable-model-invocation: true`, started only by the user typing the command). No hooks. The plugin can be installed per project (`--scope local` or `project`). It is not `/zavisha:prototype`, the engineer's idea-check in the zavisha plugin. The checks live in `core/zavisha_core/prototype.py` (vendored like the rest of core); the CLI is `plugins/prototype/scripts/proto.py` (`uv run --script`, project root from `--root`, else `$CLAUDE_PROJECT_DIR`, else the current directory):

| Command | What it does |
| --- | --- |
| `proto.py new "<title>"` | creates an `explore` change record and prints its directory |
| `proto.py check <app_dir> --screens <screens.yml>` | prints one table row per check |
| `proto.py serve <app_dir> [--port 8765]` | serves the app on `127.0.0.1` only and prints the address |
| `proto.py source (-\|sources/<file>.md)` | anonymises demo notes from standard input at the project's `privacy.level` and registers them as `S-NNN` (kind `notes`, one `page: 1` marker when they have none), or registers an already anonymised file |
| `proto.py brand -` | writes `prototype/brand/` from JSON on standard input; a second call for the same source changes only the named tokens |
| `proto.py brand-picture` | saves a picture of the recorded address as `prototype/brand/source.png` |
| `proto.py brand-check` | prints one table row per check of the look |
| `proto.py debrief <S-NNN> --ref proto/<slug>` | creates `prototype/debrief/<S-NNN>/` with `findings.md` and the `screens.yml` of the shown commit; never overwrites |
| `proto.py shots <S-NNN> <screen-id>...` | saves `screens/<id>.png` from the shown commit (`git archive` into a temporary folder, no branch switch) with the Chrome or Edge of this machine; every host but `127.0.0.1` is blocked |
| `proto.py debrief-check <S-NNN>` | prints one table row per check of the record |
| `proto.py publish-setup <project> --ref proto/<slug>` | checks the committed prototype, creates an empty Cloudflare Pages project, records it and prints the command for the password |
| `proto.py publish <project> --ref proto/<slug>` | deploys the committed prototype behind the password, records the address and runs the check without a password |
| `proto.py verify <project>` | repeats that check for every recorded address |
| `proto.py take-down <project> --confirmed` | deletes a recorded project at Cloudflare and checks that its addresses stopped answering |
| `proto.py published` | lists `prototype/deployments.yml` |

Exit codes: `0` all passed, `1` a check failed, `2` error or refusal (message on stderr). `serve` refuses (exit `2`) an `<app_dir>` outside the project root, an HTML file without the illustration marker, and a busy port.

Check ids:

- `prototype.screens.ids`: screen ids are `a-z`, `0-9`, `-` and unique.
- `prototype.screens.sources`: every screen has an existing `source` or is marked `assumption`.
- `prototype.marker`: every HTML file has the `data-zavisha-prototype` attribute inside an HTML tag (an occurrence only in a comment or in text does not count). The check looks only for the attribute; the visible marker text ("PROTOTYP – ilustracja, nie gotowy system" / "PROTOTYPE – illustration, not a finished system") comes from the skill.
- `prototype.mock-data`: `data/*.json` (the only files it reads) holds no real-looking personal data: no PESEL, NIP, REGON, IBAN or card number with a valid checksum, no phone number, and no e-mail address outside `example.com`, `example.org`, `*.test` and `*.invalid`; values are never printed.

Check ids of the client's look (`plugins/prototype/scripts/proto_brand.py`):

- `prototype.brand.tokens`: `tokens.json` (W3C Design Tokens format) holds every token with a plain value and the place where it was read. Values come from a foreign page, so only colours, lengths, numbers, font names and one shadow are accepted; no `url()`, no import.
- `prototype.brand.css`: `tokens.css` is what the script writes from `tokens.json`.
- `prototype.brand.contrast`: text pairs reach 4.5:1.
- `prototype.brand.notes`: the generated part of `brand.md` is current, its sections are filled in, no personal data.
- `prototype.brand.picture`: a picture of the page (private addresses are refused).

`references/read-styles.js` reads computed styles in the browser. An external extractor is not used: it needs the owner's choice of tool and version first. The names in `proto_brand.TOKENS` must match `templates/app/tokens.css` (tested).

Check ids of a demo record (`plugins/prototype/scripts/proto_debrief.py`):

- `prototype.debrief.findings`: `DF-NN` ids are unique, the kind is `observed`, `client-said` or `open-question`, the screen is in the shown map or `-`.
- `prototype.debrief.quotes`: a finding from the demo cites this source with a verbatim quote that stands in it (`quotes.check_quotes`).
- `prototype.debrief.assumptions`: every assumption of the shown map has one result; `confirmed` and `rejected` need a finding from the demo on that screen, `open` an open question on it.
- `prototype.debrief.screenshots`: every screen a finding names has a picture. It cannot tell whether the picture shows the state the finding is about.
- `prototype.debrief.personal-data`: no e-mail, phone or id number in `findings.md`; names of people are not detected.

Publishing (`plugins/prototype/scripts/proto_publish.py`, user steps in `references/publishing.md`):

- `templates/worker.js` runs in the advanced mode of Cloudflare Pages and holds every file of the app; the only static file is a neutral page. Pages can answer with static files when a function does not run, and it was not possible to confirm from the documentation what happens at the daily limit of the free plan, so nothing of the prototype may be static.
- Basic Auth against the secret `PROTOTYPE_PASSWORD`; missing or under 12 characters answers 503. Every answer has `X-Robots-Tag: noindex` and `Cache-Control: no-store`. No limit on attempts.
- `wrangler` is pinned (`proto_publish.WRANGLER`), called through `npx --yes=false` (not `--no`: npx then drops the package name) unless `--allow-wrangler-download` is given, with the scrubbed environment of `child_env` plus `CLOUDFLARE_*`. It always runs from the bundle folder: `wrangler` started by an AI agent for a new project in a folder without `_worker.js` deploys that folder to Workers as a public site (read in the source of 4.171.1, `delegate-to-workers.ts`). Check this again when you raise the version.
- States in `deployments.yml`: `created`, `deploying` (saved before the upload; the address may be unknown), `live`, `deleting` (deleted at Cloudflare, an address not yet seen to be gone), `taken-down`. Only the last one closes a project.
- Check ids: `prototype.publish.project`, `.password`, `.deployed`, `.locked` (only 401 from this worker with `noindex` passes), `.deleted`, `.gone`, `.recorded`.
- Tests run the worker under Node and replace `wrangler` and the network with fakes. A real deployment needs a Cloudflare account and is a manual check.

`/zavisha:doctor` shows `doctor.prototype.browser`, `.analyst`, `.publishing` and `.published`, only as information (`passed` or `skipped`).

File layout and branches:

| Path | Branch | Written by |
| --- | --- | --- |
| `prototype/screens.yml` (screen map: `id`, `name`, `purpose`, `source`, `assumption`) | `change/<slug>` | `build` |
| `prototype/mockups/<screen-id>.html` and `.md` (sketch and field table) | `change/<slug>` | `mockup` |
| change record in `.zavisha/changes/` | `change/<slug>` | `proto.py new` |
| `prototype/brand/` (`tokens.json`, `tokens.css`, `brand.md`, `source.png`, a logo) | `change/<slug>` | `brand` |
| `prototype/deployments.yml` (published projects, addresses, commits, state) | `change/<slug>` | `proto.py publish-setup`, `publish`, `take-down` |
| `prototype/debrief/<S-NNN>/` (`findings.md`, `screens.yml`, `screens/<id>.png`) and the source in `sources/` | `change/<slug>` | `proto.py source`, `debrief`, `shots` |
| `prototype/app/` (static app with a hash router, `data/`, marker) | `proto/<slug>`, made from `change/<slug>` | `build` |

The split keeps the requirements material (screen map, mockups, change record) on the feature branch, where it can be merged with the change, and the throw-away app on its own branch. Never merge a `proto/<slug>` branch into `main` or `master`, and no skill offers to: a prototype is evidence, not a first version of the product, and the real build starts from the spec.

Vendoring: the change record template `plugins/prototype/templates/change/change.md` is copied from `plugins/zavisha/templates/change/change.md` by `scripts/sync_core.py` in the group `sync.prototype.change-template`; `sync_core.py --check` (part of the full check) fails on drift. `tests/test_prototype_plugin.py` pins the plugin's layout and `tests/test_prototype_skill_text.py` the skill text. The skills have eval cases under `plugins/prototype/evals/` (series and attestation are the owner's step); the plugin is also listed by `scripts/install.ps1` and `scripts/update.ps1`.

## Releases and versions

- The version of a plugin is set in two places that must match: `plugins/<p>/.claude-plugin/plugin.json` and its entry in `.claude-plugin/marketplace.json` (`tests/test_manifests.py` checks this). Plugins are versioned together: a release moves the marketplace and every plugin to the release version, also the plugins that only follow it (the exceptions are `diagram` and `prototype`, which have their own version lines from 0.1.0); `CHANGELOG.md` says which plugins changed.
- Record every release in `CHANGELOG.md` under a `## [x.y.z]` heading, with `Added`, `Changed`, `Fixed` and `Removed` subsections in the Keep a Changelog style.
- Current release: 1.21.1 for `zavisha`, `analyst`, `architect`, `privacy` and `publish`; `diagram` is at 0.9.6 and `prototype` at 0.1.20. 1.21.1 fixes the click check (a background-task notification after the click no longer cancels a flag decision or an approval of unchanged files) and no skill text. 1.21.0 adds consequence flags (`knowledge/analysis/flags.md`, `flags.py`, `/zavisha:flags`, the `flags.*` gate rows, `flags.gate`); fifteen skill texts changed, of which `start`, `flags` and `interview-transcript` were evaluated (series v1200-flags and v1200-start-flags-r2, all three meet the bar). 1.20.0 adds reference reviews (`/analyst:reference-review`, `FEA-` features with `seen`/`described`/`guess` certainty and the client's `pending`/`want`/`change`/`reject`/`unknown` decision, later rounds as `<slug>-2.md`, the B1 checks `analysis.feature-certainty`, `analysis.reference-decision` and `analysis.reference-as-source`, one new standing rule and one B2 rule, gate mutations M28-M30 (30 in total); it never logs in, books or pays, and does not catch a vendor page that is in no review); `diagram` and `prototype` move only because they vendor the changed core, and the new skill was evaluated in series v1200-reference-review-r2 (17 of 18 runs passed, no critical failure, after four grading conditions were corrected following the first series). 1.19.0 adds web pages as sources (`/analyst:source-import <https address>`, `web_import.py` with `fetch` and `capture`); `diagram` and `prototype` move only because they vendor the changed core, and the changed source-import text and its two new eval cases were evaluated in series v1190-source-import (7 cases, 18 of 21 runs passed, no critical failure). 1.18.2 fixes two things in the core of `/diagram:import` (parallel edges of a file without the generated note are matched by label, then order; `apply_difference` refuses a difference whose row changed after `diff`) and no skill text. 1.18.1 fixes `upgrade` on Windows with `core.autocrlf=true`: a managed agent that differs from its template only in line endings is up to date (no diff, no write), and a real change is written in the file's own line endings (`scaffold._agent_change`); the `CLAUDE.md` block was already safe because `upsert_block` follows the file's line endings. No skill text changed. 1.18.0 changes only the `start` text: the progress log names the model that did the work (`session:<model id>` for the main session, never the configured tier) and the `explore` stage starts with one read-only reconnaissance subagent when `subagents: true`; two new cases, `recon-subagent` and `honest-log`, evaluated in series v1180-start. `diagram` 0.9.0 (released alone) adds the type router of `draw` (see "Type router of `draw`" under Diagrams), evaluated in series v0903-draw-router. 1.17.1 fixes two checks: the prototype marker is read with an HTML parser (`prototype.check_markers`) and a cut-off judge answer is an `error` (`judges.parse_verdict`). 1.17.0 adds the optional `first-version` section of `product.md` (`MVP-` rows with release, decider and source) and `proposed-first-version` of problem files, the knowledge check `knowledge.first-version-source` (`knowledge_checks.check_first_version`), and first-version rules in `problem-frame`, `user-stories`, `requirements-spec` and `artifact-review`, with one new case each (evaluation: pending). 1.16.0 adds the `problem-and-goal` section of the change record, the gate check `change.problem-goal` (`changes.check_problem_goal`, run on change records) and the `start` step that fills it before the solution, with the case `solution-first`, evaluated in series v1160-start-build (`prototype:build`) and v1161-start (`start`). 1.15.0 adds goal questions (reversed questions) to `/analyst:interview-plan` and its case `valid-goal-questions`, evaluated in series v1150-interview-plan. 1.14.0 writes the explanatory sentences of templates (`paragraphs` table of `pl.yml`, `i18n.template_paragraphs`), the change record, `dor.md`/`dod.md` (new `change.py phase-files`) and the names of generated draw.io pages in the content language; the `start` and `init` texts changed and were evaluated in series v1131-start-init (`init`) and v1132-start (`start`). 1.13.0 closes the stage 4 follow-ups (`_remove_leftovers`, no pictures for an approved host, emphasis kept by host renames, `_mark_drawio` independent of attribute order) and changes the text of the six host skills (the approved-host `diagram.render` warning); they and `import` (new case `valid-host-kind`) were evaluated in series v1111-diagram-minors. 1.12.0 writes template titles, section headings and generated diagram sections in the content language (`i18n.localize_template`, `i18n.text`, `config.project_language`); no skill text changed. 1.11.0 (stage 4, default sections) changes nine skills: eight were evaluated on their current text (series v1100-diagram-sections, v1101-diagram-sections); `import`, which also carries the 1.10.0 `change kind` text, was evaluated again in series v1110-diagram-import. The owner attested every skill at 1.11.0 / 0.5.0 / 0.1.8. In 1.10.0, `diagram` 0.4.0 changed the `import` text (the `change kind` line) and the `draw` text (the `c4-container` columns), evaluated in series `v1100-diagram`.
- Smoke test before a release: in a throwaway git repository outside this checkout, on a new branch, run `/zavisha:init` (default answers), then `/zavisha:start` for a tiny change, then `gate.py run knowledge/domain.md`. For the analyst chain, in a second throwaway repository (without `/zavisha:init`, to check that the plugin works without the core), run `/analyst:source-import`, `/analyst:domain-glossary`, `/analyst:business-rules`, `/analyst:stakeholders` (so that `domain.md#roles` holds a real role) and `/analyst:user-stories` on a synthetic document with default answers, then `analyst_check.py`: no `failed`, the stories file under `knowledge/analysis/user-stories/` has at least one `US-` row, at most 5 chain questions in `assumptions.md`, no `status: approved` anywhere. For the 0.4.0 smoke, in a throwaway repository on a new branch, run `/zavisha:init` with `spec_engine: speckit` and `/zavisha:start` to the specify stage with Spec Kit not installed (the stage ends with a note), then `doctor.py` (no `error`; optional tools missing are `skipped`; the Spec Kit install command is printed), then edit the Zavisha block of `CLAUDE.md` by hand and run `upgrade.py` without `--apply` (it prints a diff and writes nothing: compare checksums before and after). For the 0.5.0 smoke, in a throwaway repository after `/zavisha:init`, copy an approved story file from `tests/fixtures/publish/project/knowledge/` (never write `status: approved` into real files), run `publish.py setup` with a synthetic field list (preview, then `--write`), `fetch-list`, `observe` with synthetic result files and `plan`: every approved unit is `create`, a draft file is `skipped`, nothing is written to a ledger. No tracker is called. Never pass a download flag in a smoke run. For the init smoke, check that `.zavisha/config.yml`, `knowledge/`, the marked block in `CLAUDE.md`, `.claude/settings.json` and `.claude/agents/` exist, and that the change record is in `.zavisha/changes/`.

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

Both scripts are idempotent. Run them for each account that should have the plugins. `install.ps1` installs all seven plugins, `diagram` and `prototype` included (doctor then shows `doctor.diagram.pictures` as `unverified` until `/diagram:setup` runs); `update.ps1` updates only installed plugins and skips `diagram` when it is absent.

## Install scopes

The native form, run in the project directory, one line per plugin (`zavisha`, `analyst`, `architect`, `publish`, `privacy`, and the optional `diagram` and `prototype`):

```powershell
claude plugin install zavisha@zavisha --scope project   # this project, shared with the team
claude plugin install zavisha@zavisha --scope local     # this project, only you
```

Without `--scope` the install is for all your projects (`user`). The marketplace is added once at user level.

Alternative from a Zavisha checkout: `scripts/install.ps1` takes `-Scope user|project|local` (default `user`):

```powershell
pwsh -File <path to Zavisha checkout>/scripts/install.ps1 -Scope project -ProjectDir <project>
```

For `project` and `local`, `-ProjectDir` is required and must be an existing directory. The script runs
`claude plugin install <plugin>@zavisha --scope <scope>` with that directory as the working directory.
It skips a plugin only when `claude plugin list` shows it in the same scope (for `project`/`local` without a
scope field in the listing it never skips). `-DryRun` and `-ConfigDir` work with every scope.
`/zavisha:init` explains the choice and prints the native commands; it never runs them.

At `SessionStart` the plugin prints a one-line hint to run `/zavisha:init` when the project (from
`CLAUDE_PROJECT_DIR`, else the current directory) is a git repository without `.zavisha/config.yml`.

## Full check

```powershell
uv run python scripts/check_all.py
```

Runs, in order: pytest, vendoring drift, i18n lint, skill lint, and eval case coverage. It prints a results table and exits `0` (no failed/unverified/error), `1` (any failed) or `2` (unverified or error). Pass `--no-pytest` to skip the test run. The check is offline and does not run `claude plugin validate`.
