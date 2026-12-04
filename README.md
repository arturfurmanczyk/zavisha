# Zavisha

A spec-driven development workshop for Claude Code: analysis, specification, gates and human approval.

## Status: early preview (0.2.0, first evals only)

Named after Zawisza the Black (Zawisza Czarny), a Polish knight whose name is a byword for reliability: "to rely on someone like on Zawisza". In Claude Code you can refer to the workshop as Zavisha or Zawisza; slash commands use `/zavisha:…`.

Version 0.2.0 is the core MVP: project setup, the three ways of working, gates, traceability, a knowledge base fed from documents, anonymisation and feedback. The evals run so far are early and small (see [docs/evals/2026-12-plan02-early-eval.md](docs/evals/2026-12-plan02-early-eval.md)); treat results as a starting point, not a guarantee. See [CHANGELOG.md](CHANGELOG.md).

## Install (local)

```powershell
git clone https://github.com/furmanczyk/zavisha.git zavisha
cd zavisha
pwsh -File scripts/install.ps1
```

If PowerShell's execution policy blocks the script, run it this way (as above with `pwsh -File`) or use `powershell -ExecutionPolicy Bypass -File scripts/install.ps1`.

### Install scopes

The marketplace is added once, at user level. Each plugin (`zavisha`, `analyst`, `architect`, `publish`, `privacy`) can be installed in one of three scopes; run the command in the project directory:

| Scope | Command | Who gets it |
| --- | --- | --- |
| `user` (default) | `claude plugin install zavisha@zavisha` | you, in all your projects |
| `project` | `claude plugin install zavisha@zavisha --scope project` | the whole team (recorded in the project's `.claude/settings.json`) |
| `local` | `claude plugin install zavisha@zavisha --scope local` | only you, only this project |

`scripts/install.ps1` takes the same choice as `-Scope user|project|local` (with `-ProjectDir` for the last two). `/zavisha:init` explains the scopes and prints the commands; it never runs them.

## Quick start in a project

Open the project in Claude Code, on a clean working tree, then:

1. `/zavisha:init` diagnoses the project, asks at most 5 questions (each with a default; the first is always the content language), shows a preview and, after your yes, writes `.zavisha/config.yml`, a `knowledge/` scaffold, a marked block in `CLAUDE.md`, rules in `.claude/settings.json` and drafts of the project agents in `.claude/agents/`. It never writes on `main` or `master` (create a branch first, for example `git switch -c zavisha/init`) and never overwrites your own content.
2. `/zavisha:start` takes in a change. Two questions (is the solution proven? are the consequences significant?) pick the way of working: `team`, `explore` (idea check) or `full`. It creates a change record in `.zavisha/changes/` and drives the stages (explore, specify, plan, build, review), logging the model used at each one.
3. `/zavisha:gate <file>` runs the quality gate on a knowledge file or a spec change: deterministic checks (B1), a model review (B2) on the full path, and your own comparison with the approved glossary and rules (B3). Fix what it reports, then run it again.
4. `approve`: only you can do this, and the agent cannot. It turns a draft into `approved`.
   - Claude Code in the terminal: type the command in the prompt with the `!` prefix.
   - Claude desktop app or an IDE: there is no `!` mode, so run the command in a terminal (the app's Terminal panel or any shell window).
   - `/zavisha:approve` shows you the exact command for your file and does not run it.

The workshop never sets `status: approved` itself. A guard hook blocks agent edits to approved files and agent shell commands that name the approval script or module; it is a best-effort text match, not a security boundary.

## Which command when

| I want to... | Command |
| --- | --- |
| Set up Zavisha in a project | `/zavisha:init` |
| Start a change and choose how to work on it | `/zavisha:start` |
| Test one risky idea with a throwaway prototype | `/zavisha:prototype` |
| Check an artifact before approval | `/zavisha:gate` |
| See whether every scenario has a task and a test | `/zavisha:trace` |
| Approve a draft (you run it yourself) | `/zavisha:approve` |
| Turn documents into draft knowledge | `/zavisha:ingest` |
| Check the knowledge base for gaps and contradictions | `/zavisha:knowledge-lint` |
| Report a problem with the workshop | `/zavisha:feedback` |
| Write the card and eval cases for a skill | `/zavisha:skill-card` |
| Import a PDF, Word, Excel, PowerPoint or image file | `/analyst:source-import` |
| Anonymise a text file from `raw/` | `/privacy:anonymize` |

`/zavisha:feedback` keeps records locally. Sending (the feedback script's `export --send` step, which the skill runs for you) creates a public GitHub issue on `furmanczyk/zavisha`, under your own GitHub account, and runs only after you say an explicit yes; you can also paste the previewed export into an issue yourself, or not send it.

## Privacy of sources

Put raw documents in `raw/` (ignored by git). The import and anonymisation scripts turn them into text in `sources/`, with stable pseudonyms such as `⟦phone:abcd⟧`; the pseudonym map is kept outside the repository. The agent reads only `sources/`. The `analyst` and `privacy` plugins each add the same hook, so it is active when either is installed; it blocks the agent's attempts to read `raw/`. While `raw/` exists, a `Grep` or `Glob` without a path (or with the project root as its path) is blocked too, because it would search `raw/`: the agent searches `sources/` or another folder instead. Workshop script calls that name `raw/` together with `--root` or `--level` are blocked; run those yourself in a terminal. It is best-effort and does not cover every indirect route (see [docs/development.md](docs/development.md)), so keep sensitive files out of reach on your side too.

See [docs/development.md](docs/development.md) for development, tests and checks. Polish version: [README.pl.md](README.pl.md).
