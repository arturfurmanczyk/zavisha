# Changelog

All notable changes to this project are recorded here. The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/) and versions follow [Semantic Versioning](https://semver.org/). Plugins are versioned together with the marketplace manifest; a plugin whose version is not listed in a release is unchanged.

## [0.2.0]

Plugins `zavisha`, `analyst` and `privacy` move to 0.2.0. `architect` and `publish` stay at 0.1.0.

### Added

New commands in `zavisha`:

- `/zavisha:init`: diagnose a project, agree a configuration with at most 5 questions, explain install scopes and write the scaffold (`.zavisha/config.yml`, `knowledge/`, a marked block in `CLAUDE.md`, rules in `.claude/settings.json`, project agents in `.claude/agents/`) on a feature branch after a preview.
- `/zavisha:start`: take in a change, choose the way (`team`, `explore`, `full`) from two questions, create the change record in `.zavisha/changes/` and drive the stages with the model per stage logged.
- `/zavisha:prototype`: the idea-check way, with the assumption, criterion and budget recorded, a prototype on a separate branch and a draft spec extracted from the result.
- `/zavisha:gate`: quality gate with deterministic checks (B1), a model review through the Claude CLI (B2) and a comparison with approved knowledge (B3), with reports in `.zavisha/gates/`.
- `/zavisha:trace`: traceability matrix of requirement, scenario, task and test, with a per-stage model report.
- `/zavisha:ingest`: turn imported sources into draft knowledge with a source for every claim, open questions and conflict rows.
- `/zavisha:knowledge-lint`: deterministic checks of the knowledge base plus a reading for contradictions.
- `/zavisha:feedback`: local feedback records, an anonymised export preview and signal counts; `export --send` creates a public issue under the user's own GitHub account, runs only after an explicit yes and never sends the same export twice.

New commands in other plugins:

- `analyst`: `/analyst:source-import` converts PDF, Word, Excel, PowerPoint and image files from `raw/` into anonymised Markdown in `sources/`, recorded in `sources/manifest.yml`.
- `privacy`: `/privacy:anonymize` replaces personal and financial identifiers in a text source with stable pseudonyms, with the map kept outside the repository. It never runs at a level weaker than the project's `privacy.level`, and not at all when `privacy.mode` is `never`.
- `analyst` and `privacy` both register a `PreToolUse` hook that blocks agent reads of `raw/` (best-effort), so the guard is active when either plugin is installed.

Other additions:

- Work-model profiles (`ai-native`, `ai-first`, `ai-assist`) and the model tier policy: at most 3 fix rounds, rounds 1 and 2 on the stage's tier, round 3 (after 2 failed rounds) one tier up, then stop and hand over to the human.
- OpenSpec adapter behind a spec-engine contract.
- Early eval cases for the new skills (`docs/evals/2026-12-plan02-early-eval.md`).

### Changed

- Documentation: quick start in a project, a "which command when" table and install scopes, in English and Polish.
- `/zavisha:approve` reads the current gate report (human gate B4): an open critical finding blocks; a report without B1 checks, with a B1 check that is `error` or `unverified`, or without its gate path counts as no gate (`unverified`). The project root is the nearest `.zavisha/config.yml` (else a `knowledge/` folder holding the file); without one it stops and writes nothing. Spec changes (`change.md`, OpenSpec `proposal.md`) carry the Zavisha frontmatter so they can be approved.
- Gate B1 checks a change record (`.zavisha/changes/<dir>/change.md`, used when there is no spec engine): its frontmatter and the version check, so it can reach a passing gate. The change templates start with `sources: []`, and an approved artifact may not keep a placeholder `owner` such as `TBD`.
- Gate B2: a judge other than `claude`, or `models.sensitive_tasks: local`, is `unverified` ("judge not available"); no cloud judge is called instead. `/zavisha:init` offers only the implemented options.

## [0.1.0]

First preview: the marketplace skeleton, shared core library vendored into each plugin, the human-only `/zavisha:approve` with its `PreToolUse` approval guard, and `/zavisha:skill-card`.
