# Zavisha

A spec-driven development workshop for Claude Code: analysis, specification, gates and human approval.

## Status: 1.31.9 (requests for proposal and offers)

Named after Zawisza the Black (Zawisza Czarny), a Polish knight whose name is a byword for reliability: "to rely on someone like on Zawisza". In Claude Code you can refer to the workshop as Zavisha or Zawisza (it always answers as Zavisha); slash commands use `/zavisha:…`.

Version 1.31.9 says in a block message how to get through.

Version 1.31.8 reads a Git Bash folder such as `/c/...` in that command.

Version 1.31.7 lets the command you approved with a click name its own repository.

Version 1.31.6 makes agents mark `product.md` and `domain.md` as AI-generated when they write there.

Version 1.31.5 tells agents at session start how to write commands the merge guard can read.

Version 1.31.4 lets the guard pass a read-only branch listing and a plain push of a work branch from another folder.

Version 1.31.3 makes the guard stop a push that git config would send to main or master.

Version 1.31.2 lets the guard pass a push of a work branch from another folder when the target is written out, and tells a session to read task outputs with the Read tool.

Version 1.31.1 lets the guard pass harmless git commands it used to stop (a preview of a merge, a commit message in a longer command, a merge into a work branch in another folder) and closes several ways to push main or outlast the guard.

Version 1.31.0 adds to `estimate` `/estimate:rfp` and `/estimate:compare-offers`, a request for proposal for several firms and a comparison of their offers, and `/estimate:offer`, the offer of a software house to its client. See "Requests for proposal and offers" below. The skills `rfp`, `compare-offers` and `offer` are evaluated and attested for 0.4.0.

Version 1.30.1 lets agents read the outputs of their own background tasks and closes gaps in the guard's check for plain reads, through which a specially written command could run an approval without your click.

Version 1.30.0 adds the optional plugin `release` 0.1.0: `/release:setup`, `/release:prepare`, `/release:accept` and `/release:ship` lead one release from finished code to production, and a person runs every production command. Its skills met the bar in evaluation and are attested for 0.1.0; their text has not changed since.

Version 1.29.2 removes more false blocks of the guard: a simple `$( )` inside a string and PowerShell variables that are not invoked no longer stop a harmless command.

Version 1.29.1 makes the guard block fewer harmless commands: text written to a file with a heredoc and reading the approval script no longer stop it.

Version 1.29.0 lets you ask for the gate twice on an important document: the judge runs two times and the findings are joined.

Version 1.28.2 lets the guard delete another branch on the server while `main` is checked out, for example after a merged pull request.

Version 1.28.1 makes the B2 judge write in the project's language, gives clearer gate and judge messages, dates new knowledge files and accepts openspec change files as sources.

Version 1.28.0 (`estimate` 0.3.0) adds the hours you worked for pay-as-you-go clients: `/estimate:hours` records them in a month against an optional pool and warns before the pool runs out, and `/estimate:work-report` makes the Word and Excel report for the invoice once you close the period by a click. A project that uses the work log needs all its plugins at 1.28.0. The estimate skills `hours` and `work-report` are evaluated and attested for 0.3.0. `/estimate:market-rates`, also in 1.28.0, collects market rates from public pages and reports, keeps the source of each and computes the lowest, typical and highest, and nothing is taken without your click. `/estimate:effort` and `/estimate:past-work` ask for each specialisation a mode (without AI, with AI's help as `+ai`, or AI-Native as `+native`), and an estimate can compare up to three scenarios of such modes side by side. `diagram` (0.9.14), `prototype` (0.4.6) and `legal` (0.1.4) move only because they vendor the changed core.

Version 1.27.0 (`estimate` 0.2.0) adds `/estimate:past-work`: it prices finished work from the git history, documents and files, with hours per specialisation that you confirm and an Excel file for your own rates. `/estimate:effort` now chooses specialisations too. A project that adds its own specialisations needs all its plugins at 1.27.0. The estimate skills `effort` and `past-work` were evaluated in 1.28.0 and attested for 0.3.0. `diagram` (0.9.13), `prototype` (0.4.5) and `legal` (0.1.3) move only because they vendor the changed core.

Version 1.26.2 fixes the "Described as" column of `/legal:brief`, which the script now fills from the recorded sources. It also warns at the Word export about what to check, and `legal` is now installed on request (`legal` 0.1.2). `brief` still does not meet the evaluation bar (42%).

Version 1.26.1 fixes the `estimate` plugin (0.1.2) after its first trial on a real project, from the hours to the Word and Excel files of a third round: the hours are shown in the conversation before you confirm them, amounts are asked about before the approval, and the exported files use the content language throughout. The changed skills were evaluated again (`cost-case` 92%, `effort` 92%, `revise` 100%, series v0101-cost-case, v0101-estimate and v0101-revise-regrade). `diagram` (0.9.11), `prototype` (0.4.3) and `legal` (0.1.1) move only because they vendor the changed core.

Version 1.26.0 (`diagram` 0.9.10, `prototype` 0.4.2, `estimate` 0.1.1) adds the optional `legal` plugin 0.1.0: `/legal:review`, `/legal:brief` and `/legal:answer`; see "Legal questions" below. It gives no legal opinion. The other plugins change because they vendor the changed core.

Version 1.25.0 adds the `estimate` plugin 0.1.0: `/estimate:effort` estimates hours per role, `/estimate:cost-case` writes the internal decision document and exports Word and Excel files, and `/estimate:revise` opens a new round after feedback. Existing projects run `/zavisha:upgrade` once before they store rates. The skills were evaluated (`cost-case` 100%, `effort` 94%, `revise` 100%, series v0100-estimate-regrade; for `effort` and `revise` after three grading conditions were corrected, on the same answers). `diagram` (0.9.9) and `prototype` (0.4.1) move only because they vendor the changed core.

Version 1.24.0 (`prototype` 0.4.0) adds `/prototype:brand`: it reads colours, fonts and shapes from the client's page or files into `prototype/brand/`, and `/prototype:build` uses them. Evaluated: `brand` and `build` 92%, `guide` 83% (series v1240-prototype and v1240-prototype-r2).

Version 1.23.0 (`diagram` 0.9.8, `prototype` 0.3.0) lets `/prototype:share` publish a prototype behind a password on the user's own Cloudflare Pages account, check that nothing opens without the password, record the deployment and take it down. It was tested with a stand-in for Cloudflare, not with a real account; `share` was evaluated in series v1230-share-r3 (94%). `diagram` moves only because it vendors the changed core.

Version 1.22.0 (`diagram` 0.9.7, `prototype` 0.2.0) adds `/prototype:debrief`: notes from a prototype demo become findings with quotes and screen pictures, checked by a script and handed over to the analyst skills. `debrief` was evaluated in series v1240-prototype-r2 (100%). `diagram` moves only because it vendors the changed core.

Version 1.21.0 (`diagram` 0.9.5, `prototype` 0.1.19) adds consequence flags and `/zavisha:flags`; see "Consequence flags" below. `diagram` and `prototype` move only because they vendor the changed core.


Version 1.20.0 (`diagram` 0.9.4, `prototype` 0.1.18) adds `/analyst:reference-review`: one slice of an existing product in `knowledge/analysis/references/<slug>.md`, with each feature (`FEA-`) marked `seen`, `described` or `guess` and the client's decision (`pending`, `want`, `change`, `reject`, `unknown`) recorded; later rounds are `<slug>-2.md`. New B1 checks `analysis.feature-certainty`, `analysis.reference-decision` and `analysis.reference-as-source` ensure a row citing a reference source cites a `FEA-` decided `want` or `change`. The new skill was evaluated in the series v1200-reference-review-r2 (6 cases, 17 of 18 runs passed, no critical failure); the first series had passed 11 of 18, after which four grading conditions were corrected and the skill text was left unchanged. It never logs in, books or pays, and it does not catch a vendor page that is in no review. `diagram` and `prototype` move only because they vendor the changed core.

Version 1.19.0 (`diagram` 0.9.3, `prototype` 0.1.17) lets `/analyst:source-import <https address>` import a web page as a source `S-NNN`: the page is fetched by the new `web_import.py` script (only http/https, local and private addresses refused also after redirects, 20 s / 5 MB / 5 redirects, no cookies, stops on 401/403/429 or a bot check) or registered by `capture` from a page read in a browser, with the original in `raw/web/` and the copy in `sources/S-NNN/S-NNN.md`; names in web pages are not masked at level `rules`. The changed source-import text and two new eval cases were evaluated in series v1190-source-import (7 cases, 18 of 21 runs passed, no critical failure). `diagram` and `prototype` move only because they vendor the changed core. Version 1.13.0 (`diagram` 0.7.0, `prototype` 0.1.10) closes the stage 4 follow-ups: a solution concept switched back to a hand-written diagram loses the generated files it no longer draws (files holding edits are kept and named), an approved host gets no new pictures until a new draft, `/diagram:import` keeps a renamed cell bold or italic, and the six skills that draw their own diagram explain the warning of an approved file that is not redrawn. Those six skills and `/diagram:import` were evaluated again (series v1111-diagram-minors, all seven meet the release bar), and an evaluation series now grades a re-run answer again instead of keeping the old verdicts. Version 1.12.0 (`diagram` 0.6.0, `prototype` 0.1.9) writes the titles and headings of new files and the generated diagram sections in the project's content language: a project with `language: pl` gets `# Wiedza dziedzinowa`, `## Słownik pojęć`, `Brak danych.` and `### Widok biznesowy` instead of the English ones; ids, column names and section markers stay English, and generated sections written in English by an earlier version still pass. No skill text changed. Version 1.11.0 (`diagram` 0.5.0, `prototype` 0.1.8) lets six skills draw their own diagram from the tables they fill, whenever their check script runs and without the `diagram` plugin: `/analyst:process-model` (a flowchart next to the BPMN file), `/analyst:business-rules` (one state diagram per object), `/analyst:domain-glossary` (a domain model from a new `relations` table), `/architect:as-is-architecture` (data flows with trust boundaries), `/architect:solution-concept` (C4 containers) and `/architect:interface-spec` (a sequence). A diagram never holds a fact of its own; `/diagram:import` writes edits made in draw.io back into the host tables, `diagrams.sections` (asked by `/diagram:setup`, shown by `/zavisha:doctor`) makes a missing or stale diagram a warning, a failure or nothing, and picture export now finds the files of these diagrams. The nine changed skills were evaluated (series v1100-diagram-sections and v1101-diagram-sections) and met the release bar; eight of them have the same text in this release, while `/diagram:import` now also carries the 1.10.0 `change kind` line and was evaluated again (series v1110-diagram-import, 93% with the skill, 0% without); the owner attested every skill at this release. All attestations are to be renewed by the owner at 1.11.0 / `diagram` 0.5.0 / `prototype` 0.1.8. Version 1.10.0 (`diagram` 0.4.0, `prototype` 0.1.7) lets `/diagram:import` take a box redrawn in draw.io in another shape (round, cylinder, thick or double border, plain rectangle) as a change of its kind: `diff` shows `change kind node X: process → store`, applied after the same single click and recorded in `knowledge/diagrams/edits.md`; a colour alone never changes a kind, and `render` refuses to overwrite such an edit before it is imported. `/diagram:draw` lists the `c4-container` table columns in their order. The changed `import` and `draw` skill texts need a new evaluation series and the owner's attestation. Version 1.9.5 (`diagram` 0.3.5, `prototype` 0.1.6) gives diagrams the role colours of the owner's example (gate amber, human decision blue, external grey, result green) in draw.io and Mermaid while colours set by hand still win, reads a large `.drawio` with thousands of dashed boxes in a fraction of a second instead of seconds, writes the state-machine and sequence ids that real Mermaid refuses (such as `default` or `accTitle`) in an escaped form, and writes process step ids with the shared, `mmdc`-checked writer; no skill text changed. Version 1.9.4 (`diagram` 0.3.4, `prototype` 0.1.5) keeps colours set by hand in a `.drawio` when the diagram is rendered again, reads a `.drawio` with several pages from the diagram's page and keeps the other pages, and records every applied import change (not only new elements) in `knowledge/diagrams/edits.md`; no skill text changed. Version 1.9.3 (`diagram` 0.3.3, `prototype` 0.1.4) writes Mermaid ids that real Mermaid cannot parse (such as `end-user` or `graph-db`) in an escaped form that the readers take off again, makes a composite state in a state-machine `.mmd` a group that import leaves out (a transition to it is `not applied`, as in a `.drawio`), keeps the technology of a copied `c4-container` box and tightens one `draw` eval case; no skill text changed. Version 1.9.2 (`diagram` 0.3.2, `prototype` 0.1.3) splits the diagram import code into smaller modules with no change in output, and fixes small import faults: a lone `;` line in a flowchart `.mmd` no longer stops the reader, groups of the same name in a type without groups give one `not applied` line, and an edge drawn to such a group is named by its label; no skill text changed. Version 1.9.1 (`diagram` 0.3.1, `prototype` 0.1.2) fixes two `diagram` checks: a state named like an `Owner` or `Status` value of an open question no longer counts as named by it, and import refuses a multiplicity with one side missing instead of taking it in. Version 1.9.0 moves the `diagram` plugin to 0.3.0: `/diagram:draw` now also draws `c4-container`, `state-machine`, `domain-model` and `sequence` diagrams (each with its own tables, a business and a technical view, and new checks for the initial state, reachability, exits, glossary terms and message order), and `/diagram:import` and `/diagram:promote` work for the first three; a sequence diagram is render only. The five core plugins only follow the version and `prototype` moves to 0.1.1 with the updated vendored core. The changed `draw`, `import` and `promote` skills were evaluated again (series v190-diagram and v190-diagram-r3) and meet the release bar; all five `diagram` skills are attested by the owner at 0.3.0. Version 1.8.1 changes the "What next" step of `/analyst:stakeholders` to recommend `/analyst:gaps` (evaluated again, meets the release bar and attested by the owner at 1.8.1; `/zavisha:start` is now attested at 1.7.1 as well). Version 1.8.0 adds the `prototype` plugin 0.1.0 (phase 1): `/prototype:mockup`, `/prototype:build` and `/prototype:share` turn a request into a low-fidelity mockup, a clickable throw-away app with mock data and a local demo; it is evidence for requirements, never merged into `main`. The client's brand, a password-protected public address and a debrief after the demo come in later versions. It is a different thing from `/zavisha:prototype`, the engineer's idea-check that tests one risky technical idea; the five core plugins only follow the version, and `diagram` stays at 0.2.1. The four new skills were evaluated (series v0150-prototype) and meet the release bar. Version 1.7.1 fixes the `/zavisha:start` text (in ask mode no way is filled in before both answers) and one `start` eval grader, after a new evaluation series of the three skills whose attestations had gone stale; `research-synthesis` and `upgrade` met the release bar and were attested again. Version 1.7.0 adds `/analyst:gaps`: one list per review pass of everything the analysis does not know yet, with who can close each gap and proposed interview, group-interview and workshop sessions, and `/analyst:interview-plan` can plan one such session (both were evaluated, meet the release bar and were attested by the owner at 1.7.0). Version 1.6.1 fixes the `import` and `draw` skill texts and one `sketch` eval case after the first evaluation series of the diagram stage 2 skills (`diagram` 0.2.1); `promote` met the release bar in that series. Version 1.6.0 lets you edit diagrams by hand and bring the edits back: `/diagram:import` shows the difference between an edited `.drawio` or `.mmd` file and the knowledge-base tables, asks once and applies it (an approved diagram goes back to a draft with a raised version; new elements get an `EDIT-` source and a row in `knowledge/diagrams/edits.md`), `/diagram:promote` turns a sketch into a sourced diagram, and `render` keeps the positions you moved in draw.io. The `diagram` plugin moves to 0.2.0; the other five plugins only follow the version (approval now refuses diagrams whose rows still cite a `SKETCH:` source). The changed and new diagram skills still need a new evaluation series and your attestations; none has been run yet. Version 1.5.0 adds `/analyst:research-synthesis`: a theme map built from every kind of source (interviews, documents, recordings, data, pictures), one file per research round, with breadth shown as "n of N" sources; five new gate checks (`analysis.source-kind`, `analysis.source-duplicate`, `analysis.theme-evidence`, `analysis.theme-breadth`, `analysis.theme-not-conclusion`) check the kinds of sources, duplicates, evidence, breadth and themes that are only conclusions; problems may cite `THM-` themes, `/zavisha:trace` shows themes, and B2 reviews themes against the cited transcripts. The new skill and the changed `problem-frame` text were evaluated (both meet the release bar), and the owner attested both at 1.5.0. Version 1.4.1 fixes three eval cases of the `diagram` plugin (0.1.1) after its first evaluation series; the skills did not change. Version 1.4.0 adds the optional `diagram` plugin (0.1.0, early preview): data-flow and context diagrams drawn from the knowledge-base tables, each in a business and a technical view, written as Mermaid and draw.io files, plus quick draft sketches; the gate checks diagrams, and `/zavisha:doctor`, `/zavisha:init` and `/zavisha:upgrade` know about the new picture setup. The other five plugins move to 1.4.0 with it; the new skills still need their evaluation series and your attestations. Version 1.3.0 adds `/analyst:problem-frame`: from sources and transcripts it writes `PROB-` problems (whose pain, what it costs, the evidence and the solution the client asked for) and proposes draft `GOAL-` entries in `knowledge/product.md` that cite them in a new `Problem` column; the gate checks problems and the goal-to-problem link, B2 catches a problem or goal that is a solution in disguise, and `/zavisha:trace` starts from the problem. Goals tables of older projects, without `Problem`, are skipped by the new check. Version 1.2.4 is a fix: `/zavisha:init` and `/zavisha:doctor` check uv and Python before their first command, explain what is missing and install uv only after your click. Version 1.2.3 is a fix: the guard hooks run on plain `python` without uv, so a uv-managed Python blocked by Windows Smart App Control no longer locks every tool, and the session start warns about that setup (see [Troubleshooting](#troubleshooting)). Version 1.2.1 is a fix: `/zavisha:approve` runs the gate itself when a file has no gate report for its current content (the local B1 checks without asking, the B2 judge announced first), and offers no "Approve" option for a file with an open critical finding. Version 1.2.0 completes the AI-First profile: like AI-Native it uses subagents and stated defaults, and like AI-Assist it works in phases with Definition of Ready/Done and three human gates (initiation, scope, architecture); the profile question in `/zavisha:init` now compares the three profiles by how much the human controls. The changed `init` and `start` skills were evaluated again (both meet the release bar), and the owner attested every skill at 1.2.0. Version 1.1.1 is a fix: the plugins' hooks (the guard for approvals, transcripts and merges, the `raw/` guard, the tracker guard and the session check) act only in projects initialised with `/zavisha:init` (`.zavisha/config.yml` in the project, or on a branch of its repository), so a user-scope install no longer changes your other projects: there the hooks stay silent and write nothing. Only Zavisha's own approval script, release script and plugin `attestation.yml` files stay guarded everywhere (not a project's own `approve.py`), and deleting `.zavisha/config.yml` from the working tree does not switch the guards off. The skills did not change; the owner attested every skill again for 1.1.1 on the stored eval series. Version 1.1.0 lets the agent merge into `main`/`master` only right after your click on "Merge into main" (the guard checks the click, as for approval); the zavisha plugin was evaluated again on the 1.1.0 code (13 of 13 skills meet the release bar), the other plugins did not change, and the owner attested every skill again at 1.1.0. The guard is a text check, so a merge hidden in a helper script, a variable or a shell alias is not seen. Version 1.0.0 is the first stable release: every skill was evaluated with and without the skill, with a native check, and attested by the owner. Version 0.11.1 fixes eval graders and the `skill-card` handling of instructions inside files. Version 0.11.0 adds an evaluation engine (a series of eval runs at half price with a spend cap, three kinds of judges, a local-model comparison and feedback triage) and eval cases for the `doctor`, `upgrade`, `skill-card` and `skill-eval` skills. Version 0.10.0 made approval a click checked by the guard, and 0.9.0 added optional epics above user stories. Version 0.7.0 added a "What next" step at the end of every command. Version 0.5.0 added the publish plugin (approved stories and requirements go to ClickUp or Jira after a dry-run plan and your explicit consent; tested live on ClickUp; Jira not yet tested live). Version 0.4.0 added the architect plugin (the architecture chain), a Spec Kit adapter next to OpenSpec, working with local models (Ollama), privacy level `full` with local NER, a code review stage, and the `doctor` and `upgrade` commands to the core MVP (project setup, the three ways of working, gates, traceability, the analyst discovery chain, a knowledge base fed from documents, anonymisation and feedback). The evals run so far are early and small (see [docs/evals/2026-12-plan02-early-eval.md](docs/evals/2026-12-plan02-early-eval.md), [docs/evals/2026-12-plan03-early-eval.md](docs/evals/2026-12-plan03-early-eval.md), [docs/evals/2026-12-plan04-early-eval.md](docs/evals/2026-12-plan04-early-eval.md) and [docs/evals/2026-12-plan05-early-eval.md](docs/evals/2026-12-plan05-early-eval.md)); treat results as a starting point, not a guarantee. See [CHANGELOG.md](CHANGELOG.md).

## Quick install

You need Claude Code, git, Python 3.11+ as `python` on PATH (the hooks run on it; on Windows take the signed installer from python.org) and [uv](https://docs.astral.sh/uv/) (Zavisha's scripts run on it). On Windows: `winget install astral-sh.uv`. On Windows, also turn off the python "App execution alias", which only opens the Microsoft Store. If uv or Python is missing, the plugins still install, but Zavisha's scripts or guards cannot start. `/zavisha:init` and `/zavisha:doctor` check both before their first command, say what is missing and why, and install uv only after your click (Python is a link: its installer runs outside the chat). The session-start warning itself runs on `python`, so without Python it cannot appear: on a new machine, start with `/zavisha:doctor`. Problems: see [Troubleshooting](#troubleshooting).

1. **Add the plugins.** Open a Claude Code session in your project's folder and type:
   > Add the marketplace `arturfurmanczyk/zavisha` and install the plugins zavisha, analyst, architect, privacy, publish, prototype and estimate in this project (scope local). Add `diagram` to the list if you want diagrams.

   Or in a terminal, in the project's folder:
   ```powershell
   claude plugin marketplace add arturfurmanczyk/zavisha
   ```
   ```powershell
   foreach ($p in 'zavisha','analyst','architect','privacy','publish','prototype','estimate') { claude plugin install "$p@zavisha" --scope local }
   ```
   Diagrams are optional: add `claude plugin install diagram@zavisha --scope local` (then `/diagram:setup` turns on PNG and SVG pictures). The install script below installs `diagram` with the other plugins.
   The `legal` plugin (questions for a lawyer) is not part of the quick install; add it when you need it: `claude plugin install legal@zavisha --scope local`. The same goes for `release` (one release to production): `claude plugin install release@zavisha --scope local`.
   Without `--scope local` the plugins are installed for all your projects; they still act only in projects initialised with `/zavisha:init`. The `prototype` plugin is meant to be installed per project (`--scope local` or `--scope project`) so that its commands appear only where you show prototypes to clients.
2. **Start a new session** in the same folder, so Claude Code loads the plugins (if `/zavisha:…` does not show up after typing `/`, restart the app).
3. **Run `/zavisha:doctor`** to see what is missing, then **`/zavisha:init`** to set up the project. In a shared repository `/zavisha:init` asks whether the whole team should get Zavisha; on yes, Claude Code offers the plugins to everyone who opens the repository, so they skip step 1.

**Updates:** ask Claude to update Zavisha, or run `claude plugin marketplace update zavisha` and then `claude plugin update <name>@zavisha` for each plugin. You always get what is on `main`.

## Install from a clone (Windows)

```powershell
git clone https://github.com/arturfurmanczyk/zavisha.git zavisha
cd zavisha
pwsh -File scripts/install.ps1
```

If PowerShell's execution policy blocks the script, run it this way (as above with `pwsh -File`) or use `powershell -ExecutionPolicy Bypass -File scripts/install.ps1`.

The script installs eight plugins, `diagram`, `prototype` and `estimate` included, but not `legal` and `release` (add them with `claude plugin install legal@zavisha` and `claude plugin install release@zavisha`); run `/diagram:setup` (or `/zavisha:init`, which offers it) to choose pictures, until then `/zavisha:doctor` shows `doctor.diagram.pictures` as `unverified`. `scripts/update.ps1` updates only the plugins already installed and skips `diagram` when it is absent.

### Install scopes

The marketplace is added once, at user level. Each plugin (`zavisha`, `analyst`, `architect`, `publish`, `privacy`, `diagram`, `prototype`, `estimate`, `legal`, `release`) can be installed in one of three scopes; run the command in the project directory:

| Scope | Command | Who gets it |
| --- | --- | --- |
| `user` (default) | `claude plugin install zavisha@zavisha` | you, in all your projects |
| `project` | `claude plugin install zavisha@zavisha --scope project` | the whole team (recorded in the project's `.claude/settings.json`) |
| `local` | `claude plugin install zavisha@zavisha --scope local` | only you, only this project |

Even with a user-scope install, the hooks act only in projects initialised with `/zavisha:init`. You can also enable the plugins only in chosen projects: run `claude plugin enable <name>@zavisha --scope local` in each of them (for example `claude plugin enable zavisha@zavisha --scope local`).

### Taking a project out of Zavisha

Once a project is initialised, the hooks also record it in the repository's local git config (`zavisha.initialised = true`), so the guards stay on even if `.zavisha/config.yml` is deleted and that deletion is committed. An agent cannot remove either marker. To stop Zavisha in a project, do both yourself: remove `.zavisha/config.yml` (and commit that; a branch that still holds it keeps the project in scope), then run `git config --local --unset zavisha.initialised`.

`scripts/install.ps1` takes the same choice as `-Scope user|project|local` (with `-ProjectDir` for the last two). In a shared repository `/zavisha:init` asks whether the whole team should get Zavisha; on yes it adds the marketplace and the plugins to the project's `.claude/settings.json` (the same entries as `--scope project`), shown in the preview, so Claude Code offers them to everyone who opens the repository. It never runs `claude plugin install`.

## Quick start in a project

Open the project in Claude Code, on a clean working tree, then:

1. `/zavisha:init` diagnoses the project, asks at most 5 questions (each with a default; the first is always the language: of the conversation and of the content), shows a preview and, after your yes, writes `.zavisha/config.yml`, a `knowledge/` scaffold, a marked block in `CLAUDE.md`, rules in `.claude/settings.json` and drafts of the project agents in `.claude/agents/`. It never writes on `main` or `master`: when the project is on one, the apply creates the branch `zavisha/init` first. Only uncommitted changes in the files init writes block it; your other files are listed and left untouched. It never overwrites your own content.
2. `/zavisha:start` takes in a change. Whether the solution is proven or not and the flags found choose the way of working: `team`, `explore` (idea check) or `full` — any flag other than `not-applicable` means `full`. "I don't know" does not raise the way by itself; it leaves an area as `cannot tell`, to be settled by the end of specify. Keeping a lighter way is your decision (`Way kept:`). It creates a change record in `.zavisha/changes/` and drives the stages (explore, specify, plan, build, review), logging the model used at each one.
3. `/zavisha:gate <file>` runs the quality gate on a knowledge file or a spec change: deterministic checks (B1), a model review (B2) on the full path, and your own comparison with the approved glossary and rules (B3). Fix what it reports, then run it again. The gate also reports `flags.register`, `flags.open`, `flags.coverage`, `flags.way` and `flags.unassigned`.
4. `approve`: only you can do this, with a click. It turns a draft into `approved`.
   - `/zavisha:approve` asks for your name, then asks one question per file ("Approve <path>" or "Zatwierdź <path>"). Your click on that option is the approval.
   - The guard hook lets the approval script run only right after that click, which it checks in the session record. Each click works once, so a second approval needs a new click.
   - Fallback: if the click flow is not available, `/zavisha:approve` shows one ready command line with a Run button.

The workshop never sets `status: approved` itself. A guard hook blocks agent edits to approved files and agent shell commands that name the approval script or module unless they follow your click; it is a best-effort check, not a security boundary.

## Which command when

| I want to... | Command |
| --- | --- |
| Set up Zavisha in a project | `/zavisha:init` |
| Start a change and choose how to work on it | `/zavisha:start` |
| Test one risky idea with a throwaway prototype | `/zavisha:prototype` |
| Read the client's look from their site or files for the prototype | `/prototype:brand` |
| Sketch one screen for the client as a low-fidelity mockup | `/prototype:mockup` |
| Build a clickable, disposable prototype for the client | `/prototype:build` |
| Show the prototype in a demo on this machine, or publish it behind a password and take it down | `/prototype:share` |
| Turn the demo notes into findings with quotes for the analyst skills | `/prototype:debrief` |
| Estimate the effort as work items with hours per role, confirmed by a person | `/estimate:effort` |
| Write the internal cost case (the decision document) and export it to Word and Excel | `/estimate:cost-case` |
| Record feedback on an estimate and open the next round with the difference | `/estimate:revise` |
| Price finished work from its git history and files, with hours per specialisation confirmed by a person | `/estimate:past-work` |
| Record the hours worked in a month against a pool, and see what is left | `/estimate:hours` |
| Make the report of worked hours for the invoice (Word and Excel) once the period is closed | `/estimate:work-report` |
| Collect market rates with their sources and take the ones you choose | `/estimate:market-rates` |
| Ask several firms to price the work: a Word request and an Excel form | `/estimate:rfp` |
| Compare the offers of firms, see every gap and write questions for each | `/estimate:compare-offers` |
| Make the offer to a client from an approved estimate (Word), with a private price workbook | `/estimate:offer` |
| Find what may be a legal problem and turn it into questions for a lawyer | `/legal:review` |
| Write the brief for a lawyer (Word) and record that you sent it | `/legal:brief` |
| Record the lawyer's answer, written or oral | `/legal:answer` |
| Describe once how the project is deployed | `/release:setup` |
| Run the full tests and the scans and write the release plan | `/release:prepare` |
| Give the result of each acceptance criterion of a release | `/release:accept` |
| Deploy an approved release step by step, or go back | `/release:ship` |
| Check an artifact before approval | `/zavisha:gate` |
| See the consequence flags and the unchecked areas, and record your decisions | `/zavisha:flags` |
| See whether every scenario has a task and a test | `/zavisha:trace` |
| Approve a draft (you click to approve) | `/zavisha:approve` |
| Turn documents into draft knowledge | `/zavisha:ingest` |
| Check the knowledge base for gaps and contradictions | `/zavisha:knowledge-lint` |
| Report a problem with the workshop | `/zavisha:feedback` |
| Write the card and eval cases for a skill | `/zavisha:skill-card` |
| Get the commands to attest skills for a release (you type them) | `/zavisha:skill-release` |
| Import a PDF, Word, Excel, PowerPoint, image, audio or video file, or a web page by its https address | `/analyst:source-import` |
| Plan interviews, or turn an interview into a transcript with findings | `/analyst:interview-plan`, `/analyst:interview-transcript` |
| List stakeholders and their roles | `/analyst:stakeholders` |
| Review one slice of an existing product, with how each feature is known and the client's decision | `/analyst:reference-review` |
| Find themes shared by many sources, with evidence and evidence against | `/analyst:research-synthesis` |
| Build the glossary and the business rules | `/analyst:domain-glossary`, `/analyst:business-rules` |
| Model a process (with a BPMN file) and describe it | `/analyst:process-model`, `/analyst:process-card` |
| Write user stories with acceptance criteria | `/analyst:user-stories` |
| Collect functional and non-functional requirements | `/analyst:requirements-spec` |
| Review an analysis artifact against approved knowledge | `/analyst:artifact-review` |
| Anonymise a text file from `raw/` | `/privacy:anonymize` |
| Check the health of the setup (tools, engine, judge, Ollama, drift) | `/zavisha:doctor` |
| Preview and apply newer workshop templates in a project | `/zavisha:upgrade` |
| Keep sensitive material on this computer (local judge, hybrid, local session) | `/zavisha:local-mode` |
| Describe the current architecture and its tech debt | `/architect:as-is-architecture`, `/architect:tech-debt` |
| Draft a solution concept, record a decision, specify an interface | `/architect:solution-concept`, `/architect:adr`, `/architect:interface-spec` |
| Find what a change touches | `/architect:impact-analysis` |
| Draw a sourced data-flow or context diagram (business and technical view, Mermaid and draw.io files), or a quick draft sketch | `/diagram:draw`, `/diagram:sketch` |
| Bring hand edits of a diagram back into the tables, or turn a sketch into a sourced diagram | `/diagram:import`, `/diagram:promote` |
| Turn on pictures (PNG, SVG) of diagrams, and choose how strict the skills' own diagram sections are | `/diagram:setup` |
| Publish approved stories and requirements to ClickUp or Jira | `/publish:publish` |
| Bring a change made in the tracker back as a new source | `/publish:tracker-import` |

`/zavisha:feedback` keeps records locally. Sending (the feedback script's `export --send` step, which the skill runs for you) creates a public GitHub issue on `arturfurmanczyk/zavisha`, under your own GitHub account, and runs only after you say an explicit yes; you can also paste the previewed export into an issue yourself, or not send it.

## Discovery chain

The `analyst` skills form a chain; each step reads the drafts of the previous ones and writes a new draft under `knowledge/` (the analysis artifacts under `knowledge/analysis/`):

1. `/analyst:source-import`: documents and recordings you put in the raw folder become text in `sources/`.
2. `/analyst:interview-plan`: goals, participants and questions for an interview, or for one interview or group-interview `SES-` session of `/analyst:gaps`.
3. `/analyst:interview-transcript`: a transcript with findings, from a source.
4. `/analyst:stakeholders`: people and roles, with a RACI.
5. `/analyst:research-synthesis`: `THM-` themes across a round of sources (interviews, documents, recordings, data, pictures), each with its breadth by source kind, verbatim evidence and the evidence against.
6. `/analyst:problem-frame`: `PROB-` problems with who, cost and evidence, and the `GOAL-` entries in `knowledge/product.md` that cite them.
7. `/analyst:gaps`: `GAP-` gaps, everything the analysis does not know yet (unproven beliefs behind goals, default answers, open questions, one-source themes, vague statements), each with who can close it and how, grouped into proposed `SES-` sessions (interviews, group interviews or workshops).
8. `/analyst:domain-glossary`: `TERM-` entries in `knowledge/domain.md`.
9. `/analyst:business-rules`: `RULE-` entries in `knowledge/domain.md`.
10. `/analyst:process-model`: the flow, with a BPMN file.
11. `/analyst:process-card`: trigger, inputs and outputs, exceptions, KPIs.
12. `/analyst:user-stories`: stories with acceptance criteria.
13. `/analyst:requirements-spec`: functional and non-functional requirements.
14. `/analyst:artifact-review`: a recorded comparison with approved knowledge (B3).
15. `/zavisha:gate`: the deterministic checks.
16. `approve`: only you.

`/analyst:reference-review` is used before the interview and again after it when the client points at an existing product.

Every claim cites its source (`S-004#page-2`, or `S-004@00:03:12` for a recording, with a short quote). A row without a source is marked `ASSUMPTION`. The whole chain asks at most 5 questions, each with a default; with `question_mode: defaults` it asks none, and every accepted answer is recorded in `knowledge/analysis/assumptions.md`. The skills write drafts only and treat only `status: approved` files as fact. To start a new chain with a fresh budget of 5 questions (for example for a new topic), run `chain.py new` from the analyst plugin's `scripts/` folder (`uv run --script <analyst plugin>/scripts/chain.py new`) in the project root.

### Recordings

Audio (MP3, WAV, M4A, OGG, FLAC) and video (MP4, MOV, MKV, WEBM) files are transcribed on your computer with Whisper (faster-whisper); the recording never leaves it. The model is downloaded only after you agree to a named model and size, once. There is no separation of speakers: you label them in `/analyst:interview-transcript`. Slide frames taken from a video are images and need your confirmation like any image. On some Windows machines application control blocks the speech library; the import then reports `unverified` and leaves the file where it was, and WSL or Linux is the fallback.

## Choosing a spec engine

The engine that holds the specifications of a change is set by `spec_engine` in `.zavisha/config.yml`: OpenSpec (`openspec`, the default) or Spec Kit (`speckit`). `/zavisha:init` offers Spec Kit when the project already has a `.specify/` folder and no `openspec/`; when both exist it asks which to use. A repository uses one of them, never both: `doctor` reports a repository that holds both trees. The adapters are pinned to OpenSpec 2.3.0 and Spec Kit `v1.4.8`. Zavisha does not install either tool; when one is missing, the specify stage ends with a note, and `/zavisha:doctor` prints the install command for you to run. `doctor` exits with 1 while a required tool, such as the engine you chose, is missing: run the printed command, then run `doctor` again. Spec Kit has no spec validator in its CLI, so Zavisha's own structural checks are the only verdict, and it links every functional requirement (`FR-NNN`) to a scenario itself. Zavisha never runs the task and implement commands of either engine (`/speckit.tasks`, `/speckit.implement`, `/opsx:apply`); implementation goes through Superpowers.

## Architecture chain

The `architect` skills write drafts under `knowledge/architecture/` and read approved knowledge as fact. They share the analyst chain's question budget (5 questions, each with a default).

1. `/architect:as-is-architecture`: systems, modules, integrations and data stores of the existing solution (`as_is_inventory.py` lists what is in the repository).
2. `/architect:tech-debt`: a register of debt items with impact, effort, priority and a code reference as evidence.
3. `/architect:solution-concept`: context, containers, components, a diagram, quality attributes and risks.
4. `/architect:adr`: one decision with options and consequences (`ADR-NNN`).
5. `/architect:interface-spec`: the contract of an interface, errors and security.
6. `/architect:impact-analysis`: what a change touches, data and migrations, and the tests to run.
7. `/zavisha:gate`: the deterministic checks (`architect_check.py` runs the same ones on architecture files).
8. `approve`: only you.

A claim cites its source or is marked as an assumption; a number (a latency, a cost, an SLA) that no source gives is never invented.

### Diagrams drawn by the skills

Six skills draw their own diagram from the tables they fill, whenever their check script (`analyst_check.py`, `architect_check.py`) runs, with no extra step and without the `diagram` plugin: `/analyst:process-model` (a flowchart, `PROC-NNN.mmd` and `PROC-NNN.drawio`, next to the BPMN file), `/analyst:business-rules` (one state diagram per object), `/analyst:domain-glossary` (a domain model from a new `relations` table), `/architect:as-is-architecture` (data flows with trust boundaries, from new `data-flows` and `boundaries` tables), `/architect:solution-concept` (C4 containers, from new `actors` and `relations` tables) and `/architect:interface-spec` (a sequence, from new `participants` and `flow` tables). Each diagram goes into a generated section of the file and into Mermaid and draw.io files next to it (the domain diagrams in `knowledge/domain-diagrams/`); a diagram never holds a fact of its own, so you change the tables, never the diagram. Edits made in draw.io come back into the tables through `/diagram:import` (the process flowchart and the sequence are export only). `diagrams.sections` in `.zavisha/config.yml`, asked by `/diagram:setup`, sets how strict this is: `suggested` (the default: a missing or stale diagram is a warning), `required` (it fails the gate) or `off` (nothing is drawn or reported). An existing solution concept keeps its hand-written diagram until its `relations` table has rows.

## Publishing to a tracker

The `publish` plugin sends approved user stories and requirements to ClickUp or Jira. The repository stays the source of truth; the tracker holds a copy. It works through the tracker MCP server you are logged in to (no API token is read or stored by Zavisha), and Python decides every write, the model only runs the calls it prints.

1. `/publish:publish` in mode `setup` (once per project): you create a text custom field named `Zavisha ID` in the tracker yourself (Zavisha never creates it; matching uses only this field, the id never appears in a title or comment, and the description cites it only as part of the source reference), then the skill stores the container ids and the field id in `.zavisha/config.yml` after a preview and your yes.
2. Mode `plan` (the default): the skill looks each unit up in the tracker and builds a dry-run plan with a `plan_id`: create, update, unchanged, skipped (a draft is never published), or a problem item (conflict, blocked, undetermined). Nothing is written to the tracker.
3. Mode `apply`: only after you say yes to that exact `plan_id`. One write at a time; each is read back and compared, and each also opens a permission prompt from the Zavisha guard hook, which you answer yourself. Installing the plugin or connecting a tracker is not consent.
4. Mode `status`: what was published, what is in flight, what is unverified.
5. `/publish:tracker-import`: someone edited a published item in the tracker. The change is read once, masked at your `privacy.level`, and saved as a new source for an analyst to work into the artifact. It is never merged automatically.

Facts worth knowing before you use it: it never deletes or merges a tracker item (the guard hook blocks deletes and merges) and never changes status, assignees, due date, priority or tags (an update touches only the name, the description and the identity field); a manual edit in the tracker is reported as a conflict, never overwritten, except one made between `plan` and `apply` (no re-read before an update); content that does not fit the supported Markdown subset or the length limit is blocked, never sent approximately; the ledger `.zavisha/publish/ledger.json` is committed. Tool results pass through the model context verbatim before the script reads them; `tracker-import` masks tracker content before the agent works with it. The guard hook runs `python`, so `python` must be on PATH (`/zavisha:doctor` checks it in `doctor.publish.guard_python`). Known limits: no translation, a Markdown subset, no deletes, an item deleted in the tracker needs a manual ledger step (see [CHANGELOG.md](CHANGELOG.md)), and a live test so far only for ClickUp on a test list (creates, an update and the guard hook; Jira not yet tested live). The flow is described in [docs/development.md](docs/development.md).

## Choosing the gate judge

The model review (B2) of the gate runs on the judge in `gates.judge_model`: `claude` (default), `codex` or `ollama`. `/zavisha:init` proposes `codex` when the Codex CLI is installed, because a different model family gives the most independent review. It uses your own `codex login`; Zavisha never installs it or handles a key. `codex` is not allowed with `models.sensitive_tasks: local` (it sends material to OpenAI). A missing CLI, no sign-in or a usage limit makes B2 `unverified`, never `passed` and never another judge. `/zavisha:doctor` checks it with `codex login status` only.

The judge does not find the same problems every time. For an important document ask for the gate "twice" (`gate.py run PATH --passes 2`): the judge runs two times and the findings are joined, at about twice the time and usage. In one small trial (8 synthetic documents) the second pass added 5 real problems to the 32 of the first.

## Consequence flags

While the work goes on, consequences in five areas (`law`, `security`, `money`, `integration`, `irreversible`) are recorded as `FLAG-NNN` rows in `knowledge/analysis/flags.md`, written only by `flags.py`. A flag is a fact from the material, never a legal assessment; Zavisha does not state that a change is free of risk or meets the law.

Statuses: `open` and `handed-over` are unresolved; `not-applicable`, `addressed` and `accepted` are resolved, and are set by your click. The register is not approved.

`/zavisha:flags` shows the register and the unchecked areas and records your decisions. The gate reports `flags.register`, `flags.open`, `flags.coverage`, `flags.way` and `flags.unassigned`.

`flags.gate` decides what happens at approval: `warn` (the default) lets a change be approved with the open flags shown; `block` refuses the approval of a change with open flags or unchecked areas.

The click is enforced by the guard of the `zavisha` plugin; with only `analyst` or `architect` installed nothing enforces it — only the skill's instruction does.

## Requests for proposal and offers

The `estimate` plugin covers both sides of buying work. Zavisha sends nothing: you read every file and send it yourself.

1. `/estimate:rfp` turns the approved requirements into a Word request and an Excel form, the same for every firm, without your own hours, rates and internal ids.
2. `/estimate:compare-offers` reads the files of each firm from `raw/offers/`, shows what is missing or unclear, writes questions for each firm and compares the offers in Excel. People give the points; no winner is named.
3. `/estimate:offer` makes the Word offer of a software house from an approved estimate, at a fixed price or for hours worked, and a private workbook with the margin. You give the rates, the reserve and the terms.

What is in git: the request (`knowledge/rfps/`) and the text of your offers without prices (`knowledge/offers/`). What git ignores: `raw/offers/`, `.zavisha/estimate/` (offers of firms, private files of your offers, remembered terms) and `exports/estimates/` (the files to send in `to-send/`, yours only in `confidential/`). **The private files of your offers and the offers of firms need a backup of their own, because git does not keep them.** When the private file of one offer is lost, no other offer or request can be exported until it is restored. To use your remembered terms in another project, copy `.zavisha/estimate/offer-terms.yml` there.

Limits:

- The search for internal data in a finished file cannot find everything. Read each file before you send it.
- A letterhead with a link in its text, an attached template or SharePoint data is refused; a clean file with a header and a footer works best.
- Scans are not read.
- No currency conversion, no contract, VAT or legal opinion, no PDF, and an edited Word or Excel file is not read back (except the form a firm filled in).
- The skills `rfp`, `compare-offers` and `offer` are evaluated and attested for 0.4.0.

Folders, files and the other limits: [plugins/estimate/README.md](plugins/estimate/README.md).

## Legal questions

The optional `legal` plugin carries a question from the project to a lawyer and the answer back. **It gives no legal opinion** ("nie wydaje opinii prawnych"): the analyst flags a risk and a lawyer judges it. It needs `zavisha` (click guard and approval) and `analyst` (import of an opinion, rules and requirements). It is installed on request: `claude plugin install legal@zavisha --scope local`.

1. `/legal:review` reads the idea, change or material, records `law` flags, turns each into a neutral question `LQ-NNN` in `knowledge/analysis/legal/<slug>.md` and quotes one article from an official source (the Polish ELI service of the Sejm, or the EU Publications Office) as a hypothesis. Without a download no provision is named.
2. `/legal:brief` writes a brief of 1-2 pages, asks you which names must not reach the reader, writes without them, and after your approval exports it to Word in `exports/legal/` (ignored by git). You send it; Zavisha never sends anything.
3. `/legal:answer` records the answer as `LA-NNN`, the rule that follows from it, and then asks you for the decision on each flag.

What goes out: only the identifier of an act or a few words of a title, and only as `privacy.mode` allows (`ask` asks first, `never` downloads nothing). Settings: `legal.extra_areas` (`id`, `look_for`) adds areas to look at, `legal.provision_max_age_days` (default 90) marks a provision to be checked again.

What Zavisha does not detect or do:

- It does not decide whether anything is allowed, and it does not know which acts apply to you. An area with no question was looked at in the material given, nothing more; unread material and unchecked areas are listed as such.
- The list of acts per area is a starting point, not a complete one. Judgments, guidance of authorities and contracts are not searched.
- `/legal:brief` has not passed evaluation: the text it writes may hold a source or a role nobody gave ("Described as" of the facts table comes from the recorded sources). Read the whole brief before you send it.
- A change of an act is seen only when `/legal:review` or `/legal:brief` checks it again.
- Check the provisions again right before you send a brief: the Word file shows what was true when they were quoted. A provision whose start depends on a decision or an announcement is not flagged; a warning about an EU amendment may be needless (the date of entry into force counts, not the date of application).
- An EU amendment already in force but missing from the consolidated text is not always warned about, and a directive whose transposition date is still ahead is quoted without a warning.
- The export may refuse because a hidden name stands in the title or quoted words of an act (then only "keep" helps), a name of two characters inside another word is not found, and a short ordinary word as a name ("Play") gives many false alarms.
- It does not anonymise. The export changes no words: it refuses while a name you listed stands in the brief and shows words that look like one, but it can miss split, respelled or inflected forms, and names of people are not detected reliably. Read the whole Word file before you send it; it is a help, not a guarantee.
- The click guard and the checks read text; they do not stop someone from copying the content by hand.

## Release to production

The optional `release` plugin leads one release, one commit, from finished code to production: what was checked, who accepted it, which steps to take and how to go back. It needs `zavisha` (project setup with `/zavisha:init`, flags and approval), git, uv, and for the scans gitleaks and osv-scanner or Docker with their pinned images. It is installed on request: `claude plugin install release@zavisha --scope local`.

1. `/release:setup` describes once how the project is deployed, in `.zavisha/release.yml`, from the project's own documents and your answers: full tests, deployment steps, rollback steps, health addresses, migrations, backup and service window.
2. `/release:prepare` collects the changes since the last release, runs the full tests, the secret scan and the dependency scan, and writes the plan `knowledge/releases/REL-NNN.md`.
3. `/release:accept` goes through the acceptance criteria on the application running locally or on a test environment, one at a time. Then you approve the plan with `/zavisha:approve`.
4. `/release:ship` gives the steps of the approved plan one by one, records how each went, reads the health addresses, shows the rollback steps when something fails and closes the release.

The plugin runs the test commands and the scans, writes the plan and the log, and checks that the commit and the profile are the approved ones. You give every acceptance result and every decision on a finding, approve with a click, run every production command and decide whether to go back.

What goes out: names and versions of libraries to the public OSV database, only when the dependency scan is on (`scan.dependencies: auto`). The secret scan sends nothing. The health check sends GET requests to the addresses written in the profile. The test commands are your own and do what they are written to do.

Known limits:

- It has not been tried on a real release yet.
- The four skills met the bar in evaluation, on described situations and without a shell. They are attested for 0.1.0.
- A person runs every production command. The plugin does not deploy.
- Tests, scans, approval and deployment must be done in the same project folder, because the full results stay there, outside git.
- Without gitleaks, osv-scanner or their Docker images a scan is shown as not checked, and each release needs your decision about it. The plugin installs and pulls nothing.
- The profile refuses some programs as test commands (`git`, `ssh`, `curl` and others), but does not see what a test script starts.
- Requirements and their tests are listed only in a project with OpenSpec or Spec Kit, and only those that the changed files of the release name.
- A step can be recorded as skipped with a note. Only a skipped backup comes back, before a migration or a step that cannot be undone.
- The commit is compared with the deployed branch as this computer last fetched it. When the branch already holds newer code, the script warns; it cannot see whether your step deploys the commit or the whole branch.
- The project has to be the top folder of its git repository.

## Working locally

Some material must not leave your computer. Three ways to handle it, from the mildest to the most experimental (run `/zavisha:local-mode` to choose):

1. Local judge: set `gates.judge_model: ollama` and `models.local: ollama:<model>`. The model review (B2) of the gate runs on your Ollama. If the configuration cannot work (no model, a remote `http://` host for sensitive data), no judge is called and the result is `unverified`, never `passed`.
2. Hybrid mode (the default for sensitive files): the `local-llm` MCP tool processes the files on the local model and Claude sees only a masked answer, with pseudonyms in place of identifiers. The `local-llm` MCP server starts with every session for users of the `zavisha` plugin, and its first start resolves its `uv` dependencies, which can take a moment.
3. A whole Claude Code session on a local model: experimental. Ollama's Anthropic-compatible API is best effort and not verified on every machine, tool use and answer quality are weaker than with Claude, and skills, hooks and MCP tools may not work. `models.py local-session` only prints the start command; you run it in a new terminal.

`models.py recommend` proposes a model for your hardware (the largest pulled model that fits in memory, else the largest suitable one from a catalogue, marked as not pulled). Zavisha never runs `ollama pull` or installs anything: it prints the command and you decide.

Privacy level `full` adds local named-entity recognition (GLiNER2, `fastino/gliner2-privacy-filter-PII-multi`, about 1228 MB plus torch and its dependencies) to the regex rules, for names, organisations and addresses. The first run needs a download that you agree to once, after seeing the model name and size; it is a separate consent from the Whisper model for recordings. Quality on Polish text is unverified (the model card does not list Polish), and the regex rules always win on overlap. When the model is not available, the level `full` fails with the reason; it never falls back to rules silently.

## Privacy of sources

Put raw documents in `raw/` (ignored by git). The import and anonymisation scripts turn them into text in `sources/`, with stable pseudonyms such as `⟦phone:abcd⟧`; the pseudonym map is kept outside the repository. The agent reads only `sources/`. The `analyst` and `privacy` plugins each add the same hook, so it is active when either is installed; it blocks the agent's attempts to read `raw/`. While `raw/` exists, a `Grep` or `Glob` without a path (or with the project root as its path) is blocked too, because it would search `raw/`: the agent searches `sources/` or another folder instead. Workshop script calls that name `raw/` together with `--root` or `--level` are blocked; run those yourself in a terminal. It is best-effort and does not cover every indirect route (see [docs/development.md](docs/development.md)), so keep sensitive files out of reach on your side too. Web pages are sources too: names in them are not masked at privacy level `rules` (`privacy.web-names`). Do not commit copies of other people's web pages to a public repository.

## Evaluation

`/zavisha:skill-eval` (or `skill_eval.py` directly) runs a series of eval cases against the workshop skills with and without the skill, grades the answers and writes a report with the pass rate, critical failures and whether each skill meets the release bar.

```powershell
uv run --script plugins/zavisha/scripts/skill_eval.py plan --out <folder outside the repository> --runs 3
uv run --script plugins/zavisha/scripts/skill_eval.py run --series <folder> --max-usd <amount>
uv run --script plugins/zavisha/scripts/skill_eval.py grade --series <folder> --judge claude-batch --max-usd <amount>
uv run --script plugins/zavisha/scripts/skill_eval.py report --series <folder>
uv run --script plugins/zavisha/scripts/skill_eval.py status --series <folder>
```

After a series, `/zavisha:skill-release` reads the report and gives the commands you type yourself to attest each ready skill (from the repository root: `uv run --script plugins/zavisha/scripts/skill_attest.py attest --plugin <p> --skill <s> --report <series>/report.json --version <the plugin's version> --by <name>`, where the version is the one in `plugins/<p>/.claude-plugin/plugin.json`; agents are blocked from it and from writing `attestation.yml`, like approval); `skill_eval.py status --attestations` lists current and stale attestations. A plugin is released at its version only when every skill with eval cases has a current attestation for that version.

Also: `native` (fidelity check against `claude plugin eval`, `--runs N`; run `grade --judge claude-batch` afterwards so both sides are judged alike) `local` (the same skills on a local Ollama model) and `fork` (a copy of a series whose stored answers are graded again after case edits; free, refused when a skill changed). `grade --judge codex` and `--judge ollama` cost nothing in API money; `grade --judge none` runs only the deterministic graders (no key, no network, no `--max-usd`).

Requirements:

- An Anthropic API key in the user environment variable `ZAVISHA`. Do not set `ANTHROPIC_API_KEY` globally: it would switch Claude Code itself to API billing. The scripts read the key only from `ZAVISHA` and never print it; never paste it into a chat.
- Node.js (the deterministic graders use JavaScript regular expressions).
- Optionally the Codex CLI (`codex login`) and Ollama, for the other judges and the local comparison.

Cost needs your approval: `plan` prints an estimate, and every paid command (`run`, `grade --judge claude-batch`, `native`) refuses to start without `--max-usd`, the ceiling for the whole series. Use only an amount you approved yourself; a stop at the limit never raises it. Releasing a skill (1.x) stays your decision. Details: [docs/development.md](docs/development.md).

## Troubleshooting

**Every tool is refused by a hook** (for example `PreToolUse:Read hook error` on each `Read`, `Bash` or `Edit`). Up to 1.2.2 the guard hooks started with `uv run`, and uv exits with code 2 when it cannot start Python, which Claude Code reads as a block. Update the plugins to 1.2.3 or later (`scripts/update.ps1`, or `claude plugin update`): the guards now run on plain `python` and a start failure no longer blocks. Until you can update, disable the plugins for the session (`claude plugin disable <name>@zavisha`) and fix the cause below.

**Windows Smart App Control blocks uv's Python.** uv's own Python builds (`uv python install`, under `%APPDATA%\uv\python`) are not signed, and with Smart App Control on Windows blocks them in every uv environment; Event Viewer shows Code Integrity event 3033. Zavisha warns at session start. Fix, either:

- tell uv to use a signed system Python: install Python 3.11+ from python.org, then set a user environment variable and restart Claude Code:

  ```powershell
  [Environment]::SetEnvironmentVariable('UV_PYTHON_PREFERENCE', 'only-system', 'User')
  ```

- or remove uv's managed Python: `uv python uninstall --all`.

Environments that uv already built on the blocked Python keep it: delete a project's `.venv` (and run `uv cache clean` for scripts) so uv rebuilds them.

**`python` is not found, or opens the Microsoft Store.** The hooks need a real `python` on PATH. Install Python 3.11+ from python.org and turn off the `python.exe` App execution alias (Settings, Apps, Advanced app settings). While `python` is missing, the hooks report a non-blocking error and do not guard.

**A guard says it cannot load its library.** The plugin's `lib` folder is missing or `python` is older than 3.11. The guard then blocks only approval, release and merge-to-main commands (the approval guard) or `raw/` access (the raw guard) and lets everything else through. Reinstall the plugins and check `python --version`; `/zavisha:doctor` shows what is missing.

## Adapting to your organisation

What to set, fill in or change so the workshop fits how your organisation analyses and delivers software: [docs/customization.md](docs/customization.md).

See [docs/development.md](docs/development.md) for development, tests and checks. Polish version: [README.pl.md](README.pl.md).

## Author

Zavisha is designed and built by Artur Furmańczyk, a business analyst and architect, with Claude Code.

- Website: [furmanczyk.net/en](https://furmanczyk.net/en)
- LinkedIn: [artur-furmanczyk](https://www.linkedin.com/in/artur-furmanczyk/)
