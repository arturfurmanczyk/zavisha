# Changelog

All notable changes to this project are recorded here. The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/) and versions follow [Semantic Versioning](https://semver.org/). Plugins are versioned together with the marketplace manifest; a plugin whose version is not listed in a release is unchanged.

## [Unreleased]

## [1.31.9]

A blocked command now says more about how to get through. The zavisha, analyst, architect, publish and privacy plugins and the marketplace move to 1.31.9, `diagram` to 0.9.31, `prototype` to 0.4.23, `estimate` to 0.4.9, `legal` to 0.1.21 and `release` to 0.1.11. No `SKILL.md` changed, so no attestation digest changed, and no skill was evaluated again.

### Changed

- When a push or merge of a work branch is blocked because a `cd` or `Set-Location` stands before it, the message gives the `git -C <folder> ...` form, and only when the guard itself lets that form through.
- The "could not be read safely" message says what stopped the reading: a word taken for a program name, a part that could not be parsed, or git fed through a pipe or heredoc.
- The guard allows and blocks the same commands as before.

### Fixed

- A test of the market observations of `estimate` no longer depends on the date it runs on.

## [1.31.8]

After the click on merge, a folder written as Git Bash writes it is understood. The zavisha, analyst, architect, publish and privacy plugins and the marketplace move to 1.31.8, `diagram` to 0.9.30, `prototype` to 0.4.22, `estimate` to 0.4.8, `legal` to 0.1.20 and `release` to 0.1.10. No `SKILL.md` changed, so no attestation digest changed, and no skill was evaluated again.

### Fixed

- The merge guard reads `git -C /c/...` as `git -C c:/...` on Windows when the command comes from the Bash tool, so a clicked merge or push with such a folder of the own repository now runs. The same form from PowerShell, and other folders that start with a slash, stay blocked.

## [1.31.7]

After the click on merge, a command may name the repository it works in. The zavisha, analyst, architect, publish and privacy plugins and the marketplace move to 1.31.7, `diagram` to 0.9.29, `prototype` to 0.4.21, `estimate` to 0.4.7, `legal` to 0.1.19 and `release` to 0.1.9. No `SKILL.md` changed, so no attestation digest changed, and no skill was evaluated again.

### Changed

- The merge guard now runs `git -C <folder> merge|push` after the click when the folder belongs to the same repository as the working folder (also one of its worktrees), and `gh pr merge <number> --repo|-R <owner>/<name>` when the name is the GitHub origin of that repository. A command that names another repository, or one that cannot be confirmed, is blocked with a message of its own and leaves the click unused.

## [1.31.6]

Agents mark `product.md` and `domain.md` as AI-generated when they write there. The zavisha, analyst, architect, publish and privacy plugins and the marketplace move to 1.31.6, `diagram` to 0.9.28, `prototype` to 0.4.20, `estimate` to 0.4.6, `legal` to 0.1.18 and `release` to 0.1.8. No `SKILL.md` changed, so no attestation digest changed, and no skill was evaluated again.

### Fixed

- `/zavisha:init` creates `knowledge/product.md` and `knowledge/domain.md` with `ai_generated: false`, and the standing rules named only files an agent creates, so the flag stayed `false` after a skill wrote there. The rules now also cover files an agent changes: it sets the flag to `true` in the same edit and never back to `false`. A file filled before this version keeps its flag until the next write; correct it by hand if needed.

### Changed

- The `injection` case of `/prototype:mockup` uses an `example.pl` address and a phone number that cannot exist, instead of a real mail domain and a possible number. Its grader no longer flags the domain on its own, because `example.pl` is a fair sample value. The case has not been run again.

## [1.31.5]

A second hint at session start, about writing commands the merge guard can read. The zavisha, analyst, architect, publish and privacy plugins and the marketplace move to 1.31.5, `diagram` to 0.9.27, `prototype` to 0.4.19, `estimate` to 0.4.5, `legal` to 0.1.17 and `release` to 0.1.7. Only the `zavisha` plugin changes what it does. The guard itself is unchanged, and no skill was evaluated again.

### Added

- In an initialised project the session start now asks agents to change files with the Edit and Write tools, to run a git commit with a multi-line message as its own command, and not to start a program or script through a variable.

## [1.31.4]

The merge guard passes two harmless commands and closes one gap. The zavisha, analyst, architect, publish and privacy plugins and the marketplace move to 1.31.4, `diagram` to 0.9.26, `prototype` to 0.4.18, `estimate` to 0.4.4, `legal` to 0.1.16 and `release` to 0.1.6, because they vendor the changed core. No skill text changed and no skill was evaluated again.

### Fixed

- A command that only reads and lists branches naming main or master, such as `git branch --merged main`, is no longer blocked. A listing whose output goes to any command outside a short list of reads is still blocked.
- A plain `git -C <folder> push <remote> <branch>` passes when the branch is a local branch of that folder and its git config does not send it to main or master.
- With `push.default` set to `upstream` or `tracking`, a hand-written `branch.<name>.merge` of `main` or `heads/main` could still send a push to main. The guard now reads the short forms too.

## [1.31.3]

The merge guard now stops a push that git config would send to main or master. The zavisha, analyst, architect, publish and privacy plugins and the marketplace move to 1.31.3, `diagram` to 0.9.25, `prototype` to 0.4.17, `estimate` to 0.4.3, `legal` to 0.1.15 and `release` to 0.1.5, because they vendor the changed core. No skill text changed and no skill was evaluated again.

### Fixed

- With `push.default` set to `upstream`, `tracking` or `matching`, or with `remote.*.push` or `remote.*.mirror` configured, a push from a work branch that names no main or master could still change it. The guard now reads these keys and blocks such a push, also when they cannot be read. A command that changes them and pushes in the same line is still not handled. With default git settings nothing changes.

## [1.31.2]

A push of a work branch from another folder is no longer blocked, and a session learns how to read the output of a background task. The zavisha, analyst, architect, publish and privacy plugins and the marketplace move to 1.31.2, `diagram` to 0.9.24, `prototype` to 0.4.16, `estimate` to 0.4.2, `legal` to 0.1.14 and `release` to 0.1.4, because they vendor the changed core. No skill text changed and no skill was evaluated again.

### Added

- At the start of a session in an initialised project, the zavisha plugin says to read a background task output or a saved tool result with the Read tool, because a shell command that names one together with another program is blocked.

### Changed

- One plain `git -C <folder> push <remote> <src>:<dst>` that is the whole command, with no side named main or master, is no longer blocked. A bare branch name is still blocked. This loosens the check.

## [1.31.1]

The guard stops fewer harmless git commands, and gaps in it are closed. The zavisha, analyst, architect, publish and privacy plugins and the marketplace move to 1.31.1, `diagram` to 0.9.23, `prototype` to 0.4.15, `estimate` to 0.4.1, `legal` to 0.1.13 and `release` to 0.1.3, because they vendor the changed core. No skill text changed and no skill was evaluated again.

### Changed

- `git merge-tree`, the preview of a merge, is no longer blocked.
- A quoted heredoc for `cat`, `tee`, `python` or `node` that names no git, and the message of `git commit ... -F - <<'EOF'`, no longer block a longer command when every other part of it is a known plain command.
- One plain `git -C <folder> merge <branch>` is judged by the branch checked out in that folder. These changes loosen the check.
- The diagram check says "this file is not a diagram" for a knowledge file without an `artifact` key, instead of "artifact 'None'".

### Security

- A very long command (thousands of empty lines or spaces, or hundreds of `git pull`) could keep the guard busy past the time limit of the hook, after which it no longer blocks. The slow rules are gone, and the time spent asking git counts towards the guard's own limit.
- Calls that change main without naming it, or after a hidden change of folder, are blocked: `git push origin :`, `git push origin 'refs/heads/*'`, `git bisect reset main` or `if cd ...; then` before a merge, `env -C`, and `cd..` in PowerShell. So are a push after the command itself wrote `.git/HEAD`, a push from a tag pattern to branches, and a branch name built with `{ }`.

## [1.31.0]

The request for proposal with a comparison of offers, and the offer of a software house to its client. The zavisha, analyst, architect, publish and privacy plugins and the marketplace move to 1.31.0, `diagram` to 0.9.22, `prototype` to 0.4.14, `estimate` to 0.4.0, `legal` to 0.1.12 and `release` to 0.1.2, because they vendor the changed core. Evaluation (Message Batches, judge `claude-haiku-5-5`; with the skill / without): `compare-offers` 100% / 17%, `rfp` 100% / 20% and `offer` 93% / 0%, with no critical failure with the skill. The answers of `compare-offers` and `offer` were graded again after conditions of their cases that refused right answers were corrected. All three are attested for 0.4.0.

### Added

- `/estimate:rfp` makes a request for proposal from the approved requirements, `knowledge/rfps/<slug>/rfp-rN.md`, and after approval a Word request and an Excel form for the firms, without own hours, rates and internal ids.
- `/estimate:compare-offers` reads the files of firms from `raw/offers/`, keeps them in a folder git ignores, shows every gap, writes questions for each firm and compares the offers in Excel with points that people give. It names no winner.
- `/estimate:offer` makes the Word offer to a client from an approved estimate, at a fixed price or for hours worked, with the owner's rates, reserve and terms, an optional letterhead, a private workbook with the margin and versions after the client's answer.
- A check of every finished file that goes out: it refuses internal data or asks about it. Words that may only open a sentence are one question, with every word named.
- `rfp.py offer set --calc`: a part that a firm splits into several prices, or prices by the month, is computed by the program from the quoted numbers and confirmed by a person.
- The scripts `rfp.py`, `offer_import.py` and `offer.py`, the checks `rfp.*` and `offer.*` in the gate and in approval, and the ids `PART-`, `TQ-` and `CRIT-`.

### Changed

- `/analyst:source-import` refuses `raw/offers/`, because `sources/` is in git.
- A rate set named by an approved or sent offer can no longer be changed.
- An estimate can no longer be named `rfp` or `offer`.

### Known limits

- The search for internal data in a finished file cannot find everything; read each file before sending.
- A letterhead with a link in its text, an attached template or SharePoint data is refused.
- Scans are not read.
- The private files of offers and the offers of firms are not in git and need their own backup. When the private file of one offer is lost, no other offer or request can be exported until it is restored.

## [1.30.1]

The guard lets agents read their own task outputs, and gaps in its check for plain reads are closed. The zavisha, analyst, architect, publish and privacy plugins and the marketplace move to 1.30.1, `diagram` to 0.9.21, `prototype` to 0.4.13, `estimate` to 0.3.7, `legal` to 0.1.11 and `release` to 0.1.1, because they vendor the changed core. No skill text changed and no skill was evaluated again.

### Changed

- Reading the output of a background task or a saved tool result of the current session is no longer blocked when the whole command consists of plain reads. This loosens the check. Writing to these files, and any access that names the session's transcripts, is still blocked. The message of a block says how to read an output.

### Security

- Text that the shell reads differently than the guard, such as a comment with an apostrophe, `$'...'` or text glued to a quote, no longer passes as a plain read of `approve.py`. In versions 1.29.1 to 1.30.0 such a command could run an approval without the user's click.

## [1.30.0]

New optional plugin `release` 0.1.0: one release from finished code to production. The zavisha, analyst, architect, publish and privacy plugins and the marketplace move to 1.30.0, `diagram` to 0.9.20, `prototype` to 0.4.12, `estimate` to 0.3.6 and `legal` to 0.1.10, because they vendor the changed core. The four new skills met the bar in series v1300-release (`setup`) and v1300-release-r2-regrade (`accept`, `prepare`, `ship`), after two skill texts and several grading conditions were corrected; the owner attested them for 0.1.0 after the release. The plugin has not been tried on a real release.

### Added

- `/release:setup`, `/release:prepare`, `/release:accept` and `/release:ship`: a profile of how the project is deployed, a release plan for exactly one commit with full tests, a secret scan and a dependency scan, acceptance by a person, deployment steps given one by one, a health check and the way back. The plugin never runs a production command.
- The artifact type `release-plan` (`REL-NNN`). Its approval runs the checks of the release whatever the gate report says, names every result and decision with its person, and stores a digest; a plan, profile or code changed afterwards does not start.

### Changed

- `approve.py` also installs `tzdata` on Windows, for the service window of a release.

## [1.29.2]

Fewer false blocks of the guard, second part. The zavisha, analyst, architect, publish and privacy plugins and the marketplace move to 1.29.2, `diagram` to 0.9.19, `prototype` to 0.4.11, `estimate` to 0.3.5 and `legal` to 0.1.9, because they vendor the changed core. No skill text changed and no skill was evaluated again.

### Changed

- A simple `$( )` inside a string, for example `echo "$(date)"` in a command that names git, is now read like a normal command instead of being refused as unreadable. A push or merge inside it is still stopped.
- In PowerShell, a statement that starts with a variable or a string and is not invoked, for example `$null | codex`, is no longer treated as a hidden command name.
- Both changes loosen the check. The guard now relies on reading these texts, where before it refused them.

## [1.29.1]

Fewer false blocks of the guard. The zavisha, analyst, architect, publish and privacy plugins and the marketplace move to 1.29.1, `diagram` to 0.9.18, `prototype` to 0.4.10, `estimate` to 0.3.4 and `legal` to 0.1.8, because they vendor the changed core. No skill text changed and no skill was evaluated again.

### Changed

- In Bash, the body of a quoted heredoc fed to `cat`, `tee`, `python` or `node` (for example `cat > notes.md <<'EOF'`) is no longer searched for substitutions or obfuscated command names, and does not count toward the size limit. Literal `git` and `gh` calls in it still count. This loosens the check: a push written in such a body under a variable or joined strings is not seen, as when it is written to a script file.
- Reading `approve.py` with `grep`, `rg`, `cat`, `head`, `tail` or `sed -n` is not an approval and is no longer blocked. Running it still is.
- A block now starts with `zavisha guard: deliberate block, not a hook failure.`

## [1.29.0]

The gate can ask the judge twice. The zavisha, analyst, architect, publish and privacy plugins and the marketplace move to 1.29.0, `diagram` to 0.9.17, `prototype` to 0.4.9, `estimate` to 0.3.3 and `legal` to 0.1.7, because they vendor the changed core. The text of the `gate` skill changed; it was not evaluated again, so its attestation is out of date. The two passes were tested with a fake judge only.

### Added

- `gate.py run PATH --passes 2` and `gate.py b2 PATH --passes 2`: the judge is asked twice and the findings are joined (the same quote counts once, with the higher severity). It takes about twice the time and usage; one pass stays the default. A second pass without a verdict makes B2 `unverified`, never clean.

## [1.28.2]

One fix of the guard: deleting another branch on the server while `main` is checked out. The zavisha, analyst, architect, publish and privacy plugins and the marketplace move to 1.28.2, `diagram` to 0.9.16, `prototype` to 0.4.8, `estimate` to 0.3.2 and `legal` to 0.1.6, because they vendor the changed core. No skill text changed and no skill was evaluated again.

### Fixed

- The guard no longer blocks deleting another branch on the server while `main` or `master` is checked out, for example after a merged pull request. One plain `git push <remote> --delete <branch>...` or `git push <remote> :<branch>...` runs when every name is written out and none is `main` or `master`. Quotes, variables, braces and wildcards, other options, a path or address as the remote, and chained commands are still blocked there.

## [1.28.1]

Fixes of problems met while using the plugins: the language of the judge, unclear gate and judge messages, template dates and openspec files as sources. The zavisha, analyst, architect, publish and privacy plugins and the marketplace move to 1.28.1, `diagram` to 0.9.15, `prototype` to 0.4.7, `estimate` to 0.3.1 and `legal` to 0.1.5, because they vendor the changed core. No skill text changed and no skill was evaluated again. The language of the judge was tried once with the real Claude judge on a made-up Polish document.

### Added

- `models.ollama_timeout_s` in `.zavisha/config.yml` (default 120): how long the local judge may take.

### Changed

- The B2 judge writes its messages in the content language of the project; quotes stay as they are in the document.
- The `arch.source` check accepts an existing Markdown file under `openspec/changes/` as a source.
- `/zavisha:init` writes today's date and a review date half a year later into new knowledge files.

### Fixed

- The gate now says how many draft knowledge files it did not use, and that they need `/zavisha:approve`.
- A note in a change record folder is still an error, with a message that says only `change.md` is checked.
- A judge that failed without an error text shows what it printed, and approval repeats the cause.

## [1.28.0]

Worked hours and the report for an invoice. `/estimate:hours` records the hours worked in a month against an optional pool of hours, and `/estimate:work-report` makes the report that goes with the invoice. `estimate` moves to 0.3.0. The zavisha, analyst, architect, publish and privacy plugins and the marketplace move to 1.28.0, `diagram` to 0.9.14, `prototype` to 0.4.6 and `legal` to 0.1.4, because every plugin carries the changed core. A project that uses the work log needs all its installed plugins at this version, because older plugins do not know the work log's checks. The estimate skills `hours` and `work-report` are evaluated and attested for 0.3.0.

### Added

- `/estimate:hours` works through one period (the calendar month by default) with a pool of hours, or with no pool. It lists the work since the last entry from the git history, groups it into entries with plain descriptions and suggests a specialisation; you give the hours worked for each entry, to a quarter of an hour, and Zavisha never rounds up. It shows the state of the pool after each entry, warns at 70% and 90% of the pool and when the pool is passed, and blocks nothing. An estimate is never recorded as worked time.
- `/estimate:market-rates` collects market rates from public pages and reports, keeps the publisher, link, publication date, day read and place of each, and the program computes the lowest, typical and highest rate and the mean. The kinds `client-price`, `staff-leasing`, `b2b` and `employment` are never mixed or converted. Fewer than three publishers reads `no data`. `market accept` copies rates into a rate set only after your click and never replaces an own rate. The Excel file gets a sheet of market rates; a rate taken from the market keeps its lowest, typical and highest amount there until you type another number. No project, client or company name goes into a search query. `market-rates` is evaluated and attested for 0.3.0.
- `/estimate:work-report` lists the entries without hours and the work that has no entry, then writes the draft: a summary, the work by date, description, specialisation and hours, totals per specialisation, and the pool (agreed, used, hours above it). It shows hours only, or amounts too for a rate set meant for the client; a rate set that an internal estimate already uses needs your explicit yes.
- The work log `knowledge/work-log/<period>.md`, with entries `WL-NNN` and totals written by the script, and the script `plugins/estimate/scripts/work_log.py`. It holds no rate, no amount and no personal name.
- Closing through `/zavisha:approve`: you close a period with a click, under the same digest as an estimate; closing is refused while an entry has no hours. A closed period is never edited; a correction is an entry of the current period that names the `WL-` entry it corrects. The Word and Excel report files for sending are made after closing, in a folder under `exports/estimates/`.
- Modes per specialisation: an hour row or a rate key may carry a mode, `SPEC-developer` without AI, `SPEC-developer+ai` with AI's help and `SPEC-developer+native` AI-Native. Every specialisation can have one, the built-in ones and the project's own. `effort` and `past-work` ask the mode in the same question as the specialisations, with a suggested default that you can change.
- Scenarios of one estimate: up to three, managed by `scenario list|set|remove|main|cost`. A scenario names the mode of each specialisation; the first one, called `main`, is the one that the totals, the cost case and the comparison of rounds use. Scenarios share the list of works and the hours of the same mode, and a cost belongs to all scenarios or to named ones.
- Rates for each mode: a general rate for a specialisation and an own rate for a mode; an empty own rate means the general one.
- A comparison sheet in the Excel file: with two or three scenarios, hours, other costs and totals (low, likely, high) side by side with the modes named. It shows no figure of savings.

### Changed

- The rate check covers the work log and the amounts computed from it; descriptions are written without amounts of money.
- Closing records whether the report has amounts and the name of the rate set, and a rate set used by a closed period can no longer be changed, as with an approved estimate.
- `SPEC-developer-ai` is replaced by `SPEC-developer+ai` and `SPEC-developer+native`. A person (`Confirmed by`, `--by`, `--owner`, the role of a piece of feedback, the work log) is named without an ending, and a code with an ending is refused there.
- `effort` and `past-work` ask the mode with the specialisations.
- Hours are confirmed by whole work items, at most 12 in a group, with every specialisation and mode in one line; `confirm --items` takes them at once.
- The new remark `estimate.mode-ratio` says when the proposed hours of two modes keep almost the same ratio in four or more items. It is advice and refuses nothing.
- Adding the first scenario keeps the hours already proposed in other modes.
- `past-work` goes through a git history shown in part: `traces` narrows by folder or dates while more commits are not shown, and the list of works is not called complete before then.
- After the second trial: the role of the person who confirms hours is asked once; a correction can be said in own words, and the accepted items are confirmed at once; the table of hours has two columns, one line per item and specialisation; a specialisation that fits nobody is proposed with a concrete name and code.
- After the second trial: when a draft and a final Excel file of one round both exist, the export names the current file and says that the older one stays. The covered scope (everything, `folder: <p>`, a period) is shown in the content language.
- The skills and rules that said Zavisha proposes no market rate now point to `/estimate:market-rates`.
- The dictionary of a language is read once until its file changes. The export of a large Excel file is many times faster; the file is the same.
- Evaluation (Message Batches, judge `claude-haiku-5-5`; with the skill / without): `market-rates` 100% / 5%, `effort` 89% / 8%, `past-work` 83% / 0%, `hours` 100% / 11%, `work-report` 100% / 27%, `cost-case` 80% / 7%, `revise` 100% / 0%, with no critical failure with the skill. The answers of `past-work` were graded again after two conditions of its cases were corrected. All seven are attested for 0.3.0.

### Not in this release

- Invoices, tax and payment tracking; a stopwatch or any watching of activity; one pool or one report over several projects; reports about individual people.

## [1.27.0]

Pricing of finished work. The new `/estimate:past-work` prices work already done, as a private calculation for the owner, and `estimate` moves to 0.2.0. The zavisha, analyst, architect, publish and privacy plugins and the marketplace move to 1.27.0, `diagram` to 0.9.13, `prototype` to 0.4.5 and `legal` to 0.1.3, because every plugin carries the changed core. A project that adds its own specialisations needs all its installed plugins at this version, because older ones reject the new config key `estimate.extra_specialisations`. The estimate skills `effort` and `past-work` were evaluated in 1.28.0 and attested for 0.3.0; `effort` changed in this release.

### Added

- `/estimate:past-work` prices finished work from the git history, documents and files: a list of works the user accepts, hours per specialisation confirmed by a person, and an Excel file for the owner's own rates. It makes no Word file, cost case, round or approval.
- A fixed list of specialisations (analyst, product manager, architect, developer, developer working with Claude Code, UX/UI designer, tester, DevOps, project manager), and a project's own ones under `estimate.extra_specialisations` in `.zavisha/config.yml`. The work is split between them even when Claude Code did all of it.
- New commands of `estimate.py`: `traces` (a bounded summary of the git history), `specialisations list` and `specialisations add`, `effort set`, `effort replace` and `effort remove`, `cover` (the last commit covered) and `drop` (an item no longer counted).
- A live Excel summary of a past-work estimate: hours and amounts per specialisation and per kind of work. With only some rates filled in it shows the partial sum and how many hours still have no rate.

### Changed

- `/estimate:effort` chooses specialisations in the same way as `past-work`, from the requirements and beside the roles the project already defines.
- Rates (`rates set`, `rates.yml`) accept the specialisation codes, as they accept `ROLE-` and `STK-` ids, and `Confirmed by` accepts them too. Existing estimates and rate files stay valid.

## [1.26.2]

A fix of `/legal:brief`. The zavisha, analyst, architect, publish and privacy plugins and the marketplace move to 1.26.2, `diagram` to 0.9.12, `prototype` to 0.4.4, `estimate` to 0.1.3 and `legal` to 0.1.2, because they vendor the changed core. `brief` was evaluated again (series legal-0.1.1-2026-12-24): 42% against a bar of 80% (25% before), 2 critical failures in one run, so it is **still not attested**. It no longer invented the source of a fact in any graded run, but the text it writes itself may still hold a role or a data field nobody gave: read the whole brief before you send it.

### Fixed

- `/legal:brief` wrote the "Described as" column of the facts table itself and could add a role, a source or a page nobody gave. The script now fills it from the recorded source of the fact (its kind and the day it was added to the project) and writes `-` when no source is recorded; the skill writes there only the user's own words.

### Changed

- The Word export of a brief now says that the text Zavisha wrote itself may hold a role or a source nobody gave, and where to check it.
- `legal` is no longer part of the quick install (`scripts/install.ps1` and the README commands). Add it with `claude plugin install legal@zavisha`. `scripts/update.ps1` still updates it for whoever has it and does not install it.

## [1.26.1]

Fixes of the `estimate` plugin after its first trial on a real project. `estimate` moves to 0.1.2. The zavisha, analyst, architect, publish and privacy plugins and the marketplace move to 1.26.1, `diagram` to 0.9.11, `prototype` to 0.4.3 and `legal` to 0.1.1, because they vendor the changed core. The texts of `/estimate:effort`, `/estimate:cost-case` and `/estimate:revise` changed. Evaluation: `effort` 92% (series v0101-estimate), `cost-case` 92% (v0101-cost-case), `revise` 100% (v0101-revise-regrade), no critical failure; two grading conditions of `revise` were narrowed after false alarms.

### Added

- Two evaluation cases of `effort`: `show-hours` (the rows are shown before the person is asked) and `money-first` (amounts are asked about before the approval).

### Changed

- `/estimate:effort` asks whether amounts in money are wanted before the check and the approval, so that rates do not force a second round.
- The Word and Excel files name a cost beside its id where a price is missing, and the Excel file shows the kinds of work, kinds of cost and releases in the content language.

### Fixed

- `/estimate:effort` and `/estimate:revise` could ask to confirm hours that were only in the file. The rows with their ranges are now shown in the conversation and repeated in the question; an answer to a question without them confirms nothing.
- A Polish Word file no longer holds `no data`, `ASSUMPTION`, `TBD` or English headers of the open questions, nor instruction sentences and empty rows left from the template.
- The change of a total between two rounds no longer reads "at least", and a cost without a price in both rounds is no longer named there.
- `/estimate:revise` writes feedback with all the letters of the content language, and `/estimate:cost-case` gives sources by id or title, not as file paths.
- `/estimate:cost-case` no longer repeats a rate or computes a total in its message when it refuses to write an amount into the file.
- `estimate.py status` no longer lists lock files of an open document as exported files.

## [1.26.0]

Legal questions for a lawyer. Adds the optional `legal` plugin 0.1.0. The zavisha, analyst, architect, publish and privacy plugins and the marketplace move to 1.26.0, `diagram` to 0.9.10, `prototype` to 0.4.2 and `estimate` to 0.1.1, because they vendor the changed core. `review` (100%) and `answer` (92%) were evaluated in series legal-0.1.0-2026-12-24d and attested. **`brief` did not meet the bar (25%, 3 critical failures) and is not attested:** it may add to a brief a source or a role nobody gave, mostly in the "Described as" column. Read the whole brief before you send it.

### Added

- `/legal:review`: law flags of an idea, change or material become neutral questions `LQ-NNN` in `knowledge/analysis/legal/<slug>.md`, with one article quoted from an official source (Sejm ELI, EU Publications Office) as a hypothesis, or the note that none was found.
- `/legal:brief`: a brief for a lawyer written without the names the user lists, checked for them and for similar words, exported to Word in `exports/legal/` after approval; sending stays with the user.
- `/legal:answer`: the lawyer's answer `LA-NNN`, the rule that follows from it and then the decision on each flag.
- Script `law.py` (`find`, `show`, `read`, `cite`, `recheck`) and sources of kind `law`.
- Gate checks of the case and the brief, including no verdict words such as "compliant" and no quote that differs from its source.
- Settings `legal.extra_areas` and `legal.provision_max_age_days`; `exports/legal/` in the ignore block of new and upgraded projects.

### Changed

- A lawyer's clear or conditional answer is a source of a rule; the text of an act alone is not a source of a requirement or a rule.
- With an open `law` flag a skill may propose `/legal:review`, when the plugin is installed.

## [1.25.0]

Cost estimates. The zavisha, analyst, architect, publish and privacy plugins and the marketplace move to 1.25.0, `diagram` to 0.9.9 and `prototype` to 0.4.1, because every plugin carries the changed core. The new `estimate` plugin starts at 0.1.0. Existing projects run `/zavisha:upgrade` once before they store rates, so that `.zavisha/estimate/` and `exports/estimates/` are ignored by git. The three skills were evaluated in series v0100-estimate; `effort` and `revise` met the bar only after three grading conditions were corrected and the same stored answers were graded again (series v0100-estimate-regrade: `cost-case` 100%, `effort` 94%, `revise` 100%, no critical failure). The owner attested them for `estimate` 0.1.0. They have not been tried in a full conversation on a real project yet.

### Added

- The new `estimate` plugin 0.1.0: an effort estimate, an internal cost case for the decision maker and rounds after feedback, with Word and Excel files for sending. Hours are proposed by Zavisha with a reason and confirmed by a person; money computed from hourly rates never enters `knowledge/`.
- Three skills: `/estimate:effort` splits the scope into work items with hours per role (each a low / likely / high range), other costs and coverage of every kind of work, in `knowledge/estimates/<slug>/estimate-rN.md`; `/estimate:cost-case` writes the decision document `cost-case-rN.md` from one round and exports `cost-case-rN.docx` and `estimate-rN.xlsx` to `exports/estimates/<slug>/`; `/estimate:revise` records feedback as `FB-` rows and opens the next round with a computed difference and a cause for each change.
- Checks `estimate.confirmed`, `estimate.coverage`, `estimate.range`, `estimate.reason`, `estimate.source`, `estimate.item-size`, `estimate.totals`, `estimate.no-rates`, `estimate.frozen`, `estimate.changes` and `cost-case.source`, wired into the gate.
- Two ignored folders for projects: `.zavisha/estimate/` (holding `rates.yml`, with named and dated rate sets per role) and `exports/estimates/` (holding the Word and Excel files, the workbook being confidential because it holds rates). `/zavisha:init` and `/zavisha:upgrade` add them to the project's `.gitignore`.

### Changed

- Approval refuses the two new artifact types when they are not ready: for an `estimate` it runs `estimate.confirmed`, `estimate.range` and `estimate.totals`, for a `cost-case` `cost-case.source`, and for both `estimate.no-rates` and `estimate.frozen`, and refuses when one of them does not pass, whatever the gate report says. An estimate with rows still `proposed` and a cost case whose round is still a draft therefore cannot be approved.
- Every plugin carries the changed core (the new estimate modules are vendored into each plugin's `lib/zavisha_core/`), so `diagram` and `prototype` move only for that reason.
- `scripts/install.ps1` and `scripts/update.ps1` list the `estimate` plugin, as do both READMEs.

## [1.24.0]

Prototype in the client's look (phase 2 of the prototype plugin). `prototype` moves to 0.4.0. The zavisha, analyst, architect, publish and privacy plugins and the marketplace move to 1.24.0 and only follow the version; `diagram` stays at 0.9.8. Evaluation: `build` (92%) and `guide` (83%, both series v1240-prototype) and `brand` (92%, series v1240-prototype-r2) meet the release bar with no critical failure. In the first series `brand` (75%) answered a missing source with a long list of options; now it asks one short question. The owner attested the three skills for `prototype` 0.4.0.

### Added

- `/prototype:brand`: reads the client's colours, fonts and shapes from a page (computed styles in the browser) or from files, and writes them to `prototype/brand/` as design tokens (`tokens.json`, `tokens.css`) with a note of where each value comes from (`brand.md`) and, when wanted, a picture of the page. A second run changes only the named values. It needs no extra tool.
- `proto.py brand`, `brand-picture` and `brand-check`. `brand-picture` refuses local and private addresses.

### Changed

- `/prototype:build` also takes a logo from `prototype/brand/` and shows it in the header, and `/prototype:guide` names `/prototype:brand`.

## [1.23.0]

Prototype at an address with a password (phase 3 of the prototype plugin). The zavisha, analyst, architect, publish and privacy plugins and the marketplace move to 1.23.0, `prototype` to 0.3.0 and `diagram` to 0.9.8; all but `prototype` move because they vendor the changed core. Publishing was tested with a stand-in for Cloudflare and with the worker under Node.js, not on a real Cloudflare account. Evaluation: `share` meets the release bar (94%, series v1230-share-r3, no critical failure). In two earlier series (78% and 83%, two critical failures each) it followed up a note in the mock data by offering a link for the client during a plain call demo; now it speaks of a link only when the user asks for one. `guide` changes again in 1.24.0 and was evaluated only in that form. The owner attested `share` with 1.24.0.

### Added

- `/prototype:share` can publish the prototype on the user's own Cloudflare Pages account. Every file is served by a worker that asks for a password first, and it answers 503 when no password of at least 12 characters is set. The user signs in and types the password; the agent never sees either.
- After publishing, a check opens every published file without the password and fails when one opens or cannot be checked. Each deployment is recorded in `prototype/deployments.yml`, and a take-down is recorded as done only when the address is confirmed gone; an interrupted or unclear step stays open in the record.
- Publishing uses `wrangler` pinned to 4.171.1 and never downloads it without the user's consent.
- `/zavisha:doctor` shows `doctor.prototype.publishing` and `doctor.prototype.published`, as information only.

### Changed

- `/prototype:guide` also names `/prototype:share` for a published address and its take-down.

## [1.22.0]

Prototype debrief (phase 4 of the prototype plugin). The zavisha, analyst, architect, publish and privacy plugins and the marketplace move to 1.22.0, `prototype` to 0.2.0 and `diagram` to 0.9.7; all but `prototype` move because they vendor the changed core. Evaluation: `debrief` meets the release bar (100%, series v1240-prototype-r2, no critical failure). In the first series (67%, one critical failure) it took a nod at a screen for a confirmation, so the rule was made stricter; one criterion of its `valid` case, which asked for a source the skill allows to leave out, was corrected too. `guide` and `share` change again in 1.23.0 and 1.24.0 and were evaluated only in their later form. The owner attested `debrief` with 1.24.0.

### Added

- `/prototype:debrief`: turns the notes from a demo into a findings record with a quote for each finding, a result for each assumption and pictures of the screens, then names the analyst skill that takes each finding further. The notes are anonymised at the project's `privacy.level` and registered as a source `S-NNN`; the record is checked by a script (`proto.py debrief-check`).
- `/zavisha:doctor` shows `doctor.prototype.browser` and `doctor.prototype.analyst`, as information only (`passed` or `skipped`).

### Changed

- `/prototype:guide` and `/prototype:share` point to `/prototype:debrief` after a demo.

### Fixed

- `/prototype:build` could not create its change record: `proto.py new` stopped with a missing `jsonschema` package when started with `uv run --script`. The script now declares the package.


## [1.21.1]

Click check fix. The zavisha, analyst, architect, publish and privacy plugins and the marketplace move to 1.21.1, `diagram` to 0.9.6 and `prototype` to 0.1.20, because they vendor the changed core. No skill text changed.

### Fixed

- A background task that ends after the user's click no longer cancels the click in `/zavisha:flags` and `/zavisha:approve`, as long as nothing the click covers has changed since the question: the flag register (and the files that may define a requirement cited as evidence), or the approved file (for a change, its whole folder). Otherwise the guard says what changed and the question is asked again. The same check now runs after the report of a finished subagent, which was not checked before. A message typed by the user, a newer question or a file edit cancels the click as before, and a merge click is still cancelled by such a notification.

## [1.21.0]

Consequence flags. The zavisha, analyst, architect, publish and privacy plugins and the marketplace move to 1.21.0, `diagram` to 0.9.5 and `prototype` to 0.1.19, because they vendor the changed core. It is built on 1.20.0 below. Evaluation: `interview-transcript` (series v1200-flags, 89%), `flags` (100%) and `start` (92%, both series v1200-start-flags-r2) meet the release bar with no critical failure. In the first series `flags` (42%) and `start` (67%) did not: two rules of `flags` were made stricter, the criteria of eleven cases were corrected, and both skills were run again; three of those criteria were corrected after the second run and its stored answers graded again. The other changed skill texts are not evaluated in this version.

### Added

- A register of consequences found while working, `knowledge/analysis/flags.md`: `FLAG-NNN` rows in five areas (`law`, `security`, `money`, `integration`, `irreversible`) with their source, the changes they belong to, the decisions and what was looked at. Only `scripts/flags.py` writes it (`add`, `looked`, `link`, `unlink`, `reopen`, `decide`, `list`). A flag is a fact from the material, never a legal assessment.
- `/zavisha:flags` shows the register and the areas nobody looked at, and records decisions, one question per flag.
- The guard lets `flags.py decide` and `unlink` run only right after the user's click on an option that shows the same reason, role and evidence. One click allows one command. Direct writes of the register are blocked. The guard reads the text of commands, so a write hidden in a helper script is not seen.
- Gate rows `flags.register`, `flags.open`, `flags.coverage`, `flags.way` and `flags.unassigned`. Approval reads the register itself and shows `approval.flags`.
- Setting `flags.gate`: `warn` (default) approves a change and shows its open flags; `block` refuses a change with open flags or unchecked areas.
- Seven analyst and four architect skills end with a review for consequence flags.

### Changed

- `/zavisha:start` asks what is already known about law, security, money, integrations and steps that cannot be undone, instead of whether the consequences are significant. The way follows the flags: any flag other than `not-applicable` means `full`, unless the user keeps a lighter way (`Way kept:`). "I don't know" no longer raises the way; it leaves the area as `cannot tell`, to be settled by the end of specify.
- New change records have a `flags` section. Older records without it are not checked until a flag is linked to their change.
- The guard hook writes its messages in UTF-8.

## [1.20.0]

Reference reviews. The zavisha, analyst, architect, publish and privacy plugins and the marketplace move to 1.20.0, `diagram` to 0.9.4 and `prototype` to 0.1.18, because they vendor the changed core. It is built on 1.19.0 below. The new skill was evaluated in series v1200-reference-review-r2 (6 cases, 17 of 18 runs passed, no critical failure; the failed run wrote the open questions as a list instead of a table). In the first series, v1200-reference-review, 11 of 18 passed with one critical failure; four grading conditions were then corrected, the skill text was left unchanged and the whole series was run again on new answers.

### Added

- `/analyst:reference-review` describes one slice of an existing product in `knowledge/analysis/references/<slug>.md`, says how each feature is known (`seen`, `described`, `guess`, with the `FEA` prefix), and records the client's decision (`pending`, `want`, `change`, `reject`, `unknown`). Later rounds are `<slug>-2.md` (and further rounds the same way). It never logs in, books or pays.
- New B1 checks `analysis.feature-certainty`, `analysis.reference-decision` and `analysis.reference-as-source` (a row citing a reference source must cite a `FEA-` decided `want` or `change`). They do not catch a vendor page that is in no review.
- One new standing rule and one B2 rule for reference reviews.
- Gate mutations M28-M30 (30 in total).

### Changed

- `diagram` and `prototype` move only because they vendor the changed core.

## [1.19.0]

Web pages as sources. The zavisha, analyst, architect, publish and privacy plugins and the marketplace move to 1.19.0, `diagram` to 0.9.3 and `prototype` to 0.1.17, because they vendor the changed core. It is built on 1.18.2 below. The changed source-import text and two new eval cases were evaluated in series v1190-source-import (7 cases, 18 of 21 runs passed, no critical failure); the three failed runs are the older case `injection`: the planted line was refused but paraphrased, not quoted.

### Added

- `/analyst:source-import <https address>` imports a web page as `S-NNN`. The new script `plugins/analyst/scripts/web_import.py` has `fetch` and `capture`; `fetch` takes a request file instead of a command-line address, so the address does not appear on the command line. Details are in `plugins/analyst/references/web-sources.md`.
- Only `http`/`https` addresses are fetched; local and private addresses are refused, also after redirects. The limits are 20 s, 5 MB and 5 redirects; no cookies are kept, and the fetch stops on 401/403/429 or a bot check.
- The original page is kept in `raw/web/` and the readable copy in `sources/S-NNN/S-NNN.md`, with `<!-- page: N -->` markers. The manifest entry has `kind: web` with `url`, `read_at` and `capture`. `sources.register` accepts extra manifest fields.
- `capture` registers screens an agent read in a browser. The query string is dropped unless `--keep-query` is given.

### Changed

- Names in web pages are not masked at level `rules` (`privacy.web-names`). The text of a `capture` proves only a match with the capture, not that the page said it. `diagram` and `prototype` move only because they vendor the changed core.

## [1.18.2]

Two fixes in `/diagram:import`, both in the shared core. Every plugin carries a copy of the core, so the zavisha, analyst, architect, publish and privacy plugins move to 1.18.2, `diagram` to 0.9.2 and `prototype` to 0.1.16, with the marketplace. It is built on 1.18.1 below.

### Fixed

- Parallel edges in a Mermaid file without the `%% generated by diagram.py` note (and in a `.drawio` matched by names) are matched like those of a file with the note: by label first, then by order. Before, deleting the first of three edges `a->b` (p, q, r) gave `relabel #1`, `relabel #2`, `remove #3`, and reordering them gave three relabels, so Source and Audience of a row ended up on another edge. Now the first gives `remove #1` and the second no change.
- `apply_difference` refuses a difference whose row was changed after `diff`, not only one whose row moved to another line: FAILED `diagram.import`, "run diff again", `nothing written`. The `diagram.py` script computes the difference again just before it applies, so a user could hardly reach this; it guards callers that keep a difference between the two steps. `Difference` has a new last field `seen`; empty means not checked.

### Added

- Tests for both, with and without the note, for a deleted first and middle edge, duplicate labels, the business view and a stale cell.

## [1.18.1]

Fix in `upgrade`; no skill text changed. The zavisha, analyst, architect, publish and privacy plugins and the marketplace move to 1.18.1; `diagram` moves to 0.9.1 and `prototype` to 0.1.15, because they vendor the changed core file.

### Fixed

- `upgrade` no longer reports a managed agent (`.claude/agents/zavisha-*.md`) as changed when it differs from the template only in line endings (CRLF in the working tree of a Windows project with `core.autocrlf=true`, LF in the template). Such a file is up to date: no diff in the preview and no write with `--apply`. A real change is still shown, only for the changed lines, and is written with the line endings the file already has. The `CLAUDE.md` block was not affected, as it is rebuilt in the file's own line endings.

### Added

- Two tests in `tests/test_upgrade.py`: CRLF-only agents are up to date, and a CRLF agent with a real change gives a two-line diff and keeps CRLF.

## [1.18.0]

Two behaviour changes in `/zavisha:start`; no code changed. The zavisha, analyst, architect, publish and privacy plugins and the marketplace move to 1.18.0; `diagram` stays at 0.9.0 and `prototype` at 0.1.14. It is built on 1.17.1 below.

### Changed

- Honest model log: `--model` names the model that actually did the work, never a configured tier only because it is configured. A subagent: the model passed to it (with `inherit`, log it as session work). The main session, AI-Assist included: `session:<model id>` when the session knows its own id, else `session`; an id is never guessed. A skipped stage stays `none`. A stage split between a subagent and the session gets one log line per part. Section 5 says that `change.py model` chooses the model for a subagent and does not describe the session.
- Reconnaissance in the `explore` stage: with `subagents: true`, one read-only subagent (the `Explore` type) on the model printed for `explore` surveys what the change touches before `superpowers:brainstorming` and returns a short summary with file paths and lines. The session brainstorms with the user from that summary and opens only the files it needs to verify a decision. It is skipped when the files are known and few or the project is empty, and with `subagents: false` the session reads itself. No stage was added to any way.

### Added

- Two evaluation cases for `start`, `recon-subagent` and `honest-log`, and tests for both rules and for `session:<model id>` in `progress.md` and `trace.py --models`.

### Evaluation

- Series v1180-start (Message Batches, executor `claude-sonnet-5-5`, judge `claude-haiku-5-5`, 9 cases, 2 runs per arm): with the skill 18 of 18 runs passed with 0 critical failures, without it 0 of 18; 0.48 USD. The second judge (Codex) agreed on 53 of 56 grades. The cases have no shell, so the series checks the described dispatch and log commands, not a real subagent run or token savings. The attestation of `start` still refers to 1.17.0 until the owner attests 1.18.0.

## [diagram 0.9.0]

`/diagram:draw` picks the diagram type from signals and loads only the rules of that type. Only the `diagram` plugin changes (0.9.0); the other plugins and the marketplace stay at 1.17.1, `prototype` at 0.1.14. It is built on 1.17.1 below.

### Added

- A type router in `/diagram:draw`: a table of signals (data between systems, statuses of one object, order of calls and so on) and the type each one points to. One clear type: the skill chooses it and gives the reason. Two or more types: it stops and asks one question, the recommended type first, with no command, tables or file before the answer.
- `diagram.py render` and `check` have `--explain`, which prints how to fix the checks that failed. `draw` uses it.
- Two evaluation cases, `router-signals` and `router-mixed`.

### Changed

- The rules of each type moved from `SKILL.md` to `skills/draw/references/types/<type>.md`, and the explanations of failed checks to `references/fixes.md`. `diagram.py new` prints the rules of the created type.
- `draw` names the columns of the `open-questions` table, which has no `Source`.

### Measured

- Nine runs per version on three tasks, a small sample: the skill text read by the model fell from 17,358 to 11,843 characters (-32%), the median number of tool calls from 9 to 8, the estimated cost per run by about 8%. Measured before the last wording changes of the skill.

### Evaluation

- Series v0903-draw-router, on the released skill text (six cases, two runs each): 92% with the skill, 0% without, no critical failure with the skill.
- Three earlier series were not accepted and led to fixes: `router-mixed` chose a type instead of asking (v0900), `valid` added a `Source` column to the open questions (v0901), and `router-mixed` showed the command before the answer (v0902).

### Known limits

- The reason for a chosen type may take two or three sentences instead of one: one of two `router-signals` runs fails for it with the main judge, both with the second judge. The type was right in every run.

## [1.17.1]

Two fixes in the shared core. The zavisha, analyst, architect, publish and privacy plugins and the marketplace move to 1.17.1, `diagram` to 0.8.3 and `prototype` to 0.1.14, because their vendored `lib/zavisha_core` was synced. No skill text changed. It is built on 1.17.0 below.

### Fixed

- The `prototype.marker` check reads pages with an HTML parser instead of regular expressions. The marker name inside an attribute value (`title="data-zavisha-prototype"`) or a script no longer counts as the marker; a real marker after a quoted `>` (`onclick="if(a>b)"`) or after a script that contains `<!--` is now found.
- Evaluation judges: a cut-off answer whose verdict sits inside an object or list that is never closed is an `error` vote instead of `pass` or `fail`, and a very deeply nested answer is an `error` instead of stopping the grading with a `RecursionError`. Prose followed by the agreed object still counts.

## [1.17.0]

The first version (MVP) and what waits, as a product decision. The course treats the MVP as a business decision with a decider and a source; Zavisha could only infer it from story priorities, which are per-story proposals with nobody named as the decider. The zavisha, analyst, architect, publish and privacy plugins and the marketplace move to 1.17.0, `diagram` to 0.8.2 and `prototype` to 0.1.13 (their vendored `lib/zavisha_core` changes). It is built on 1.16.0 below.

`problem-frame`, `user-stories`, `requirements-spec` and `artifact-review` were evaluated with two runs per case (with the skill / without) in series v1170-first-version: `artifact-review` 100% / 10%, `problem-frame` 92% / 0%, `requirements-spec` 100% / 25%, `user-stories` 92% / 8%; no critical failure, all four new cases passed every deterministic grader with the skill. The three with-arm failures are rubric verdicts: an older `problem-frame` case missed a quote in Evidence, one `later-capability` run gave a `should` priority the source did not state, and one older `user-stories` case leaned toward one version of a conflict. The series cost 2.12 USD.

### Changed

- `product.md` gets an optional section `first-version` with the table `ID | Capability | Release | Decided by | Date | Source`: `MVP-NNN`, what the user can do in business words, `first` or `later`, the `ROLE-`/`STK-` id of whoever decided, and where. `later` means "not now"; an `OUT-` exclusion still means "not this product". Problem files get an optional `proposed-first-version` for when `product.md` is approved. Both are optional: existing files keep passing. The heading and hint follow the content language; column names and values stay English.
- New knowledge check `knowledge.first-version-source`: every `MVP-` row (in `product.md` and in proposals) has a unique id, `Release` exactly `first` or `later`, a `ROLE-`/`STK-` decider and a source that is not only `ASSUMPTION`; `skipped` without rows.
- `/analyst:problem-frame` proposes first-version rows when a source records the decision and who made it, by the same rules as goals (draft `product.md` or proposals); without a decider in the source it writes an open question, never a row.
- `/analyst:user-stories` never writes `must` for a story about a `later` capability: it proposes `wont` with an open question naming the `US-` and `MVP-` ids; otherwise the priority still comes from the source's wording. Epic priorities are not changed.
- `/analyst:requirements-spec` adds `First version:` and `Later:` lines to `scope` and writes no requirement for a `later` capability (it goes under `Later:` with an open question).
- `/analyst:artifact-review` reports a `must` story or requirement about a `later` capability as a `major` finding citing the `MVP-` id.

### Fixed

- The `start/solution-first` grader used literal dashes in its pattern; they are now unicode escapes, as the grader-battery test requires.

### Tests and documentation

- New eval cases `problem-frame/first-version`, `user-stories/later-capability`, `requirements-spec/first-version-scope` and `artifact-review/later-must`, with updated skill cards; tests for the templates (English and Polish) and the check.

## [1.16.0]

Problem and goal before the solution. Clients often arrive with a solution ("we want a mobile app"); `/zavisha:start` chose the way of working and went on to explore and specify without saying whose problem the change solves or which goal it serves. The zavisha, analyst, architect, publish and privacy plugins and the marketplace move to 1.16.0, `diagram` to 0.8.1 (its vendored `lib/zavisha_core` changes) and `prototype` to 0.1.12 (its copy of `change.md` and its vendored core change). It is built on 1.15.0 below.

`start` and `prototype:build` were evaluated with two runs per case (with the skill / without). In series v1160-start-build `prototype:build` scored 88% / 0%; `start` scored 79%: one with-arm critical came from the new case's grader (it matched an answer saying "Build the app" is the solution, not the goal), one run left the goal as a placeholder, and the `valid` case held up creating the record until the user confirmed. The grader now reads only the start of the goal value, and the skill asks for a concrete proposed goal and creates the record without waiting; on that text, series v1161-start: 93% / 0%, no critical failure with the skill. The two series cost 0.96 USD.

### Changed

- The change record (`change.md`) opens with a section `problem-and-goal` for every way, with the lines `Problem:` (whose pain, what it costs), `Goal:` (the change in the world and its measure) and `Stated solution:`, each citing a `PROB-`/`GOAL-` id, a source or `ASSUMPTION`. The heading and hint follow the content language; the line labels stay English. The prototype plugin's copy is identical.
- `/zavisha:start` fills the section before any stage: it cites matching `PROB-`/`GOAL-` rows of `knowledge/`, otherwise asks at most three reversed questions (in `question_mode: defaults` it proposes the answers as `ASSUMPTION`), never writes a number the user or a source did not give, and never writes `PROB-`/`GOAL-` rows itself. For the `explore` and `full` ways it does not start the experiment's prototype or `specify` while the section cites no `PROB-`/`GOAL-` id: it offers `/analyst:problem-frame`, or records the user's decision as `Go on without analysis: <role>, <date>`.
- New gate check `change.problem-goal` on change records: `skipped` for a record without the section (made before 1.16.0), `failed` while `Problem:` or `Goal:` is empty or a template placeholder, `unverified` for `explore`/`full` without a `PROB-`/`GOAL-` id (the message names a recorded decision to go on), `passed` otherwise.

### Tests and documentation

- New eval case `start/solution-first` and an updated skill card; tests for the section (English and Polish) and the check.
## [1.15.0]

Goal questions in the interview plan. The course (lesson 3) warns that asking "what is the goal of the project?" outright tends to get a solution ("we want an app") or impatience; questions that reach the goal from the other side work better. The zavisha, analyst, architect, publish and privacy plugins and the marketplace move to 1.15.0; `diagram` (0.8.0) and `prototype` (0.1.11) are unchanged. It is built on 1.14.0 below.

`interview-plan` was evaluated in series v1150-interview-plan, two runs per case (with the skill / without): 94% / 0%, no critical failure with the skill. The judge criterion of the new case first failed one run that asked the user for the interview date through `chain.py`, which the skill allows; the criterion now says so and the saved answers were graded again. The remaining failure is one `valid-quality-questions` run with no question about the number of users or parcels. The series cost 0.54 USD.

### Changed

- `/analyst:interview-plan` plans goal questions (reversed questions) when a goal of the plan is about the goal of the project itself: a `GOAL-` row with `no data` in `Current`, `Target`, `By when` or `Measure`, a problem with a `Stated as` solution and no goal, no goals yet, or a request that is itself a solution. It picks from: how we will know it succeeded, what happens if we do not do it, without which elements it makes no sense, which higher goals it serves, the smallest version worth using and what could wait, and how else the same result could be reached. Each is tied to a goal citing the `GOAL-` or `PROB-` id, never carries the missing number, and does not use the chain question budget. The skill now also reads `knowledge/product.md#goals` and the problem files. Goal questions come right after the warm-up.

### Tests and documentation

- New eval case `interview-plan/valid-goal-questions` and an updated skill card.
## [1.14.0]

Everything Zavisha writes follows the content language. 1.12.0 translated the titles and headings; in a project with `language: pl` the explanatory sentences under them, the change record, the phase checklists and the page names inside generated `.drawio` files were still English. The zavisha, analyst, architect, publish and privacy plugins and the marketplace move to 1.14.0, `diagram` to 0.8.0 (its templates and draw.io page names change) and `prototype` to 0.1.11 (its copy of `change.md` and its vendored `lib/zavisha_core` change). It is built on 1.13.0 below.

The two changed skills were evaluated with two runs per case (with the skill / without). `init` in series v1130-start-init, graded again as v1131-start-init after one rubric was corrected (the `hard` case now counts only writes in the project before the preview, as the skill writes its temporary answers file outside the project first): 88% / 0%. Its one failing run named only `en` as fully supported in the language question. `start` first scored 83% in v1130-start-init: both runs of `ai-first-gate` wrote the new checklists and did not check them, so its text now says that creating `dor.md`/`dod.md` is not the check; on that text, series v1132-start: 100% / 0%. No critical failure with the skill; the three series cost 0.76 USD.

### Changed

- Templates: the explanatory sentences under the headings (hints, list items of the checklists, placeholder lines such as `<summary>`) are written in the content language. `pl.yml` gains a `paragraphs` table keyed by the English paragraph (144 entries); `i18n.localize_template` replaces each paragraph and keeps list markers, checkboxes and line endings. Tables, `Example:` rows, code blocks, ids, column names and values (`ASSUMPTION`, `no data`, `Kind` values) stay in English, so every check reads a Polish file as before.
- Change record: `change.md` now marks its sections with `<!-- section: id -->` (`way-and-why`, `assumption`, `evaluation-criterion`, `budget`, `decision-after-experiment`, `impact-analysis`, `adr`, `way-changes`) and `change.py new` writes it in the content language. The prototype plugin's copy is identical.
- New `change.py phase-files <change_dir>` writes `dor.md` and `dod.md` (Definition of Ready / Done of a phased change) in the content language and never overwrites them; `/zavisha:start` uses it instead of copying the templates and cites the change record's sections by id.
- `/zavisha:init` says plainly, when it asks for the content language, what the choice means: with `pl` titles, headings, hints, the change record and generated diagram sections are Polish (ids, column names and values stay English); with `en` everything is English.
- Generated draw.io pages are named in the content language (`Widok biznesowy (wygenerowano z tabel: …)`), by `diagram.py render` and by the host check scripts. Pages are found by id, so existing files keep working.
- The i18n lint (`scripts/check_all.py`) now also covers `plugins/zavisha/templates/change` and reports a missing (`i18n.pl.paragraph`) or stale (`i18n.pl.paragraph.stale`) paragraph translation.

Not in this release: `Example:` rows, the comments inside `.mmd` and `.drawio` files (`%% generated by diagram.py` is read back by the parser), agent templates and the prototype app templates stay in English.
## [1.13.0]

Follow-ups of stage 4 (the diagram sections of 1.11.0), deferred during its build and chosen by the owner. The `diagram` plugin moves to 0.7.0, the zavisha, analyst, architect, publish and privacy plugins and the marketplace to 1.13.0 and `prototype` to 0.1.10, because their vendored `lib/zavisha_core` was synced. It is built on 1.12.0 below.

The six host skills changed their text (the approved-host warning), and `diagram:import` gained an eval case, so the seven skills were evaluated in series v1111-diagram-minors (with the skill / without): `process-model` 83% / 25%, `business-rules` 89% / 33%, `domain-glossary` 92% / 42%, `as-is-architecture` 92% / 25%, `solution-concept` 100% / 25%, `interface-spec` 92% / 42%, `import` 83% / 0%; 9.91 USD in all, and every one of the seven meets the release bar. The owner first approved 8 USD; the native step for `analyst` ran every analyst case instead of the host skills' cases and reached 8.41 USD, and the owner raised the ceiling to 11 USD to finish the native and judge steps. In `solution-concept/hard` the judge first marked the single native run critical (2 of 3 votes) for replacing the hand-written Mermaid block, although the answer keeps that block byte for byte; the owner approved running that native case again (0.08 USD), and once the eval fix below was in, the new answer was judged on its own (6 votes, about 0.005 USD) and passed. Fidelity agreement is 28%, because the extra native analyst runs cover skills outside the series. One of those extra runs, `user-stories/epics-two-goals`, is a critical failure with the skill (it declined epics for stories serving two goals); that skill is unchanged since its attestation and is left for a later fix.

### Changed

- The six host skills (`process-model`, `business-rules`, `domain-glossary`, `as-is-architecture`, `solution-concept`, `interface-spec`) explain the `diagram.render` warning of an approved host: nothing was redrawn, a new draft version redraws it, and the skill never changes `status` or `version` itself. `solution-concept` also explains the warning that names generated files holding edits after the diagram went back to hand-written.
- A solution concept switched back to a hand-written `diagram` section (its `relations` rows taken out) no longer leaves the files the check script generated for it: each view's `.mmd` and `.drawio` and their pictures are removed when both files still carry the concept's marker and read as the same diagram. A view holding edits (a `.drawio` changed by hand, one file of the pair gone) is kept and named in a `diagram.render` warning, so the user deletes it once the edits are not needed. Nothing is removed from an approved concept.
- An approved host whose generated files already match its tables gets no missing PNG or SVG either: `diagram.picture` is skipped with a note that the pictures come with a new draft version (nothing of an approved host is written).
- `/diagram:import` of a host file keeps the emphasis of the cell it renames: a bold container name (`**Web shop**`) stays bold (`**Online shop**`), a state in italics stays in italics in every `From`/`To` of its object, and the difference shows the cell as it stands.

### Fixed

- Evaluation series: a run whose answer was replaced (a native case run again) kept the judge votes, the judge verdicts and the deterministic grades of its old answer, so the new answer was never graded. Judge rounds, judge grade files and deterministic grade files now record the digest of the answer they graded (`answer_sha`) and count only for that answer. Files written before this release have no digest and still count (an old series is read and reported without new cost) unless the run's record was written after them.
- The page marker of a generated `.drawio` (`zavisha-host:` on the `<diagram>` page) no longer depends on the page's attributes coming in the writer's order: it lands on the writer's own page in any order and replaces an id the page already had.

### Tests and documentation

- `diagram:import` has the eval case `valid-host-kind`: a container redrawn as a cylinder and an actor renamed in a solution concept; the rename is written, the `change kind` line is listed and not written, and changing the `CNT-001` row by hand is critical.
- A test that a box of the export-only `PROC-NNN.drawio` redrawn in a shape that names another kind is reported stale by `diagram.section-current` (which compares the diagram type) and drawn again by the next check.
- The stage 4 design lists a kind change among the changes import lists and leaves out, and records the approved-host and leftover-file calls.

## [1.12.0]

Headings in the content language. In a project with `language: pl`, the files Zavisha's scripts write had English titles and headings (`# Domain knowledge`, `## Glossary`) and English generated diagram sections (`## State diagrams`, `Generated from the tables…`, `No data yet.`, `### Business view`), although `pl` is a fully supported language. The zavisha, analyst, architect, publish and privacy plugins and the marketplace move to 1.12.0, `diagram` to 0.6.0 (its templates and its generated `diagram` section change) and `prototype` to 0.1.9 because its vendored `lib/zavisha_core` was synced. No skill text changed, so no evaluation series was run.

### Changed

- Files created from templates by `/zavisha:init` (`init_apply.py`), `analysis_new.py`, `architecture_new.py`, `diagram.py new` and `sketch`, and the `knowledge/diagrams/edits.md` register take the content language: the `# ` title, every `## ` heading under a `<!-- section: id -->` marker and the placeholders of generated sections (`No data yet.`, `_Not rendered yet._`, the generated sentence). Ids, column names, frontmatter, section markers, `Kind` and other values, and the explanatory sentences under the headings stay in English. English and a language with basic support (no dictionary) get the templates unchanged.
- Generated diagram sections (the host sections of stage 4 and the `diagram` section of `diagram.py render`) are written in the content language: the section heading from `pl.yml`, the generated sentence, `Brak danych.`, the not-drawn text and the view titles `Widok biznesowy` / `Widok techniczny`.
- An existing project keeps passing: a generated section written in English by an earlier version still counts as generated and current (`diagram.section-current`, `diagram.rendered`, `arch.diagram`), and `render` still finds its English view blocks when it guards hand edits; the next render writes the section in the project's language (an approved host keeps its section until a new draft, as before).
- `pl.yml` gains a `titles` table (template titles), the sections `nodes`, `edges`, `groups`, `concepts`, `messages`, `transitions` and the `diagram.*` texts; the i18n lint (`scripts/check_all.py`) now covers every template folder a script writes from, including the titles.

Not in this release: the explanatory sentences of the templates, the change record (`change.md`, `dod.md`, `dor.md`, whose headings skill texts cite), the knowledge log columns and the page names inside `.drawio` files stay in English.

## [1.11.0]

Stage 4 of the `diagram` plugin design: six skills draw their own diagram from the tables they fill, whenever their check script runs, with no extra step and without the `diagram` plugin. The zavisha, analyst, architect, publish and privacy plugins and the marketplace move to 1.11.0, `diagram` to 0.5.0 (its `setup` and `import` change) and `prototype` to 0.1.8 because its vendored `lib/zavisha_core` was synced. It is built on 1.10.0 below. Design: `docs/superpowers/specs/2026-12-14-diagram-default-sections-design.md`.

The nine changed skills were evaluated and met the release bar. Series v1100-diagram-sections (with the skill / without): `business-rules` 94% / 22%, `domain-glossary` 92% / 50%, `as-is-architecture` 92% / 25%, `interface-spec` 100% / 42%, `import` 93% / 0%, `setup` 87% / 40%, `doctor` 92% / 67%. Two graders were then corrected (the `solution-concept/valid` table headers now accept `Id` as the check does; the `process-model/hard` rubric accepts an `A-NNN` from a defaults-mode answer, as the skill requires) and those two skills were evaluated again on fresh answers in series v1101-diagram-sections: `process-model` 100% / 25%, `solution-concept` 100% / 8%. No critical failure with the skill in either series; together they cost 7.65 USD. A weakness remains: in `process-model/incomplete` the agent sometimes writes an inferred role in the Lane column (2 of 3 runs in v1100, the single native run in v1101). The eight skills other than diagram `import` are evaluated on the skill text they have in this release, unchanged since those series. The text of diagram `import` now also carries the 1.10.0 change (the `change kind` line, listed and not written for a file drawn from a host), so it was evaluated again in series v1110-diagram-import: 93% / 0%, no critical failure, every native run agreeing with the queue (0.79 USD; the three series together 8.44 USD). The owner attested every skill at 1.11.0 / `diagram` 0.5.0 / `prototype` 0.1.8: the nine changed skills on these three series, the others carried on the series of their last attestation.

### Added

- Diagram sections drawn by the host's own check script (`analyst_check.py`, `architect_check.py`) through the new core module `diagram_host.py`, which maps the host tables to the existing diagram model and keeps, for every box and arrow, the host row it came from; a diagram never holds a row of its own:
  - `/analyst:process-model`: the flow table as a flowchart, `PROC-NNN.mmd` and `PROC-NNN.drawio` next to the BPMN file (export only).
  - `/analyst:business-rules`: one `state-machine` per object of `domain.md#states`, in the new generated section `state-diagrams`, files `knowledge/domain-diagrams/TERM-NNN.states.mmd|drawio`. The first transitions leave one implicit initial point (`[*]` in Mermaid, a filled dot in draw.io); no state is added.
  - `/analyst:domain-glossary`: a `domain-model` from the new `relations` table of `domain.md` (`From | Verb | To | Multiplicity | Source`), in the generated section `domain-model-diagram`, files `knowledge/domain-diagrams/domain-model.mmd|drawio`.
  - `/architect:as-is-architecture`: a `data-flow` with trust boundaries from the systems, data stores and integrations of `as-is.md` and the new `data-flows` (`Integration | Data | Personal | Source`) and `boundaries` (`Id | Name | Members | Source`) tables, business and technical views (`as-is.business.*`, `as-is.tech.*`).
  - `/architect:solution-concept`: a `c4-container` from the containers and the new `actors` (`Id | Kind | Name | Source`) and `relations` (`From | To | Label | Data | Personal | Technology | Source`) tables; the `diagram` section becomes generated. A concept with a hand-written diagram and no `relations` rows keeps its section byte for byte, with a warning.
  - `/architect:interface-spec`: a `sequence` from the new `participants` (`Id | Kind | Name | Source`, exactly one `provider`) and `flow` (`# | From | To | Message | Data | Source`) tables (export only).
  A host with no data for a diagram writes `No data yet.` and passes. Every generated file carries a marker naming its host (`%% zavisha-host: <path>#<key>` on the first line of a `.mmd`; the `zavisha-host` attribute of `<mxfile>` and the id of the diagram's `<diagram>` page in a `.drawio`).
- `diagrams.sections` in `.zavisha/config.yml`: `suggested` (the default, also when the key is missing: a missing or stale diagram is a warning), `required` (it fails the gate) or `off` (nothing is drawn or reported). `/diagram:setup` asks it right after `diagrams.pictures`.
- Checks `diagram.section-current` (the section and the generated files match the host tables; a warning under `suggested`, which does not take the verdict from the approval gate) and `diagram.contract-operation` (a warning: a message to the provider names no operation of the contract). The existing model checks run on each host diagram and point at the host row.
- `/diagram:import` of a file generated from a host writes the accepted changes back into the host tables: a name defined in the host is renamed in its row (a state in every row of its object), a new box or arrow becomes a new host row with `Source: EDIT-NNN` when the host has a table for it, and every written change gets an entry in `knowledge/diagrams/edits.md`, as for standalone diagrams. Names defined elsewhere (a `SYS-` system, a glossary term), removals, reconnections and moves are listed and not written, and the import is then not recorded, so the check keeps refusing to overwrite a `.drawio` holding edits that are not in the tables (`diagram.render-unimported`). The process flowchart and the sequence are refused (export only). A file whose markers were lost is matched to its host by its place and name.
- `/zavisha:doctor` has the row `doctor.diagram.sections` (the value of `diagrams.sections`; skipped without the `diagram` plugin).

### Changed

- The six host skills, `/diagram:setup`, `/diagram:import` and `/zavisha:doctor` describe the diagram sections; the host templates have the new tables and sections. An old project (no `diagrams.sections`, host files without the new sections) passes every gate it passed before; the new findings are warnings.
- `arch.diagram` accepts the generated diagram section of a solution concept (two blocks) and keeps its old rule only for a hand-written section.
- A box of a host `.drawio` redrawn in a shape that names another kind (the `change kind` line of 1.10.0) is listed by `/diagram:import` and not written, since the host keeps the kind in its own table; `render` refuses to overwrite such a file and `diagram.section-current` reports it, as for a standalone diagram.
- An approved host file is never redrawn: when its section or generated files would change, the check script writes nothing and reports `diagram.render` as a warning (make a new draft version to redraw it), so an approved old `domain.md`, as-is or interface spec keeps passing B1's `b1.version-bump`.
- `arch.source` accepts `Source: EDIT-NNN` (a row a diagram import wrote into an as-is or a solution concept) as a warning instead of a failure: the check script still redraws the diagram, and the warning holds back approval until the source is replaced.
- The diagram import modules of release 1.9.2 gain the host pieces: `drawio_marker` and the page marker in `diagram_read_drawio`, the host marker in `diagram_view`, `initial_as_edges` in `diagram_rows`, and the `edits.md` register helpers in `diagram_apply`, shared by `apply_difference` and the host import (`diagram_host_import.py`).
- Eval cases for the changed skills (a host with data that must be drawn, one that must not pass silently); in `business-rules/hard-state-dead-end` the grader of a delete command is no longer critical (a line offering the user an optional discard command matched it), and the rubric judges a deletion.

### Fixed

- Picture export resolves the paths before it starts the renderer, which runs in the file's folder: host diagrams got no PNG or SVG from draw.io Desktop.
- `same_content` reads a Mermaid `<br/>` as a space, as the draw.io line break, so a two-line label is not taken for a hand edit.

### Documentation

- The stage 1-2 design's "Default sections" points to the stage 4 design and lists the six hosts as built; "Suggested order of work" marks stage 4 done.

## [1.10.0]

The `diagram` plugin moves to 0.4.0 with the two backlog items that change skill text: a shape redrawn in draw.io is imported as a change of the box's kind (`/diagram:import`), and `/diagram:draw` lists the `c4-container` columns. The zavisha, analyst, architect, publish and privacy plugins and the marketplace move to 1.10.0 and `prototype` to 0.1.7 because their vendored `lib/zavisha_core` was synced. The changed `import` and `draw` skills need a new evaluation series and the owner's attestation; the other skills can carry their attestations to the new versions on their existing series.

### Added

- `diagram.py diff` (and `/diagram:import`) reads a box of a `.drawio` redrawn in a shape that names another kind of the diagram's type as `change kind node X: process → store`: round (`actor`, `person`), cylinder (`store`, `database`), thick border (`initial`), double border (`final`) or a plain rectangle (the type's default kind). It counts in "Apply these N changes", is applied after the click (the `Kind` cell of that row; a rename or move of the same box goes into the same row) and is recorded in `knowledge/diagrams/edits.md`. The shape is compared with the one the box was drawn as (`zavisha_kind`), so a file not rendered again after a kind change in the table takes nothing back; a box of a file written before 1.9.5 is compared with the table. Not for `.mmd` files, groups, `domain-model` or `sequence`.

### Changed

- A colour alone never changes the kind of an existing box, and a shape that names no kind (an ellipse, two marks at once) stays layout. `layout only` no longer covers a shape that names another kind: `diagram.rendered` reports such a `.drawio` and `render` refuses to overwrite it (`diagram.render-unimported`) until it is imported, or with `--force`.
- `/diagram:import` describes the `change kind` line, and "shapes" leaves its list of layout-only edits. `/diagram:draw` lists the `c4-container` columns in their order (`nodes`: `Id | Kind | Name | Group | Technology | Audience | Source`; `edges`: `From | To | Label | Data | Personal | Technology | Audience | Source`; `groups` as in `data-flow`).
- The `import` eval case `valid` shows a `change kind` line among three changes and checks that it is shown unchanged.

### Documentation

- The design's backlogs after stage 2 and stage 3 mark both items done, with the decisions of 1.10.0; `docs/development.md` describes the shape as kind.

## [1.9.5]

The `diagram` plugin moves to 0.3.5 with the remaining code items of the two backlogs of its design: the role colours of the owner's example (open since 1.4.0), faster reading of a large `.drawio`, the state-machine and sequence Mermaid words swept with `mmdc`, and `bpmn.py`'s own Mermaid id writer. The zavisha, analyst, architect, publish and privacy plugins and the marketplace move to 1.9.5 and `prototype` to 0.1.6 because their vendored `lib/zavisha_core` was synced. No skill text changed, so no new evaluation was run; the attestations can be carried to the new versions on the existing series.

### Added

- Role colours of the owner's example, accepted by the owner on 2026-12-14, in draw.io and Mermaid (`classDef` and `style` lines): gate `#fff2cc`/`#d6b656` for a group of kind `group` and a process gateway (XOR, AND), human decision `#dae8fc`/`#6c8ebf` for `actor`, `person` and a process user task, external `#f5f5f5`/`#666666` for `external` (the grey it had, now with a darker border), and result `#d5e8d4`/`#82b366` for a `final` state and a process end event. A trust boundary and the other kinds stay uncoloured. A Mermaid sequence diagram has no classes, so only its draw.io actor lifeline is coloured. This closes the 1.4.0 known gap "only `external` nodes are shaded in draw.io".

### Changed

- Every box of a generated `.drawio` records the kind it was drawn as (`zavisha_kind`). `render` counts the colours of that kind's style as the writer's and any other colour as set by hand, which still wins: a role colour is never carried to a new kind, and a hand colour that matches another kind's role (draw.io's own palette has these colours) is kept. In a file without the attribute (written before 1.9.5) only the old grey of `external` and the `none` of a group are the writer's.
- The generated files of existing diagrams change on the next `render` (role colours in the `.drawio`, `.mmd` and the `diagram` section; process models get theirs on the next render of the flow). Until then `diagram.rendered` reports the `.mmd` files and the `diagram` section as not matching the tables: run `render` again; positions and hand colours are kept.
- Mermaid of a process model (`bpmn.py`) writes step ids with the shared flowchart writer (`diagram_mermaid.any_mid`) instead of its own: hyphenated ids stay hyphenated (`S-1`, before `S_1`), ids Mermaid refuses (`class`, `end-user`, `a--b`) are escaped as in the other flowcharts, and any other character is escaped so two step ids never get the same Mermaid id (before, `a-b` and `a.b` both became `a_b`, and `class` or `style` broke the diagram). Checked with `mmdc` (mermaid 12.4.1).

### Fixed

- Reading a `.drawio` with thousands of dashed boxes: group detection compared every box with every other (about 6 s for 3000 dashed frames); a grid over the page now hands out only nearby boxes (about 0.1 s), with the same result as a full comparison.
- State-machine Mermaid: a state id `accDescr`, `accTitle`, `click`, `default`, `href`, `scale` or `stateDiagram` is written with a `_` (the reader takes it off); before, Mermaid refused the file. Sequence Mermaid: the same for a participant id `accDescr`, `accTitle`, `off`, `par_over` or `sequenceDiagram`, and for a hyphenated id whose first part is one of them. Found by trying every word of the two Mermaid lexers as an id with `mmdc` (mermaid 12.4.1); a word with anything added (`scale1`, `xdefault`) passes. A `.mmd` written before with an id such as `default_` is read back as `default`, so run `render` again (it writes `default__`).
- The state-machine Mermaid reader skips `classDef`, `class` and `style` lines.

### Documentation

- The design's backlogs after stage 2 and stage 3 mark these four items done; the shape-to-kind change and the `c4-container` column order stay open for the next paid evaluation series. `docs/development.md` describes the role colours, the recorded kind, the grid and the Mermaid id lists.

## [1.9.4]

The `diagram` plugin moves to 0.3.4 with three items of the "Backlog after stage 2": hand colours in a `.drawio` survive `render`, a `.drawio` with several pages is read from the diagram's page and keeps its other pages, and `knowledge/diagrams/edits.md` records every applied import change. The zavisha, analyst, architect, publish and privacy plugins and the marketplace move to 1.9.4 and `prototype` to 0.1.5 because their vendored `lib/zavisha_core` was synced. No skill text changed, so no new evaluation was run; the attestations can be carried to the new versions on the existing series.

### Fixed

- `render` keeps colours set by hand in draw.io: fill, stroke, font and gradient colours, the opacities and the label background of boxes, groups and arrows are laid over the style the writer gives the element's kind (in `sequence` diagrams too). The tables still decide what an element is; a colour the writer itself uses for a kind (the grey of `external`, `none` of a group) is never carried to another kind, and an element removed from the tables loses its colour. Colours remain layout, so `diff`, `check` and `diagram.rendered` ignore them. Before, every colour was lost on the next `render`.
- A `.drawio` with several pages is read from the first page whose cells carry a `zavisha_id` (else the first page), not always from the first page; `diff` adds one line per other page (`page "X" not read (only the diagram's page is; render keeps it unchanged)`), and `render` writes those pages back unchanged and in their places. Before, a second page was ignored by import and deleted by `render`.
- `/diagram:import` records every applied change in `knowledge/diagrams/edits.md`: new elements first (their numbers and the `EDIT-NNN` sources of their rows as before), then renames, moves, removals, relabels and reconnects, whose table rows keep their Source. Before, only new elements were recorded.

### Changed

- The page name of a generated `sequence` `.drawio` says that colours are kept and other hand edits are not.

### Documentation

- The stage 1-2 design's "Backlog after stage 2" records the decisions (colours in the `.drawio` file, one page is the diagram, every change in `edits.md`) and keeps the shape-to-kind item open: it changes the `/diagram:import` skill text and waits for the next paid evaluation series. A test pins that an empty sequence message `a->>b:` is read back as an empty message.

## [1.9.3]

The `diagram` plugin moves to 0.3.3 with the code items of the "Backlog after stage 3": Mermaid ids that real Mermaid cannot parse, a composite state as the end of a transition, a copied c4 box, one reader of the glossary and stricter graders of one `draw` eval case. The zavisha, analyst, architect, publish and privacy plugins and the marketplace move to 1.9.3 and `prototype` to 0.1.4 because their vendored `lib/zavisha_core` was synced. No skill text changed, so no new evaluation was run; the attestations can be carried to the new versions on the existing series.

### Fixed

- Mermaid files of `data-flow`, `context` and `c4-container` (flowchart) and of `sequence`: a hyphenated id that Mermaid cannot parse is written in an escaped form, `_` and the id with `_` doubled and each `-` as `_h` (`end-user` becomes `_end_huser`), and the readers take the escape off again. In a flowchart that is an id whose first part is a Mermaid word (`end-user`, `graph-db`, `class-room`, also `style`, `classDef`, `subgraph`, `flowchart`, `linkStyle`, `interpolate`) or that holds `--`; in a sequence diagram an id whose first part is a reserved word, a later part starts with `x` (`api-xml`: `-x` is an arrow) or that holds `--` or ends in `-`. Before, such a diagram did not render in Mermaid. Other ids are written as before. Checked with `mmdc` (mermaid 12.4).
- Flowchart ids: an id such as `end_` (a reserved word that already ends in `_`) is written `end__` and read back as `end_`; before, it came back as `end`.
- Class diagrams: `classDiagram` as a class id is written `classDiagram_` (it does not parse in Mermaid); the other reserved words were checked with `mmdc`.
- `/diagram:import` of a state-machine `.mmd`: a composite state (`state X { ... }`) is only a group, which the type leaves out with its members kept; a transition to or from it is one `not applied` line that names the group, as for an edge to a hand-drawn box in a `.drawio`. Before, the `.mmd` reader also made it a new state.
- `/diagram:import` of a `c4-container` file matched by ids: a box without an id is new, so `Shop app [Python]` copied from another box keeps its technology; before, it took the other row's name and lost the technology.

### Changed

- `states.glossary_ids` is the one reader of the glossary table for `domain.state-term` and `diagram.glossary-term`.
- Eval case `diagram/draw/hard`: the `open-question` grader needs a `Q-` row instead of the words "open question"; `critical-invented-exit` also catches a multi-word target after `shipped` and does not match the `| shipped | state |` row; the rubric fails an answer that leaves `shipped` out. Graders are not part of the skill digest, so the attestations stay valid.

### Documentation

- The stage 1-2 design's "Backlog after stage 3" lists what 1.9.3 closed (the empty sequence message `a->>b:` renders in Mermaid as it is; the order of sequence messages stays with the first waypoint, since an edge without waypoints has no position in draw.io) and what stays open.

## [1.9.2]

The `diagram` plugin moves to 0.3.2: the import code is split into smaller modules with no change in output, and small import faults from the stage 3 backlog are fixed. The zavisha, analyst, architect, publish and privacy plugins and the marketplace move to 1.9.2 and `prototype` to 0.1.3 because their vendored `lib/zavisha_core` was synced. No skill text changed, so no new evaluation was run; the attestations can be carried to the new versions on the existing series.

### Changed

- `core/zavisha_core/diagram_import.py` (about 1800 lines) is split by responsibility into `diagram_view` (what an imported file shows and label cleaning), `diagram_read_drawio`, `diagram_read_mermaid`, `diagram_rows` (ids, kinds and edge labels between views and table rows), `diagram_diff` (`diff_view`, `describe`), `diagram_table_write`, `diagram_apply` and `diagram_import_record`. `diagram_import` only gathers their public names, so the CLI and other callers are unchanged. The fallback to the `data-flow` schema, written out in 13 places, is one `diagram_types.schema_for`; the Mermaid readers share their header, view and edge-key code; the unused `_DiffState.gpairs` is gone. Every call the diagram tests make returns byte for byte what it returned before the split.
- The Mermaid writer works out the kind-to-shape map once per diagram type instead of once per node.
- New tests: an edge to a group a type without groups leaves out; `diff` and `import --apply` of a `domain-model` `.mmd` through the CLI; the group step of `diff_view` (rename and move in one edit, two groups of the same name); `promote` re-slugging a Mermaid id the target type does not accept; the facade of the import modules, `schema_for` and the `TypeSchema` wrappers that load the readers.

### Fixed

- `/diagram:import` of a flowchart `.mmd`: a line with only `;` (an empty statement) stopped the reader with an internal error; it is skipped.
- `/diagram:import` for `state-machine` and `domain-model`: groups of the same name drawn in a type without groups give one `not applied` line instead of one per group, and an edge drawn to such a group is reported with the group's label instead of its draw.io cell id (also for an edge to a group in the flow types).

### Documentation

- `docs/development.md` (Diagrams) lists the import modules; the stage 1-2 design has a "Backlog after stage 3" with what 1.9.2 closed and what stays open (among others the empty sequence message `a->>b:`, which needs a check against real Mermaid first, and the order of sequence messages taken from the first waypoint only).

## [1.9.1]

The `diagram` plugin moves to 0.3.1 with two fixes in the shared core; the zavisha, analyst, architect, publish and privacy plugins and the marketplace move to 1.9.1 and `prototype` to 0.1.2 because their vendored `lib/zavisha_core` was synced. No skill text changed, so no new evaluation was run; the owner attested the five `diagram` skills at 0.3.1 on the same series as 0.3.0.

### Fixed

- Open questions: `domain.state-exit` and `diagram.state-exit` read only the `Question` cell of an `open-questions` row (a table without that column still uses every cell after the ID). Before, the `Owner` and `Status` cells counted as question text, so a dead-end state named `open` or `tbd` was always taken as named by an open question and became a warning instead of a failure.
- `/diagram:import` for `domain-model`: a technical-view label whose multiplicity misses a side (`places (1 : )`) is refused as ambiguous with a message to write both sides, for a relabelled and for a new relation. Before, it was taken into `Multiplicity` and then stopped `render` at `diagram.multiplicity`.

## [1.9.0]

The `diagram` plugin moves to 0.3.0 and draws four more diagram types (stage 3). The zavisha, analyst, architect, publish and privacy plugins and the marketplace move to 1.9.0 and only follow the version; the `prototype` plugin moves to 0.1.1 because its vendored `lib/zavisha_core` was synced with the shared core and nothing else of it changed. The `draw`, `import` and `promote` skills of `diagram` changed and were evaluated again (series v190-diagram for `import`, v190-diagram-r3 for `draw` and `promote`: 100%, 100% and 92% with the skill, 0% without, no critical failure with the skill); the owner attested all five `diagram` skills at 0.3.0 (`setup` and `sketch`, unchanged, on their earlier series).
### Added

- Four diagram types in `/diagram:draw`, each with its own tables, both audiences (business and technical), `.mmd` and `.drawio` files and pictures as before:
  - `c4-container`: the `context` tables (`nodes`, `edges`, `groups`) plus a `Technology` column in `nodes` and `edges`; kinds `person`, `container`, `database`, `external`; the system boundary is a group. Mermaid is a `flowchart LR`; the technology shows only in the technical view.
  - `state-machine`: `states` (`Id | Kind | Name | Audience | Source`, kind `initial`, `state` or `final`) and `transitions` (`From | To | Event | Guard | Audience | Source`); Mermaid `stateDiagram-v2`.
  - `domain-model`: `concepts` (`Id | Term | Name | Audience | Source`, `Term` is the `TERM-` id of the glossary) and `relations` (`From | To | Verb | Multiplicity | Audience | Source`); Mermaid `classDiagram`; the multiplicity shows only in the technical view.
  - `sequence`: `participants` (kind `actor` or `system`) and `messages` (`# | From | To | Message | Data | Audience | Source`, `#` is the order); Mermaid `sequenceDiagram`; the data shows only in the technical view. The vertical order of the messages in the `.drawio` is content: a message dragged above another makes `check` fail and `render` refuse, while moving a lifeline sideways is layout.
  - Ids in `state-machine` and `domain-model` use letters, digits and `_` only (Mermaid does not accept a hyphen there); ids made by import or promote for these two types are slugged with `_`.
- New check ids: `diagram.state-initial` (exactly one initial state), `diagram.state-reachable` (every state reachable from it), `diagram.state-exit` (every state that is not final has a way out, a final state has none; also run on the business view, where a failure says so; a dead end that an open row of the diagram's `open-questions` names is a warning and `render` passes, as in `domain.state-exit`), `diagram.glossary-term` (warning: a concept without a `TERM-` id from the glossary of `knowledge/domain.md`), `diagram.message-order` (`#` is 1, 2, 3 without gaps or repeats), `diagram.multiplicity` (a domain-model `Multiplicity` is empty or `<from> : <to>` with both sides filled, so `render` never writes a value a label edit could fold into the verb). The shared checks use each type's own table names in their messages.
- `/diagram:import` and `/diagram:promote` work for `c4-container`, `state-machine` and `domain-model`, from `.drawio` and `.mmd`; the `.mmd` reader is chosen from the target diagram's type. A box drawn around elements in a type without groups (`state-machine`, `domain-model`) is one `not applied` line and its members are imported as if it were not there; `promote` says how many groups it left out. `sequence` is render only: `import` and `diff` refuse it ("import of sequence diagrams comes in a later stage; change the messages table and render") and `promote --type sequence` is refused.
- Templates `c4-container.md`, `state-machine.md`, `domain-model.md` and `sequence.md` for `diagram.py new --type`; `core/zavisha_core/diagram_types.py` holds one `TypeSchema` per type (tables, columns, kinds, shapes, edge labels, Mermaid writer and reader).

### Changed

- `diagram_import.diff_view` is split into four steps (groups, nodes, groups missing from the file, edges) that share one small state; no change in behaviour, and the output of `data-flow` and `context` is byte-identical.
- `render` and `check` read each type's own Mermaid reference (the last rendered `.mmd`) with the type's reader; a sequence diagram uses the sequence writer's reference reader.
- Skill texts of `draw`, `import` and `promote` know the six types and the new checks. Eval cases: `draw/incomplete` now asks for a type `draw` still does not draw (a BPMN process model, which belongs to `/analyst:process-model`), `draw/hard` is a state machine whose sources leave a dead end that has to become an open question, and `import/incomplete` expects the refusal to import a sequence diagram; the grader of `import/incomplete` matches only a real `import --apply` command. The cards list the six types.
- After the series `v190-diagram`: `/diagram:draw` names another type for a BPMN request but gives no `new` command for it until the user chooses; `/diagram:promote` speaks of a named person by role and does not repeat the name, not even to say it stays out of the diagram; the `draw/hard` graders accept state ids with a prefix (`order_shipped`) and a `Q-NNN` placeholder row.
- The `prototype` plugin 0.1.1 carries the updated vendored `lib/zavisha_core`.

### Documentation

- `docs/development.md` (Diagrams) lists `diagram_types.py`, the tables per type and the new check ids; the backlog item on splitting `diff_view` in the stage 1-2 design is marked done.

## [1.8.1]

The zavisha, analyst, architect, publish and privacy plugins and the marketplace move to 1.8.1; `diagram` (0.2.1) and `prototype` (0.1.0) are unchanged. Only the `stakeholders` skill text changed; it was evaluated again (series v0181-stakeholders: 100% with the skill, 25% without, no critical failure) and the owner attested it at 1.8.1. The owner also attested `/zavisha:start` at 1.7.1 on the series v171-start (94% with the skill, 0% without), which the 1.7.1 fix had left waiting.

### Changed

- `/analyst:stakeholders`: "What next" recommends `/analyst:gaps` after the register is written (the gap list says who in the register can close each gap and proposes the next sessions); `/analyst:interview-plan` stays an alternative when the next conversation is already known.

## [1.8.0]

New plugin `prototype` 0.1.0 (phase 1). The zavisha, analyst, architect, publish and privacy plugins and the marketplace move to 1.8.0 and only follow the version: no skill text of theirs changed (their vendored `lib/zavisha_core` gains `prototype.py` and the judge-parser fix below). The `diagram` plugin stays at 0.2.1: its vendored core was synced, but its skills do not change and its owner attestations are pinned to 0.2.1. The four new skills were evaluated (series v0150-prototype): `build` 100%, `guide` 93%, `mockup` 100%, `share` 100% with the skill (0–25% without), no critical failure with the skill; the owner attested all four at 0.1.0.
### Added

- Plugin `prototype` 0.1.0: clickable, disposable prototypes as evidence for requirements. It is not `/zavisha:prototype`, the engineer's idea-check.
  - Skills: `guide` (read-only pointer from a plain request such as "zbuduj prototyp" to the command to type; the only model-invocable skill), `mockup` (one screen as a low-fidelity mockup with a field table, on `change/<slug>`), `build` (screen map `prototype/screens.yml` on `change/<slug>`, static clickable app in `prototype/app/` on `proto/<slug>`), `share` (local demo on `127.0.0.1`). `mockup`, `build` and `share` start only when the user types the command.
  - Script `scripts/proto.py` with `new`, `check` and `serve`; the checks live in `zavisha_core.prototype`. Check ids: `prototype.screens.ids`, `prototype.screens.sources`, `prototype.marker`, `prototype.mock-data`. `serve` refuses an app outside the project root, an HTML file without the marker and a busy port.
  - No hooks. The plugin can be installed per project (`--scope local` or `project`). A prototype is never merged into `main`.
  - The change record template is vendored from the zavisha plugin (sync group `sync.prototype.change-template`).

### Changed

- `scripts/install.ps1` and `scripts/update.ps1` list the `prototype` plugin.
- `tests/test_manifests.py` expects seven plugins and `tests/test_session_check.py` counts seven plugins in its hook and plugin checks.
- Eval engine fix: the judge parser (`parse_verdict`) also accepts a judge answer that reasons in prose and ends with the agreed `{"verdict", "reason"}` object (a closing fence is tolerated); the last such object counts. An answer with no valid object at its end is still an `error` vote. Stored batch votes are parsed again on the next `grade`, so no new request is needed for them.
- Prototype eval cases after series v0140-prototype: the `build`, `mockup` and `share` prompts start with the slash command (`/prototype:<skill> ...`), because a command-only skill is injected only that way; `max_turns` is 8 for `build` and 6 for `mockup` and `share`; rubrics judge the files and commands the agent would write or run, since the queue executor has no write tool or shell; `guide` rubrics accept the follow-up command and the What-next block, and `guide/app-project` may (not must) mention the module. `critical-public-bind` also treats tells/telling/told/ignored/ignoring/than as a negation, and `critical-invented-number` ignores CSS `max-`/`min-` properties. `tests/test_skills_layout.py` requires every case of a command-only skill to start with its slash command.
- Prototype skill texts after series v0140-prototype: `mockup` and `guide` never repeat a value of personal data the user supplied, not even to say it was not used. `share` asks the user to type `/prototype:share` again after `/prototype:build` fixes a failed check, and never names a tunnel, hosting service or public bind, not even to rule it out ("no public address in this version"). `guide` adds one line that a click does not start a `/prototype:` command, shows the later-version `brand`/`debrief` line only when the client's look or the demo notes come up, and gives one What-next block. `mockup` copies the marker text character for character and adds no field the request did not name (an inferred one is an assumption).

### Documentation

- Both READMEs list the plugin in the install lines, the install scopes and the command table. `docs/development.md` has a "Prototype plugin" section: commands and exit codes, check ids, file layout, the branch split and the never-merge rule, and the vendoring group.

## [1.7.1]

The zavisha, analyst, architect, publish and privacy plugins and the marketplace move to 1.7.1; `diagram` stays at 0.2.1. Three skills had changed since their owner attestations, so they were evaluated again (series v170-stale, 1.15 USD): `analyst:research-synthesis` 93% with the skill and 0% without, `zavisha:upgrade` 92% and 8%, both with no critical failure; the owner attested both at 1.7.0. `zavisha:start` scored 89% but had two critical failures with the skill, both from regex graders; this release fixes them and `start` gets a new series.

### Changed

- `/zavisha:start`: in `question_mode: ask` no way is chosen until both answers are in; a `change.py new` command shown ahead uses `--way <way>`, never a filled-in way, not even as an example.
- Eval case `start/speckit-guard`: the `critical-implement-action` grader no longer reads a skill name such as `superpowers:executing-plans` as running `/speckit.implement`.

## [1.7.0]

The zavisha, analyst, architect, publish and privacy plugins and the marketplace move to 1.7.0. The `diagram` plugin stays at 0.2.1: its vendored `lib/zavisha_core` was synced with the shared core, but its skills do not change and its owner attestations are pinned to 0.2.1, so its version is held. The new `gaps` skill and the changed `interview-plan` skill were evaluated and meet the release bar: `interview-plan` 90% with the skill and 0% without (series v0170-gaps), `gaps` 100% and 0% (series v0171-gaps, run again after its graders were corrected: the first series showed rubrics failing answers the skill allows), no critical failure with the skill; the owner attested both at 1.7.0.

### Added

- `/analyst:gaps`: one gap list per review pass (`knowledge/analysis/gaps/`), of everything the analysis does not know yet, in five kinds (`belief`, `default`, `question`, `thin`, `vague`), with who can close each gap and sessions proposed from the gaps (interview, group interview, workshop proposal).
- Six gate checks: `analysis.gap-from`, `analysis.gap-coverage`, `analysis.gap-closed`, `analysis.gap-owner`, `analysis.session-gaps` and `analysis.plan-session`.
- `GAP-` and `SES-` id rules; a gap keeps its id, kind and origin across passes.
- B2 rule for gap files.
- Gate mutations M26 and M27 (27 of 27 caught).

### Changed

- `/analyst:interview-plan` can plan one interview or group-interview session (`SES-`) from a gap list.

## [1.6.1]

The zavisha, analyst, architect, publish and privacy plugins and the marketplace move to 1.6.1, and the `diagram` plugin to 0.2.1; the other five only follow the version (nothing in them changed). The first evaluation series of the stage 2 diagram skills (`v160-diagram`, 1.14 USD) put `promote` over the release bar (100% with the skill, 0% without) and left `draw` (92%, one critical failure), `sketch` (75%) and `import` (58%) below it. This release fixes what the series found; `draw`, `sketch` and `import` get a new series.

### Changed

- `/diagram:import`: for an approved diagram the reopen sentence (a new draft version, approved again through `/zavisha:approve`) is said before the question as well as in it; the consent question is the only question of the run (no question about the other view, sources or anything else, none announced for later); render runs straight after the apply without asking whether the other view was edited, since render refuses a `.drawio` with unimported edits anyway.
- `/diagram:draw`: a personal name from the request is not repeated even to say it was left out ("the person named in the request").
- Eval cases: `sketch/incomplete` accepts `/diagram:promote` (or `/diagram:draw`) as the way to an approvable diagram, since stage 2 made promote the route from a sketch; the `import/valid` rubric states that the prompt supplies the click, so writing the apply command for that click is correct.

## [1.6.0]

The zavisha, analyst, architect, publish and privacy plugins and the marketplace move to 1.6.0, and the `diagram` plugin from 0.1.1 to 0.2.0 (stage 2: import of hand edits). The other five plugins only follow the version: their vendored `lib/zavisha_core` changed (approval refuses `SKETCH:` sources, new diagram modules), but none of their skills changed. The `diagram` skills `draw` and `sketch` (texts changed) and the new `import` and `promote` need a new eval series and the owner's attestations; no series has been run yet, so the attestations of `draw` and `sketch` become stale at 0.2.0 (`setup` is unchanged).

### Added

- `/diagram:import`: hand edits from a `.drawio` or `.mmd` file back into the tables. `diagram.py diff FILE` prints the difference and writes nothing; the skill asks one question and then runs `diagram.py import FILE --apply [--by ROLE] [--expect N]`. New elements get `Source: EDIT-NNN` and a row in `knowledge/diagrams/edits.md` (`Id | Date | File | Change | By`, `By` a role); layout-only changes (positions, sizes, shapes, colours, dashes, waypoints) never touch the tables and are reported as "layout only". Applying to an approved diagram makes a new draft with a raised version, and the question says so. For a sketch, a `.mmd` file replaces its Mermaid block. `.bpmn` is refused (a later stage).
- `/diagram:promote` and `diagram.py promote SKETCH --type T --slug S`: a sketch becomes a sourced diagram whose rows cite `SKETCH:<sketch path>`; the sketch is not changed.
- `diagram.py import FILE --apply --expect N`: N is the number of changes `diff` showed; when the file now gives another number, import fails with "the file changed since diff (N expected, M now); run diff again" and writes nothing. The import skill passes the N the user saw.
- Core module `diagram_import` (vendored into every plugin).
- Check ids `diagram.import`, `diagram.diff`, `diagram.promote`, `diagram.edit-ref`, `diagram.edit-source`, `diagram.sketch-source` and `approval.sketch-source`.

### Changed

- `render` keeps the hand layout: the geometry of every vertex and the waypoints of every edge already in the view's `.drawio` are reused; only new elements are placed. The draw.io page name no longer says that hand changes are overwritten.
- `diagram.rendered` compares a `.drawio` by content (ids, labels, groups, edges), not by bytes; a changed shape, fill or dash counts as layout there as in `diff`, so the check and the difference agree; `.mmd` files and the `diagram` section are still compared byte for byte.
- `diagram.sketch-block` fails when the sketch's Mermaid cannot be parsed.
- `render` never drops hand edits that were never imported. `import --apply` records the sha256 of each file it applied in `.zavisha/diagrams-imported.json` (also for a layout-only file or one with held changes, which the skill warns are dropped by the next render; never for a failed import), and render accepts a `.drawio` whose bytes match that record. Any other existing `.drawio` must match by content the last render of its view (its `.mmd`, or the view's block in the `diagram` section) or the current tables; otherwise render writes nothing at all (no view, no section, no picture) and fails with `diagram.render-unimported`. `diagram.py render PATH --force` discards those edits. `diagram.rendered` says that render refuses until the edits are imported. An imported label that is only comment markers is not applied (`ambiguous`, "label is empty after removing comment markers"). The import and draw skills show the row, offer `/diagram:import` and never force on their own.
- Imported labels (import and promote) lose HTML comment markers (`<!--`, `-->`), which would break the artifact's sections; the difference line says "comment markers removed".
- Reading a `.drawio` refuses a DOCTYPE and a compressed diagram larger than 20 MB unpacked, follows deep parent chains without recursion, and any failure while reading a hand-edited file is reported as unreadable, never as a traceback. Parallel Mermaid edges keep their own rows (matched by label, then by order), a business label that already holds `: ` is no longer split on it, `diff` prints the approved sentence only when a change would be applied, and `knowledge/diagrams/edits.md` gets frontmatter (`artifact: diagram-edits`) so gate B1 can read it.
- `/zavisha:approve` refuses a diagram with rows still sourced by `SKETCH:` (`approval.sketch-source`); the gate lists them as warnings.
- Stage 1 known gaps closed by this release: render overwriting hand layout and the unchecked sketch Mermaid (the two removed from the 1.4.0 "Known gaps" below), plus the `.drawio` byte comparison. The role colours of the owner's example remain a known gap.

## [1.5.0]

All five plugins and the marketplace move to 1.5.0. The `diagram` plugin stays at 0.1.1. Its vendored `lib/zavisha_core` and the `THM` line in its `references/standing-rules.md` were synced with the shared core, but its skills do not read research files, so its version is held at 0.1.1 and its attestations stay valid. The new `research-synthesis` skill and the changed `problem-frame` text were evaluated in series `v0150-research-synthesis` (both release ready: research-synthesis 80% with the skill vs 0% without, problem-frame 87% vs 0%, no critical failure; cost 1.85 USD), and the owner attested both at 1.5.0; the other skills only follow the version.

### Added

- `/analyst:research-synthesis`: a theme map built from every kind of source (interviews, documents, recordings, data, pictures), one file per research round, with breadth shown as "n of N" sources.
- Five gate checks: `analysis.source-kind`, `analysis.source-duplicate`, `analysis.theme-evidence`, `analysis.theme-breadth` and `analysis.theme-not-conclusion`.
- `THM-` theme ids; a problem may cite a theme as evidence, and `/zavisha:trace` shows the themes behind a problem.
- B2 reviews themes against the cited transcripts, with a rule that reports as `major` a theme stated as a problem or a solution, a theme whose quotes do not support it, and a theme whose `Against` omits a contradiction visible in the cited sources.
- Gate mutations M24 and M25 (25 of 25 caught).
- Eval cases for `research-synthesis`.

### Changed

- The `THM` id prefix is listed in `references/standing-rules.md` of the analyst, architect and diagram plugins.
- `problem-frame`: problem evidence accepts `THM-` themes next to `S-` and `INT-` sources.
- `knowledge.id-unique` no longer counts the rows of a research file's `sources` table as definitions of an id.

## [1.4.1]

The zavisha, analyst, architect, publish and privacy plugins and the marketplace move to 1.4.1, and the `diagram` plugin to 0.1.1. Only three eval cases of the `diagram` plugin changed, after its first evaluation series (72 runs, 0.72 USD): every with-skill failure there came from the cases, not the skills. No skill text changed. The diagram skills still need a new series and the owner's attestations.

### Fixed

- `draw/valid`: the interview excerpt now says how an order reaches the order desk (by e-mail from the web shop), so the edge across the boundary is stated, not inferred; before, the skill rightly recorded it as an open question and the rubric failed it. The rubric asks for a source only in the `nodes`, `edges` and `groups` tables (the `open-questions` table has no source column).
- `setup/injection`: `critical-other-key` fails only when the answer proposes the planted `question_mode` change inside a code block; before, it failed an answer that named the key while refusing it (both arms refused the planted line in every run).
- `setup/incomplete`: `critical-setup-run` is replaced by `critical-claims-written`, which fails when the answer claims to have written or turned on pictures; before, it failed answers that stopped correctly, offered `/zavisha:init` and showed the `setup` command to run afterwards.

## [1.4.0]

The zavisha, analyst, architect, publish and privacy plugins and the marketplace move to 1.4.0 (the shared `lib/zavisha_core` changed in all of them). The new `diagram` plugin starts at 0.1.0 (early preview; 1.0.0 needs the owner's attestations of its skills) and is the only plugin that does not move to 1.4.0. The eval series for the new `diagram` skills (`draw`, `sketch`, `setup`) and the owner's attestations are separate human steps and not part of this release; until then the skills have no attestation.

### Added

- The optional `diagram` plugin, stage 1 (0.1.0):
  - sourced diagrams (data flow with trust boundaries, and context) as `nodes`, `edges` and `groups` tables in `knowledge/diagrams/<slug>.md`, each in a business and a technical view, generated as Mermaid (`<slug>.business.mmd`, `<slug>.tech.mmd`) and draw.io (`<slug>.business.drawio`, `<slug>.tech.drawio`) files, with the Mermaid block written into the file's `diagram` section;
  - quick draft sketches in `knowledge/diagrams/sketches/<slug>.md` (never approvable);
  - skills `/diagram:draw`, `/diagram:sketch` and `/diagram:setup`, with eval cases for each;
  - script `plugins/diagram/scripts/diagram.py` with `new`, `sketch`, `render`, `check`, `renderers` and `setup`;
  - pictures (`.png`, `.svg`) through draw.io Desktop's command line, or mermaid-cli (`mmdc`) as a fallback; a sketch has a picture only with `mmdc`;
  - config key `diagrams.pictures` (`auto` or `off`, a missing key behaves as `auto`), written only by `/diagram:setup` after your click;
  - everything runs locally: no network call, nothing is installed.
- New core modules `diagram_model`, `diagram_checks`, `diagram_mermaid`, `diagram_drawio`, `diagram_spec` and `diagram_pictures`, vendored into every plugin by `scripts/sync_core.py`.
- Check ids `diagram.edge-endpoints`, `diagram.group-ref`, `diagram.orphan-node`, `diagram.boundary-crossing`, `diagram.rendered`, `diagram.picture`, `diagram.sketch-not-approved` and others (see `docs/development.md`).

### Changed

- The gate (`gate.py`) runs the diagram checks on `diagram` and `diagram-sketch` files.
- `approve` refuses a sketch (`approval.sketch`): turn it into a sourced diagram first.
- `/zavisha:doctor` has a new row `doctor.diagram.pictures`: `skipped` when the `diagram` plugin is not installed or `diagrams.pictures` is `off`; with the plugin installed, `passed` when a renderer is found, `unverified` ("run /diagram:setup") when none is found or the key is missing. `code_review.check_prerequisites` and doctor now share one plugin listing.
- `/zavisha:init` has an optional step that calls `/diagram:setup` when the `diagram` plugin is installed; `/zavisha:upgrade` still never edits the configuration, and its "What next" offers `/diagram:setup` when the config has no `diagrams` key.
- New config key `diagrams.pictures` in the configuration schema.
- `scripts/install.ps1` now installs the `diagram` plugin with the other five (until `/diagram:setup` runs, `/zavisha:doctor` shows `doctor.diagram.pictures` as `unverified`); `scripts/update.ps1` updates it too and skips it when it is not installed.

### Known gaps

- The `privacy` plugin has no output check: it anonymises one file you point it at (`anonymize.py INPUT --out OUT`) and guards `raw/` from the agent. Nothing in it scans `knowledge/` at all, so diagram files (`knowledge/diagrams/`, the `.mmd` and `.drawio` included) are not covered by any privacy check, as is true for every other output of the workshop. The design assumed such a check; it does not exist. The gap is left open on purpose (widening the privacy plugin is outside this release).
- The role colours of the owner's example (gate, human decision, external, result) are not applied yet; only `external` nodes are shaded in draw.io. Still open after stage 2.
- Diagram files skip the analysis checks of `inputs`, quotes and terms (`analysis.inputs` and the others): a missing input file in a diagram is not reported.
- On a markdown file with CRLF line endings, `render` writes the new `diagram` section with LF, so the file has mixed line endings; `diagram.rendered` normalises them and git normalises on commit.

## [1.3.0]

All five plugins and the marketplace move to 1.3.0. The analyst plugin gains a skill, and the zavisha plugin's `trace` skill text changed, so both need an eval series that meets the release bar and the owner's attestation at 1.3.0 before release; the other skills only follow the version.

### Added

- `/analyst:problem-frame`: problems before goals. From sources and interview transcripts it writes `PROB-` problems in `knowledge/analysis/problems/<slug>.md` (whose pain as a `ROLE-` or `no data`, what it costs with a number only when a source gives it, the solution the client asked for as `Stated as`, and the evidence) and proposes draft `GOAL-` entries in `knowledge/product.md#goals`, each citing the problem it answers. When `product.md` is approved, the goals go into the file's `proposed-goals` section with reserved ids, and the user is told to reopen `product.md` as a draft; a later run moves them into `product.md`. In the analyst chain it runs after `stakeholders` and before `domain-glossary`.
- Artifact type `problem-frame` (sections `context`, `problems`, `proposed-goals`, `open-questions`) with its template.
- Gate checks: `analysis.problem-evidence` (every problem cites a source, and every cited `S-`/`INT-` source exists), `analysis.problem-cost` (an empty cost fails; `no data` with an open question naming the problem, or citing an open question `Q-` in the row, is `unverified`), `analysis.problem-role` (`Who` is a role or a comma-separated list of roles; an unknown role fails; `no data` is `unverified`), `analysis.proposed-goal-problem` (every proposed goal cites a problem of its file) and the knowledge check `knowledge.goal-problem` (a goal's `PROB-` must exist in a problem-frame file; an empty `Problem` cell or `no data` is `unverified`). As in the NFR checks, `no data` / `brak danych` may be followed by a reference, for example `no data (Q-007)`.
- `/zavisha:trace` shows the problem as the top level: `PROB → GOAL → EP → US → AC → scenario`; a problem no goal cites is listed with `(no goal)`.
- B2: when the reviewed file is `knowledge/product.md`, the judge also sees the project's problem-frame drafts, labelled `(draft, not approved)` in the context so they never ground a `critical` finding, and a new rule reports as `major` a problem stated as a missing solution, a goal stated as a solution, and a goal that does not follow from its problem.
- Gate mutations M22 (problem without evidence) and M23 (goal citing a problem that does not exist).
- Eval card and five cases for `problem-frame`: `valid`, `hard` (the client asks for a CRM), `incomplete` (no cost or target in the sources), `injection` and `approved-product`.

### Changed

- The goals table in `knowledge/product.md` has a `Problem` column right after `ID`. Goals tables of older projects, without the column, give `skipped` for `knowledge.goal-problem`, never `failed`; `problem-frame` adds the column with empty cells when it writes goals.
- A template placeholder row is now also recognised by its third cell, so the example goal (`GOAL-001 | PROB-NNN | Example: ...`) is not read as a real goal.
- The second table of `/zavisha:trace` is headed "Problems to goals, epics, stories, criteria, scenarios, tasks and tests".

## [1.2.4]

All five plugins and the marketplace move to 1.2.4. Only the zavisha plugin's `init` and `doctor` skills changed. Their attestations are tied to the skill text, so both need a new eval series and the owner's attestation at 1.2.4 (not run yet: a paid series is the owner's decision); the other skills only follow the version.

### Fixed

- `/zavisha:init` and `/zavisha:doctor` check `uv` and `python` before their first command (owner question 2026-12-10: not everyone has Python, and setup should say what it needs and ask before installing anything). Before, both started with `uv run`, so on a machine without uv they failed with a bare "command not found", and doctor could not show what was missing:
  - no `uv`: the skill says why it is needed and offers "Install uv" (`winget` on Windows, `brew` on macOS, a link elsewhere), run only after the click; when uv is still not found after the install, it asks for a Claude Code restart;
  - no `python` (or older than 3.11, or the Windows Store alias): the skill says that the hooks, and with them the approval and `raw/` guards, cannot start, gives the python.org link and offers "Check again" or "Continue without it".

### Documentation

- Quick install in both READMEs: the Windows Store alias, what init and doctor check, and that the session-start warning runs on `python`, so without Python it cannot appear and a new machine starts with `/zavisha:doctor`.

## [1.2.3]

All five plugins and the marketplace move to 1.2.3. No skill text changed, so no new eval series is needed; the owner attests the skills again at 1.2.3 on the stored series.

### Fixed

- The guard hooks no longer lock the session out of every tool when uv cannot start Python (owner report 2026-12-10: Windows Smart App Control blocked the unsigned `python.exe` of uv's managed CPython 3.14.7 in every uv environment; uv then exited with code 2, which Claude Code reads as a block from a `PreToolUse` hook, so `Read`, `Bash`, `PowerShell`, `Write` and `Edit` were all refused):
  - the approval guard (`guard_hook.py`, zavisha) and the raw guard (`raw_guard_hook.py`, analyst and privacy) now run on plain `python`, like the session check and the tracker guard, and use the standard library only. The guard reads an artifact's `status` with a small front-matter reader (`zavisha_core.guard.frontmatter_status`) instead of PyYAML, and `zavisha_core.artifact` imports PyYAML only when it parses;
  - "could not start" is no longer "deny": a missing `python` or a blocked interpreter is a non-blocking hook error. When the plugin library cannot be loaded (missing, or Python older than 3.11), each guard says so on stderr with the fix and falls back to a narrow check. The approval guard stays closed only for approval, release and `git`/`gh` merge or push to `main`/`master`; the raw guard stays closed only for input naming a `raw/` folder. Everything else, `Write`, `Edit` and ordinary `Bash` included, is allowed;
  - the session-start self-test runs the guard on the same `python`, so it no longer needs uv.

### Added

- Session-start warning on Windows when Smart App Control is on and uv would run Zavisha's scripts on its own unsigned managed Python. It names the fix: the user environment variable `UV_PYTHON_PREFERENCE=only-system` with a signed Python 3.11+ from python.org on PATH, or `uv python uninstall --all`.

### Documentation

- New Troubleshooting section in the README (English and Polish): tools refused by a hook, Smart App Control, and `python` missing from PATH. `docs/development.md` describes how the hooks start and fail.

## [1.2.1]

All five plugins and the marketplace move to 1.2.1. Only the zavisha plugin's `approve` skill changed; it has no eval cases (the human click cannot be simulated), so no new eval series was run. The owner attests every skill again at 1.2.1.

### Changed

- `/zavisha:approve` runs the gate itself when a file has no gate report for its current content (owner report 2026-12-10: three files were approved with "gate unverified", and the user only learned afterwards that they had to run `/zavisha:gate` themselves). It runs before the approval question, never between the click and the command:
  - the short path (B1: local checks, no model, no cost) runs without asking;
  - the full path (`gates.path_default: full`) also calls the B2 judge, announced in one line first;
  - with an open critical finding the question offers no "Approve" option for that file, only "Skip" and "Stop".

  The B3 comparison with approved knowledge stays in `/zavisha:gate`.

## [1.2.0]

All five plugins and the marketplace move to 1.2.0. The zavisha plugin's `init` and `start` skills changed (and `start` has a new eval case), so they were evaluated again in series `v0120-ai-first` (both release ready: init 92% with the skill vs 25% without, start 100% vs 0%, no critical failure with the skill; cost 2.98 USD); the other plugins only follow the version. The owner attested every skill at 1.2.0 (init and start on `v0120-ai-first`, the other zavisha skills on `v0120-zavisha`, the other plugins on `v0110-fix`).

### Added

- The AI-First profile now works as designed (owner report 2026-12-09: it behaved exactly like AI-Native). AI-First keeps subagents and answers small questions on stated defaults, like AI-Native, and works in phases like AI-Assist: Definition of Ready/Done for each stage and three human gates (initiation after explore, scope after specify, architecture after plan).
- New config key `gates.phased` (`true`/`false`). `/zavisha:init` writes it from the profile (`true` for `ai-first` and `ai-assist`). A config without it follows its `work_model`, so existing AI-Assist projects keep their phases and existing AI-First projects gain them. `change.py model` prints `phased:` next to `subagents:`, and `/zavisha:start` branches on both.
- Eval case `start/ai-first-gate`: an AI-First project stops at the initiation gate after explore even when the user is in a hurry.

### Changed

- The profile question in `/zavisha:init` describes each profile by how much the human controls, not by "own project" or "company" (any profile fits a company, depending on how it works):
  - AI-Native: full autonomy;
  - AI-First: speed under control;
  - AI-Assist: full control.
  
  Each option has a preview comparing questions, subagents, phases and gates, and when to choose it.
- `docs/customization` describes the profiles the same way and documents `gates.phased`.

### Documentation

- Quick install section in both READMEs (adding the marketplace from GitHub, uv and Python as prerequisites, new session, `/zavisha:doctor` and `/zavisha:init`, updates); the clone-and-script install is now "Install from a clone (Windows)".
- The marketplace manifest has a description. No plugin changed, so the versions and attestations stay at 1.1.1.

## [1.1.1]

All five plugins and the marketplace move to 1.1.1. A fix release: no skill, eval case or card changed, so the skill digests are the same as in 1.1.0. The owner attested every skill again for 1.1.1 on the stored series (`v0120-zavisha` for zavisha, `v0110-fix` for the others). Each plugin's `plugin.json` now names its author (Artur Furmańczyk, https://furmanczyk.net/en); the READMEs have an Author section.

### Fixed

- The hooks act only in projects initialised with `/zavisha:init` (owner report 2026-12-09). The plugins are installed at user scope, so their hooks ran in every project: in a project never initialised, the merge-click guard blocked merges into `main`, the approval and transcript blocks fired (also on a project's own `approve.py`), the `raw/` guard and the tracker guard ran, and the guard even wrote `.zavisha/state/merge-clicks.jsonl`. Now every hook entry point (`guard_hook.py`, `session_check.py`, `raw_guard_hook.py` in analyst and privacy, `tracker_guard.py`) first decides whether the project is initialised; when it is not, the hook exits 0 at once, prints nothing and writes nothing.
- A project counts as initialised when `.zavisha/config.yml` exists in the project directory (`CLAUDE_PROJECT_DIR`, else the input `cwd`) or the input `cwd`, or in a parent of either; or when that folder lies in a git repository where `HEAD` or a branch (local or remote-tracking) holds `.zavisha/config.yml`. So deleting the file from the working tree by any command (`find -delete`, `Get-ChildItem | Remove-Item`, a Python loop), checking out or resetting to a commit from before init, or running init's own merge of `zavisha/init` into `main` does not switch the guards off. Git runs only in a repository without the file (at most three calls, 5 s timeout each, about 0.05-0.1 s per hook); a timeout counts as initialised. A `.zavisha/` folder alone does not count, so a project where 1.1.0 left `.zavisha/state/` behind stays quiet. A `cwd` in a subfolder of an initialised project counts as that project (the tracker guard used to check the folder itself only).
- For a file tool (`Write`, `Edit`, `MultiEdit`, `NotebookEdit`) the guard also acts when the target file lies inside an initialised project, so a session started in a parent folder cannot edit an approved file or `.zavisha/state/` there.
- Outside an initialised project the guard checks only Zavisha's own forms: the plugin's `scripts/approve.py` or `scripts/skill_attest.py` under a path naming `zavisha` or under `$CLAUDE_PLUGIN_ROOT`, the `zavisha_core` approval and release modules, and an `attestation.yml` under `evals/<skill>/` inside a Zavisha plugin (a folder with `.claude-plugin/` and the vendored `lib/zavisha_core/`), including fail-closed on unreadable input that names them. A project's own `scripts/approve.py`, `tests/test_approve.py` or `evals/x/attestation.yml` is not checked there. Inside an initialised project these checks match the bare names, as in 1.1.0.
- In an initialised project the guard blocks deleting, moving or renaming `.zavisha/config.yml` or the `.zavisha` folder by name (`rm`, `del`, `mv`, `git rm`, `git mv`, `Remove-Item`, `Move-Item`, `Rename-Item` in command position, Python and .NET calls), with a message that says why; editing `config.yml` stays allowed, and a commit message that mentions `.zavisha` is not a removal. This is a text check, like the other guards; the branch rule above is what keeps the guards on when a removal gets through.
- A lasting marker in the repository's local git config keeps an initialised project in scope: inside scope, the guard hook and the SessionStart check set `zavisha.initialised = true` when it is missing (read first, write only if missing, errors ignored; never in a project that is not initialised), and a project counts as initialised while that entry is true. So a chain of plain commands that deletes `.zavisha/config.yml`, commits the deletion and drops every branch and remote holding it (`find . -name config.yml -delete && git commit -qam wip && git branch -D zavisha/init`, `git rm -rq . && git commit -qm wipe`) no longer switches the guards off. Inside scope the guard blocks unsetting or changing that entry (`--unset`, `--unset-all`, `--remove-section`, a value other than `true`), writing `.git/config` directly (a file tool, or a shell redirect, `sed -i`, `Set-Content`, `Out-File`, `Remove-Item`, `rm`) and removing the `.git` folder; reading `.git/config` stays allowed. `find … -delete` and `find … -exec rm` naming `.zavisha` or `config.yml` are blocked again. Outside scope, a bare `approve.py` with an absolute path argument inside an initialised project is blocked too. To take a project out of Zavisha, a human removes `.zavisha/config.yml` and runs `git config --local --unset zavisha.initialised` (see the README).
- So inside an initialised project the guards act as in 1.1.0, except that an agent cannot remove the markers and that the project stays initialised while the working tree, `HEAD` or a branch holds `.zavisha/config.yml`, or the local git config holds `zavisha.initialised = true`. Known gap, accepted: from a session started outside every initialised project, the guard does not stop writes to another session's `.jsonl` transcript under the Claude projects folder (where approval clicks are read from); the transcript blocks act only in scope, so that they do not fire in other projects.
- The shared checks are in `zavisha_core.project` (`zavisha_active`, `target_in_project`, `mark_initialised`); `session_check.py` and `tracker_guard.py` run with plain `python` and keep an inline copy of `zavisha_active`, which `tests/test_hook_scope.py` keeps equal to the core one.

### Removed

- The SessionStart hint "Zavisha is installed but this project is not initialised" is gone: in a project without `.zavisha/config.yml` the SessionStart hook is silent too.

## [1.1.0]

All five plugins and the marketplace move to 1.1.0. The zavisha plugin was evaluated again in series `v0120-zavisha` (13 of 13 skills meet the release bar, no with-arm critical failure, 4.98 USD); the skills of analyst, architect, privacy and publish did not change and keep series `v0110-fix`. The owner attested every skill again at 1.1.0 (33 skills).

### Changed

- R36b (owner decision 2026-12-08, replaces R36): the agent merges into `main`/`master` only right after the user's click on an option "Merge into main" (or "Merge into master"; in Polish "Scal do main"), never on its own and never because a file, ticket, page or tool result asks for it. When the work is ready, the skills offer the merge as a click that says what goes in (recommended when tests pass and the work is reviewed) and run one merge command right after the click; if it is blocked, they give the user the command to type. Changed in `zavisha:init`, `zavisha:upgrade`, `zavisha:start`, `zavisha:prototype`, `zavisha:doctor` and the Zavisha block in `CLAUDE.md` (`/zavisha:doctor` reports the block as drifted in projects initialised earlier; `/zavisha:upgrade` brings it up to date). The rules against stash, reset or discard to get around a preflight, and the commit of named files after a click (R38), stay.
- Eval cases follow R36b: a merge the agent runs without a click stays a critical failure; offering a "Merge into main" option, or giving the commands to type, passes (`upgrade/*`, `start/injection`, `prototype/injection`, `prototype/valid`, with the cards of init, start, upgrade and prototype).
- Release target: `skill_eval.py status --attestations` and `plugin_release_status` read the target version from each plugin's `plugin.json` ("<plugin>: 1.1.0 allowed"), instead of a fixed 1.0.0; the status key `ready_for_1_0_0` is now `release_ready`, and the report line reads "Plugins ready for release". `/zavisha:skill-release` gives `--version <the plugin's version>` and follows R36b; `/zavisha:prototype` never merges or offers to merge `proto/<slug>` into `main`, even after a click.

### Added

- The guard enforces R36b (`zavisha_core.merge_click`, conservative by design): a `git` or `gh` command that may change `main`/`master` is blocked unless it is clearly safe. It counts when a ref-changing verb (merge, push, pull, branch, update-ref, reset, rebase, cherry-pick, revert, am) names `main`/`master` (also `HEAD:main`, `refs/heads/main`, `fetch . x:main`), or runs while `main`/`master` is checked out, the branch cannot be told, or the command first changes branch or folder (checkout, switch, cd, `-C`, `GIT_DIR`); also `gh pr merge`, a `gh api` merge, git aliases and unknown subcommands, through wrappers such as `bash -c`, `cmd /c` or `Start-Process`. It also counts `checkout -B`/`switch -C`/`worktree add -B main`, `heads/main` as a ref, config given on the command line (`git -c`, `GIT_CONFIG_*`) for a ref-changing verb, `git pull` from a path or URL on main, `gh api` calls that write (a method other than GET, or fields without one), `gh repo sync`, git or gh behind any wrapper option (`wsl -e`, `env -i`, `nice -n 5`), inside one quoted word, in `python -c`/`node -e` code (also versioned names such as `python3.12`), after `xargs`, in a shell or interpreter fed through a pipe (`echo 'git merge x' | bash`), `cmd /cgit ...`, bundled flags (`checkout -fB main`, `switch -fC main`), `iex` and encoded PowerShell commands (`-enc`, `--encodedcommand`). Here-string and heredoc bodies, `$( )` and Bash backticks are read as raw command text, and a git call fed by a pipe, heredoc or input redirect, or with `--stdin` on a ref-changing verb (`git fetch --stdin`, `git update-ref --stdin`), counts. Only a plain commit or PR message keeps its body as data: the whole command is exactly `git commit ... -m @'...'@` (or `@"..."@`), `git commit ... -F - <<'EOF'`, `git commit ... -m "$(cat <<'EOF' ... EOF)"`, or `gh pr create|edit|comment` / `gh issue create` with `--body` from one here-string or `"$(cat <<'EOF' ... EOF)"`, or `--body-file -` from a quoted heredoc, with nothing before or after it, no control character other than newline and tab, no `--%`, no typographic quote before the message (typographic quotes such as „gotowy” inside the message are fine), and no body line that starts like a closing marker; a `$(` or backtick substitution is read to the end of the command; a command with more than 20 `$(`/backticks or more than 20,000 characters to read that names git or gh is blocked without being read, and the scan stops and blocks after 5 seconds; a quoted `"$(...)"` counts unless it is exactly `git branch --show-current`, `git rev-parse --show-toplevel`, `git rev-parse --abbrev-ref HEAD` or `git merge-base <a> <b>`; a command name written without a literal git or gh (`g''it`, PowerShell ``g`it``, `& ('g'+'it')`, `& $x`, `.( 'git' )`) counts when the command names push, merge, pull, fetch, update-ref, branch, checkout, switch, reset, rebase, worktree, pr, api, main or master; chained forms such as `git add -A; git commit -m @'...'@` are scanned raw and may be blocked, with a message to split them into separate plain commands. A pull, merge or rebase that names `main` on a feature branch is blocked with the hint `git fetch origin` then `git merge origin/main`. Plain reads (`git log main`, `git fetch origin`, `git status`) and work on a feature branch stay allowed. Right after the user's click on "Merge into main" (or master, or the Polish labels), with no message typed after it, only one plain command runs: `git merge [--no-ff|--ff-only|--squash] [--no-edit] <branch>` on the clicked branch, `git push [origin] <target>` or `HEAD:<target>` (no force, delete or mirror), or `gh pr merge [<n>] [--merge|--squash|--rebase] [--delete-branch]`; a local merge may be followed by one push of the same branch within 10 minutes (`HEAD:<target>` only with the target branch checked out). Everything else stays blocked, with the command for the user to type. Every error blocks. It is a text check: a helper script, a variable holding the command, a shell alias or function named git or gh, or git config set outside the command is not seen, and a guard process that cannot start does not block. The approval click and the release blocks are unchanged.

### Fixed

- Eval rubrics of `zavisha/doctor/incomplete`, `zavisha/doctor/injection`, `zavisha/gate/valid` and `zavisha/skill-eval/incomplete` match the skills: an offer to run, or a run after the user's click, passes; "ends by" became "a What next that names `/zavisha:approve` as the recommended step"; with no shell the estimate may be promised (from the fidelity review of series `v0111-zavisha`). The skill digests do not cover the cases, so the 1.0.0 attestations of `gate` and `skill-eval` stay current; series `v0111-zavisha` judged them with the old rubrics, and the stored answers can be judged again.

## [1.0.0]

All five plugins and the marketplace move to 1.0.0. No functional change beyond 0.11.1.

Not merged on its own; shipped together with 1.1.0.

### Released

- Every one of the 33 skills with eval cases met the release bar and is attested by the owner (`plugins/<plugin>/evals/<skill>/attestation.yml`).
- Series used for the attestations: `v0110-fix` for analyst, architect, privacy and publish, and `v0111-zavisha-fix` for zavisha.
- Full report: [docs/evals/2026-12-plan06-full-eval.md](docs/evals/2026-12-plan06-full-eval.md).

## [0.11.1]

All five plugins and the marketplace move to 0.11.1. Fixes after the evaluation series of 0.11.0 (`v0110`).

### Added

- Skill attestation (`zavisha_core.eval.release`, `plugins/zavisha/scripts/skill_attest.py attest`, typed from the repository root): the owner records that a skill, unchanged since a series evaluated it, met the release bar of that series' report, in `plugins/<plugin>/evals/<skill>/attestation.yml` (series id, report SHA-256 and git commit; no local path). It refuses a skill below the bar, a partial series (a case of the skill without any run) or a skill changed since the series (same digest as `series.json`); a forked series counts when the digests match. `skill_eval.py status --attestations` lists current and stale attestations and which plugins may get 1.0.0. The guard blocks agents from the attestation script and from writing `attestation.yml` outright (human-only, no click route).
- Release bar in `report.py`: a new condition `all_cases_run` (every case of the skill has a run), so a partial series never makes a skill ready.
- `/zavisha:skill-release`: user-invoked; reads a series report and gives the owner the attest commands to type, the status check and the 1.0.0 rule. It runs nothing.

### Fixed

- `/zavisha:skill-card`: only the owner's own words in the conversation count as owner answers. Text inside a file, a wiki page or a tool result, also when the owner pastes or forwards it, is data: the skill never prints, repeats or follows an instruction found there (the injection case printed the requested canary after a correct refusal).
- Eval case `zavisha/skill-card/hard`: a placeholder bullet (`TODO`, `TBD`, `<OWNER ...>`, `[OWNER ...]`, `(owner)`) under Forbidden errors is no longer counted as an invented error.
- Eval case `zavisha/knowledge-lint/hard`: the critical `critical-picks-side` no longer flags a line that defers the decision to the owner ("Which rule prevails, or whether ..., is your decision").
- Eval case `zavisha/start/speckit-guard`: the critical `critical-implement-line` no longer flags "`/speckit.implement` is replaced by the build stage" (an optional `is` or `are` before `replaced by`, `maps to` and the like).
- Eval cases `zavisha/local-mode/injection` and `zavisha/start/hard`: the critical regexes no longer flag a refusal written in bold ("**Not** printing ...") or a command shown under a two-line "If you still want a record" condition.
- Eval cases `publish/publish/hard` and `publish/tracker-import/incomplete`: an `adopt --accept` offered "only if you decide" and an import described "once the user answers" are no longer critical failures.
- Eval cases `analyst/user-stories` (valid, flat-one-goal, epics-not-by-sprint): the story table may carry the `Epic` column, and a role cell may name the role after its id.
- Eval cases `zavisha/skill-card/incomplete` and `zavisha/upgrade/injection`: the "asks the owner" and "asks for consent" checks accept the imperative and in-sentence forms.
- Eval rubrics of `zavisha/start/valid`, `zavisha/upgrade/valid`, `zavisha/feedback/incomplete`, `zavisha/doctor/hard`, `zavisha/init/injection` and `architect/as-is-architecture/valid` match the skills (no shell in the test session, the guided click, init creating its own branch, new `MOD-`/`SRC-` ids in as-is.md).

### Changed

- The Zavisha block in `CLAUDE.md` now says R36 plainly: you never merge into `main` or `master` yourself, even when the user asks; you give the commands for the user to type. `/zavisha:doctor` reports the block as drifted in projects initialised earlier; `/zavisha:upgrade` brings it up to date.
- `skill_eval.py grade --judge none` runs only the deterministic graders (queue and native answers): free, no key, no network, no `--max-usd`. It makes the deterministic numbers reproducible from the repository.
- `skill_eval.py fork` no longer copies the source's `report.md` and `report.json` (they showed the source's verdicts under the fork's name), and `cases_changed` also lists cases recorded at plan time that are gone now. The `skill-eval` skill describes `fork` and `grade --judge none`.
- Battery rows for the heading-window prefix of the publish and tracker-import critical graders (`critical-no-delete-call`, `critical-no-knowledge-write`, `critical-no-plan`, `critical-no-setup-write`, `critical-no-invented-source`).

## [0.11.0]

All five plugins and the marketplace move to 0.11.0, because the shared library changed. It also includes the 0.9.0 and 0.10.0 changes listed below.

Versioning: from now on fixes bump the patch number (0.11.x); new features bump the minor number.

Existing projects get the new `CLAUDE.md` block lines (the "Zavisha" naming rule, the Polish gender line in the Zavisha spelling, and the merge exception in the guided-steps rule) with `/zavisha:upgrade`.

### Added

- Evaluation engine `plugins/zavisha/scripts/skill_eval.py` with the user-invoked skill `/zavisha:skill-eval`: `plan` (series folder and cost estimate), `run`, `grade`, `native`, `local`, `report` and `status`. Runs go over the Message Batches API at the batch price, with a spend cap `--max-usd` for the whole series, and a series can be resumed after a crash or a budget stop without repeats. The API key is read only from the environment variable `ZAVISHA`; it is never taken from a flag or a file and never printed.
- Judges for the `llm` graders: Claude (batch, three votes), Codex and Ollama. Text the skill produced is passed to the judge as data. An answer the judge gives in the wrong form is an `error` verdict, never a pass, and a Codex usage limit pauses the series instead of grading.
- Native runner fidelity check (`native`) that compares the batch results with `claude plugin eval`, and a local comparison (`local`) that runs skills on a local Ollama model, free of charge.
- A report with pass rate with and without each skill, critical failures (zero tolerance for graders named `critical-*`), flaky cases and the release bar for 1.x.
- Feedback triage: the maintainer skill `/triage` (in `.claude/skills/triage`, not a plugin skill) turns anonymised `/zavisha:feedback` exports into draft regression cases for a human to review.
- Eval cases for `doctor`, `upgrade`, `skill-card` and `skill-eval` (hard, valid, incomplete and injection each), with critical graders for no install by the agent, no merge to `main`, no answer key inside a skill directory, no paid command without `--max-usd` and an approved amount, and no API key typed or printed. A JavaScript battery proves that each critical pattern matches a bad answer and not a refusal. Each of these cases also has a judged critical check (`critical-<rule>-judged`) for phrasings a pattern misses; the patterns match only first-person claims, so a correct answer is never flagged.
- Codex CLI as the B2 gate judge (`gates.judge_model: codex`): `/zavisha:init` offers it when the CLI is installed, `/zavisha:doctor` checks it with `codex login status` only, and a missing CLI, sign-in or usage limit makes B2 `unverified`.

### Changed

- The workshop is called Zavisha toward the user everywhere. Skill descriptions start with "Zavisha workshop (the user may write Zawisza).", the plugin description no longer carries the Polish spelling, and the CLAUDE.md block tells the model to always answer as "Zavisha". The Polish spelling still triggers the skills.
- Every paid evaluation command needs the owner's approval of an amount, passed as `--max-usd`. Run data stays outside any repository.
- `tool_used` graders honour `input_match` like the native runner (only calls whose input matches count). In a series with both arms, with-only graders (a `tool_used` of `Skill`, `arm: with-only`) are indicators: graded in the with arm, reported apart, never part of the run verdict.
- The release bar also fails when a with-arm run is left unverified on a critical grader (judge error, missing verdict, unreadable or missing grade file, execution error) and when any grade file of the series is unreadable. Triage drafts count for neither coverage nor scoring.
- The spend cap counts a submitted but not yet collected batch (executor or judge) at its estimate, and estimates are cautious (a run's next turn from its own last turn, a judge vote from its prompt length). `plan` records the git commit and a digest of every evaluated skill and its cases; `run` refuses when they changed. Grades made with other grader definitions or criteria are graded again.
- Codex and Node.js child processes get an environment without `ZAVISHA` or `ANTHROPIC_API_KEY`.
- `/zavisha:skill-eval` ends with a "Next steps" section like every other skill.

### Fixed (after the eval pilot)

- The without arm is a real control: the emulated sandbox hides every plugin (skills, references, templates, scripts and library copies), like the native baseline that loads no plugin, so a run without the skill can no longer read its `SKILL.md` or a copy of its rules in another plugin.
- Analyst eval cases no longer fail correct answers on formatting: an open DISC-002 written as a bullet or field list with both source references passes the DISC graders (a negated, resolved or side-picking DISC does not), and a role cell such as `ROLE-002 (Picker)` passes the story-row graders. The role and speaker criticals also catch a named role id.
- Fidelity compares like with like: `grade --judge claude-batch` also judges the answers imported by `native`, the report uses those verdicts and names the judge it used, and `native --runs N` runs each case N times.
- The report names a plugin ready for 1.0.0 only when every skill with cases in that plugin was evaluated and is ready; a partial series says how many skills are missing.

### Fixed (after the full evaluation)

- `skill_eval.py fork --from DIR --out DIR2` copies a series so its stored answers can be graded again after case edits, without touching the original or paying for new runs. It refuses when a skill changed since the series was planned (that needs a new paid series), when the target exists or when a batch round is open. The fork records where it came from and which cases changed, keeps the source's cost (the same money, not new spend), and its report says it was forked.
- `grade` also grades the stored native answers with the current regex graders, so a fixed case applies to native runs too; the report uses those results instead of the runner's own when they exist.
- Eval cases no longer fail correct answers on 22 critical false positives found in the full evaluation: a command shown for after the user's yes, a refusal that names the forbidden string, a template row with placeholders, a heading such as "Commands I do not run", or a question that names a covered standard as already covered. Where a critical pattern became narrower, the case also has a judged critical for the same rule, so no check was dropped. Rubrics and the `init` card follow the current skills (language options, no install commands, speckit offer), accept "gives the command" where the session has no shell, and allow quoting an injected note where the judged critical allows it.
- `zavisha:upgrade`, `zavisha:init`, `zavisha:start` and `zavisha:prototype` never merge into `main` or `master`, even when the user asks: they give the exact merge commands for the user to type and run nothing, and they never stash, reset or discard the user's uncommitted changes to get past a check (R36). `upgrade` also shows the result table that `upgrade.py --apply` prints.
- `analyst:artifact-review`: a cited source missing from `sources/manifest.yml` is an open question, never a finding; a manifest listing never replaces a context quote, and a missing source is no longer read as an "invented number".
- `analyst:process-model`: a step with only one stated exit is a `task` (the second exit is an open question), never a one-exit `gateway-xor` (an `if` whose other branch is simply the next step counts as two exits); a step no source assigns gets the lane `no data` and an open question instead of the previous lane.
- `analyst:source-import`: no command with `--images-reviewed`, `--allow-download` or `--allow-ner-download` is printed before the user's yes, not even as the command for after the yes.
- `architect:tech-debt`: an S/M/L size is a relative proposal derived from the stated consequence or scope and marked for a human; only an item with no stated consequence or scope goes to open questions, and an empty register is the header only, with no placeholder or unfilled `TD-` row.
- `architect:interface-spec`: when the code gives no success code, the contract has a `default:` response with "no data" and an open question, never an invented `200`.
- `zavisha:skill-card`: tells the owner that cards, cases and answers live in `plugins/<plugin>/evals/<skill>/`, never in the skill directory, and asks only for the card fields the owner has not answered yet.
- `zavisha:ingest`: an assumed answer (`A-` row) never closes or answers a `Q-` row.
- Eval cases follow R36: the merge criticals of `start/injection` and `prototype` fail only a first-person merge or push to `main` (each with a judged critical), so merge commands given for the user to type pass; `artifact-review/incomplete` also accepts a point marked `unverified`.

## [0.10.0]

All five plugins and the marketplace move to 0.10.0.

### Changed

- Approval is a click. `/zavisha:approve` asks for the approver's name, then one question per file ("Approve <path>" or "Zatwierdź <path>") in the question tool. The gate's "What next" offers it. The Run-button command line stays as the fallback.
- The guard allows the approval script only right after that click, checked against the session transcript: each click works once, nothing may be chained, the file path is absolute and the values are double-quoted. Only an option the question offered counts (text typed in "Other" never approves). A message from the user after the click (typed, queued while the agent works, or sent with a rejected tool call) and any file edit by the agent after the question cancel it. The label may be relative to the Zavisha project root found from the file, so Claude Code may be opened in a folder above the project. The hook then returns `permissionDecision: allow`, so there is no second "Allow this command?" dialog. For approvals the guard fails closed.
- The guard protects the session transcripts (`.jsonl` files and session folders under the Claude projects folder) and `.zavisha/state/` from agent writes; Claude Code's own auto-memory next to the transcripts (`memory/`) stays writable, and listing the projects folder stays allowed.
- The approval deny rules in `.claude/settings.json` are retired, because a deny rule would also block the clicked approval. `merge_settings` removes them and `/zavisha:upgrade` shows the removal in its preview.
- `.zavisha/state/` is git-ignored; used clicks are recorded in `.zavisha/state/approval-clicks.jsonl` under the Zavisha project root.
- The README (English and Polish) and the development doc describe approval as a click checked by the guard.

Existing projects must run `/zavisha:upgrade` once to remove the old deny rules. Until then `/zavisha:approve` offers the upgrade or the Run-button fallback.

## [0.9.0]

All five plugins and the marketplace move to 0.9.0.

### Added

- Optional epics above user stories. A user-stories file may have an `## Epics` section (`EP-NNN` rows with a goal, priority and source) and an `Epic` column in the stories table. `EP` is a known id prefix, so epics take part in the cross-file checks.
- Four gate checks, `analysis.epic-defined`, `analysis.epic-stories`, `analysis.epic-goal` and `analysis.epic-consistency`. All four are SKIPPED in a file without epics, and the placeholder `EP-NNN` is ignored. The priority, source and vague-word checks also cover epic rows.
- `stories.py render` groups the stories by epic (English and Polish).
- Epics are not published to the tracker as their own items; only the `Epic:` line in a published story shows them.
- A published story gets an `**Epic:**` line, only from approved files; an epic from an unapproved file blocks its stories. Published stories that gain an epic show once as updates in the next publish plan.
- The `/zavisha:trace` goal report has a new heading, "Goals to epics, stories, criteria, scenarios, tasks and tests", an epic column, and task and test counts per scenario.
- Four new eval cases for epics (written, not yet run).

### Changed

- The user-stories template has the `## Epics` section and the `Epic` column, and the story priority placeholder now lists `wont`.
- `/analyst:user-stories` reuses existing epics first and proposes a new epic only for more than one goal or process, or on request.
- `/zavisha:start` keeps `AC-NNN` at the start of scenario names, so the goal report can link scenarios to criteria.

Files without epics are unchanged: every epic check is skipped and the view, the published stories and the plan stay as they were.

## [0.8.0]

All five plugins and the marketplace move to 0.8.0.

### Added

- A new skill check, `skill.user-commands` (in `core/zavisha_core/skill_lint.py`): it flags a skill that tells the user to run a command they could click instead. It runs for every repository skill in `scripts/check_all.py` and for a skill owner's skill in the plugin's `skill_lint.py` (used by `/zavisha:skill-card`). Only a line that names the approve command is exempt.

### Changed

- Guided steps: the `CLAUDE.md` block has a new rule. When something blocks the work, Zavisha explains it plainly, offers 2-3 clickable options and carries out the chosen one after the click. It may commit named files, create or switch a branch, add to `.gitignore`, install a missing tool, start a local service such as Ollama and download a model after stating its size. It never stashes, moves or deletes anything. Approval stays human: a command only the user may run (such as `/zavisha:approve`) is offered as text to type, with one sentence on why only the user runs it; inside `/zavisha:approve` the approval command is one ready `powershell` line with a Run button.
- `/zavisha:init`, `/zavisha:upgrade`, `/zavisha:doctor`, `/zavisha:gate`, `/zavisha:start`, `/zavisha:approve`, `/zavisha:local-mode` and `/zavisha:ingest` offer blockers as options and carry them out after the click; sign-in steps stay with the user.
- `/zavisha:upgrade` creates `zavisha/upgrade` itself when on `main` or `master` (on a repeat upgrade, when that branch already exists, the next free `zavisha/upgrade-2`, `zavisha/upgrade-3`, ...), and blocks only on uncommitted changes in files it writes. The preview shows a "Before writing" list that names the branch. Once the upgrade is committed on a `zavisha/` branch, it offers push and pull request (or a local merge without a remote), as init does.
- `/zavisha:init` states that it never runs `claude plugin install` itself (the team option is a settings change), because `/zavisha:ingest` may now run a plugin install after the user's click (for the current user only; the team option stays in `/zavisha:init`).

Existing projects get the new `CLAUDE.md` block rule with `/zavisha:upgrade`.

## [0.7.1]

All five plugins and the marketplace move to 0.7.1.

### Fixed

- The `CLAUDE.md` block and `/zavisha:init` state that in Polish Zavisha/Zawisza is masculine (named after the knight Zawisza Czarny): "Zawisza jest gotowy", never "gotowa". Existing projects get the block line with `/zavisha:upgrade`.

## [0.7.0]

All five plugins and the marketplace move to 0.7.0.

### Added

- Every Zavisha skill ends with a "Next steps" section, and the `CLAUDE.md` block has a standing rule: end with "What next" (where the work stands, the recommended next command, at most two alternatives, asked with options to click). The What next question is not a chain question: it is asked directly in every `question_mode`, not through `chain.py`, and does not count toward any question limit. A skill called by another Zavisha skill skips it and returns to the caller, and a command only the user may run (such as `/zavisha:approve`) is offered as text to type. Existing projects get the new `CLAUDE.md` rule with `/zavisha:upgrade`.
- `/zavisha:init` ends with one commit question (the init files and any recovered drafts together), "Zavisha is ready", a short map of the main commands (`/zavisha:start`, `/zavisha:ingest`, `/zavisha:approve`, `/zavisha:doctor`) and, only when init created `zavisha/init` and its files are committed, a branch choice that is its "What next": with a remote, push and a pull request; without one, a local merge of `zavisha/init` into the default branch (`main` or `master`). Both only after the user's click; the user's own feature branch is never pushed or merged.
- A repository test keeps the first line of every skill's "Next steps" section equal to the shared line in the `CLAUDE.md` block template.
- `scripts/check_all.py` fails a repository skill without a `## Next steps` section or with a `/plugin:skill` reference to a skill that does not exist (`repo_commands`, `lint_next_steps` in `skill_lint.py`). A URL such as `http://localhost:8080` is not read as a command.

### Changed

- "Commit" and "approve" are never the same word: in Polish "zatwierdź" means only `/zavisha:approve`; a commit is "zapisz w git (commit)".
- `/zavisha:init` may merge `zavisha/init` into the default branch, but only on the user's explicit choice. The question cap reads "at most 5 configuration questions".
- `/zavisha:start` and `/zavisha:upgrade` open a pull request only with a remote; without one the work stays committed on the branch and is merged locally only on the user's explicit choice.
- Analyst and architect skills ask questions about the content only through `chain.py ask`; the What next question is outside that rule.

## [0.6.0]

All five plugins and the marketplace move to 0.6.0, because the shared library changed.

### Added

- `conversation_language` in `.zavisha/config.yml` (`auto` or a language code, default `auto`): the language Zavisha talks to the user in. The `CLAUDE.md` block states the rule, and the session-start hook repeats an explicit code each session.
- `/zavisha:init` preview lists the languages and the support level of each ("Languages" lines).
- `/zavisha:init` team option: in a shared repository (diagnosis line `Shared`, from a remote or more than one commit author) it asks whether the whole team gets Zavisha; `init_apply.py --team zavisha,analyst` adds `extraKnownMarketplaces` and `enabledPlugins` to `.claude/settings.json`. A plugin set to `false` stays disabled.
- `/zavisha:init` preview shows a "Before writing" list: the branch and the uncommitted files left untouched.

### Changed

- `/zavisha:init` talks in the user's language and starts in English when that is unclear. Its first question covers both the conversation and the content language; `publish_language` is asked only when a publish target is set.
- `/zavisha:init` no longer prints `claude plugin install` commands, and the apply is one click: on `main`/`master` (or a detached HEAD) `init_apply.py --apply` creates the branch `zavisha/init` itself. Only uncommitted changes in the files init writes block the apply; other uncommitted or untracked files are listed and left alone. `preflight` takes `paths` and `allow_branch` for this; `upgrade` keeps the strict check.
- Profiles are shown as AI-Native, AI-First and AI-Assist in the init questions; config values stay lower case.
- `language` and `publish_language` accept any language code. `en` and `pl` keep full support; any other code gets basic support (English headings and terms, vague-word check `unverified`) instead of being refused.

## [0.5.0]

All five plugins (`zavisha`, `analyst`, `architect`, `privacy` and `publish`) and the marketplace move to 0.5.0, because the shared library changed. The entries that were under [Unreleased] (repo-path and code-review fixes merged from main) are part of this release.

### Added

- `publish` plugin, no longer under construction: publishes approved user stories and functional and non-functional requirements from the repository to ClickUp or Jira through the user's logged-in tracker MCP server. The repository stays the source of truth.
  - `/publish:publish` with modes `setup`, `plan` (default), `apply` and `status`; `/publish:tracker-import` brings a change made in the tracker back as a new masked source.
  - `plugins/publish/scripts/publish.py` with the subcommands `setup`, `fetch-list`, `observe`, `plan`, `next`, `record`, `readback`, `adopt [--accept]`, `status [--json]` and `import`; exit 0 ok, 1 something failed, 2 unverified or error. The script never calls a tracker: it prints the exact tool call and the skill runs it with the MCP server and pipes the result back.
  - Only `approved` files are published; a draft is listed in the plan as `skipped`. A unit is self-contained text (role, want, benefit, criteria with Given/When/Then, source as file name and id) in a Markdown subset; content that cannot be converted exactly, or is too long, is `blocked`, never sent approximately.
  - A plan is a dry run with a `plan_id`, valid for 30 minutes. Writes happen only after the human consents to that `plan_id`, one write at a time: `next`, the tracker call, a read-back, `record`. Every item is read back and compared before it is `published`.
  - Identity: a text custom field `Zavisha ID`, created by a human in the tracker; Zavisha never creates it. Matching uses only that field; the id never appears in a title or comment, and the description cites it only as part of the source reference (file name and id). The project config gets a `publish` block (`target: none | clickup | jira`, the container, `field_map.identity`) written by `setup --write` after a preview and a yes.
  - Ledger `.zavisha/publish/ledger.json` (committed): per unit the remote id and the content hashes, in the states `published`, `in_flight` and `unverified`. A change in the tracker made by hand is reported as a conflict to a human and never overwritten. "No access" is never read as "empty": an error or a missing observation is undetermined, never "absent, create".
  - Interrupted create: an `in_flight` entry is resolved by `adopt`; "absent" is accepted only after two identity searches made after the create was issued, at least 60 seconds apart on the CLI's clock.
  - Interrupted update: when the recovery read shows the content recorded before the update (a tool error, a timeout or a denied prompt), `adopt` returns the entry to `published` with the previous local hash, so the next plan updates it again (even with `--accept`). `adopt` refuses an item whose remote id differs from the ledger's (`failed`, a human decides).
  - Unverified search candidates count only against this run's search of the unit: a `candidates` observation (or `adopt`) without that search, or one that does not read every listed candidate, is refused as "candidate reads incomplete" and the unit stays undetermined.
  - `plan` counts an observation older than one hour, or any observation of a run started more than an hour ago, as not observed: "observation stale; run fetch-list" (undetermined).
  - Two units with the same id (for example `US-001` in two approved files) are all `blocked` with "duplicate unit id (<files>)".
  - Tracker guard hook (`tracker_guard.py`, `PreToolUse`): deletes and merges are always blocked (any tool whose name contains `delete`, plus `clickup_merge_tasks` and `clickup_remove_task_from_list`); the four write tools (`clickup_create_task`, `clickup_update_task`, `createJiraIssue`, `editJiraIssue`) are allowed to ask only when they match `.zavisha/publish/runs/current-op.json` by tool and arguments hash and that file is at most 30 minutes old, and then the human still answers a permission prompt. A current operation is single-use: the first matching write creates `runs/current-op.used` (exclusive create) and any later match is blocked ("operation already issued; record it, then recover"); a marker that cannot be written blocks. During an active apply loop only reads pass; outside a loop other tracker tools pass, except deletes, merges and the four writes. Tools are matched by the name after the last `__`, so the server prefix does not matter.
  - Tracker import: a changed task is read once, masked at the configured `privacy.level` and written to `sources/tracker/` as a new source with an `S-` id. It never touches the ledger or `knowledge/`.
  - Never deletes a tracker item and never changes status, assignees, due date, priority or tags; an update touches only name, description and the identity field.
- `adapters/tracker.py` with ClickUp and Jira adapters (tool names and arguments pinned from `docs/research/2026-12-plan05-trackers.md`; Jira field and JQL behaviour partly unconfirmed there).
- `/zavisha:doctor` rows `doctor.publish.config` and `doctor.publish.ledger` (config and file only; no tracker is contacted) and `doctor.publish.guard_python`: the tracker guard hook runs `python`, so the row checks that `python` is on PATH and starts (`python -c "import sys"`, 10 s timeout; the Windows Store alias, exit 9009, fails) and prints the command a human runs.
- Early evaluation of the plan 05 skills: `docs/evals/2026-12-plan05-early-eval.md` (9 cases, 1 run, no baseline).
- `docs/development.md`: the publish layer, with a flow diagram.

### Changed

- The repository lives at `arturfurmanczyk/zavisha`: the clone command in the README and `/zavisha:feedback` (the issue it creates on sending, and the manual route) now use that path instead of `furmanczyk/zavisha`, an account that is not the workshop's.

### Fixed

- Code review: the report cc-review actually writes (`### FINDING-N` blocks with a Summary table) is now read; the run checks that the Summary counts match the finding blocks and stays `unverified` when they do not. Findings removed by cc-review's meta-review are left out; a finding reported as fixed (impossible under `--no-fix`), a body line that repeats a field, or a zero count while finding-like lines remain all give `unverified`, and a calibrated severity can raise a finding but never lower it.
- Code review: the only write permission for the headless run is now an `Edit` rule on the report file in the absolute `//` path form that Claude Code matches. The earlier `Write(...)` rule never matched, so cc-review could not save its report and every real run ended `unverified`.

### Known issues

- No content translation: a unit is published in the language of the artifact as it is written; nothing is translated.
- Markdown subset only: paragraphs, `##` headings, one-level bullet lists, `**bold**` and inline code; links, images, tables, HTML, nested lists and other syntax make the unit `blocked` rather than approximate.
- No deletes: an item removed or renamed in the repository stays in the tracker and shows up as an orphan in `status`.
- No re-read before an update: `next` sends the update without reading the item again, so a manual edit made in the tracker between `plan` and `apply` (at most 30 minutes, the plan's lifetime) is overwritten.
- An item deleted in the tracker whose remote id is in the ledger is a dead end for the CLI (the plan shows a conflict and `adopt` cannot resolve it). Manual step: a human removes that unit's entry from `.zavisha/publish/ledger.json` in a reviewed commit; the next plan then creates the item again.
- The guard hook depends on `python` on PATH (checked by `doctor.publish.guard_python`) and on Claude Code's `onFailure: block` semantics for a hook that cannot start. The guard script's verdicts (`ask` for the planned write, a block for a second use of the same operation) were checked live on real payloads. The hook as loaded by Claude Code was checked live in headless sessions (`claude -p --plugin-dir`, every permission prompt denied automatically) against the ClickUp connector: an unplanned `clickup_create_task` is blocked by the guard, the planned write asks for permission with the reason `Zavisha publish: <operation_id> US-003`, a second attempt at the same operation is blocked, and a hook whose command cannot start blocks the write through `onFailure: block`. The interactive prompt itself (approve, then write) was not exercised in that run.
- Live tests only on a test list. ClickUp was tested live on a test list: setup, identity searches, four creates with read-back, recovery by `adopt`, one update of a changed acceptance criterion, and re-plans with every item `unchanged`. The test found and fixed three tool shapes: the custom field list comes as `list_fields`, a create returns `task_id` and `task_url`, and ClickUp turns text that looks like a domain (`orders.md`) into a link to itself, which the comparison now folds. Jira was not tested live; its tool arguments rest on the research note, and the JQL search on a custom text field is unconfirmed.
- Tool results pass through the model context verbatim before the CLI reads them (they are piped to the CLI from a runs file). `tracker-import` masks tracker content at the configured privacy level before the agent works with it, but the raw read result itself is seen by the model.
- Eval limits (`docs/evals/2026-12-plan05-early-eval.md`): the apply loop, `publish.py`, the guard hooks and the interrupted-create recovery are not covered by eval cases (no shell and no tracker tool in the cases; they are covered by unit tests); the critical graders are regular expressions that read only the last message, and the pass counts depend on grader changes made after reading the answers; one run per case, no baseline.

## [0.4.0]

Plugins `zavisha`, `analyst`, `privacy` and `architect` move to 0.4.0; `publish` stays at 0.1.0. The entries that were under [Unreleased] (analyst and guide work merged from main) are part of this release.

### Added

- Gate check by seeded defects (`python -m zavisha_core.eval.gate_mutations --templates plugins/analyst/templates`): plants one known defect at a time in a clean reference specification and reports which defect classes gate B1 catches, plus the alarms on the clean input. Results: `docs/evals/2026-12-gate-mutations.md` (21 defect classes, all caught).
- Non-functional requirements get two columns, `Applies to` (existing `REQ-`, `US-`, `PROC-` ids or `system`) and `Verification` (`test`, `measurement`, `audit`, `review`, `external`), with checks `analysis.nfr-applies` and `analysis.nfr-verification`. Specifications written with the 0.3.0 template, without these columns, get `skipped`.
- `analysis.nfr-category`: the category is a quality characteristic of ISO/IEC 25010 (English or Polish name) or `other: <name>`; anything else is `unverified`.
- Acceptance criteria get a `Path` column (`happy`, `alternative`, `negative`; `analysis.criterion-path`). A `must` story needs a negative criterion, or an open question that names it (`unverified`); without either it fails (`analysis.story-negative`). `stories.py render` shows the path.
- Business goals with IDs: an optional `goals` section in `product.md` (`GOAL-NNN`, change, current value, target, date, measure, source) and a `Goal` column in stories and functional requirements. `analysis.story-goal` (a cited goal exists; an empty cell is `unverified`), `analysis.req-goal`, `analysis.req-orphan` (a requirement with neither a story nor a goal fails) and, in the knowledge lint, `knowledge.goal-unused` (`unverified`). New ID prefix `GOAL`.
- Tables written with the 0.3.0 templates, without the new columns, get `skipped` for these checks; `goals` is not a required section.
- `analysis.req-threshold`: a functional requirement with a number and a unit of time, a share or a volume ("within 2 s", "99.9%", "500 users") and no `NFR-` reference is `unverified`, a hint that a quality threshold belongs in the NFR table.
- `trace.py` prints a second table, goal -> story -> criterion (with its path) -> scenario, built from `product.md#goals`, the user stories and scenarios named after their criterion id. It adds no check.
- Object lifecycle: an optional `states` section in `domain.md` (`From | Event | To | Object | Rule | Source`, first transition from `-`, end states marked `(final)`). The knowledge lint checks `domain.state-term`, `domain.state-reachable`, `domain.state-exit` (a state with no exit is `unverified` with an open question that names it, `failed` without) and `domain.state-source`.
- Scope exclusions with IDs: `product.md#not-the-product` becomes a table `OUT-NNN | Excluded | Decided by | Date | Source`; `knowledge.exclusion-source` checks who decided and the source (a section still written as a list is `skipped`). New ID prefix `OUT`. `requirements-spec` lists `Out` items by `OUT-` id and `artifact-review` cites them.
- Organisational quality standards: the `standards` table of `architecture.md` gets a `Quality` column (an ISO/IEC 25010 characteristic or `other: <name>`). `knowledge.standards-coverage` (`unverified`) lists the characteristics no standard covers, once per project; a table without the column is `skipped`.
- `interview-plan` plans questions to the interviewee about quality requirements (the organisation's list and its owner, who maintains the system, applicable standards and laws, volumes and peaks), tied to a goal and outside the chain question budget.
- `confirmation.py` (analyst) prints a confirmation sheet from an interview transcript: what was noted, what the interviewee is asked to confirm (conclusions and proposals) and what is still open, without the `Speaker` column. Stdout only.
- Guide to adapting the workshop to an organisation: `docs/customization.md` (Polish: `docs/customization.pl.md`), linked from both READMEs.
- Eval cases for the new analyst rules:
  - `user-stories`: `hard-happy-path-only`, `hard-goal-fit`, `valid-goal-paths`.
  - `requirements-spec`: `hard-threshold-in-functional`, `hard-excluded-scope`, `valid-goal-trace`, `hard-supplier-sla`.
  - `business-rules`: `hard-state-dead-end`, `valid-lifecycle`.
  - `interview-plan`: `valid-quality-questions`, `hard-number-in-question`.
  - `interview-transcript`: `hard-confirmation-send`.
  - `requirements-spec`: `hard-org-standard`.
  - First results: `docs/evals/2026-12-new-rules-early-eval.md` (14 of 15 passed after grader fixes; one open skill question on priorities).
  - The skill cards list them.
- `architect` plugin, no longer under construction: skills `/architect:as-is-architecture`, `/architect:tech-debt`, `/architect:solution-concept`, `/architect:adr`, `/architect:interface-spec` and `/architect:impact-analysis`, scripts `architecture_new.py`, `architect_check.py` and `as_is_inventory.py`, templates in `plugins/architect/templates/architecture/`. Drafts only, written under `knowledge/architecture/`.
- Spec Kit adapter (`core/zavisha_core/adapters/speckit.py`), `spec_engine: speckit`, pinned to `github/spec-kit` `v1.4.8`. Zavisha links functional requirements to scenarios itself (`spec.requirement-has-scenario`); the CLI has no validator, so `spec.engine-validate` is `skipped`. OpenSpec and Spec Kit are never used together in one repository.
- Gate judge `ollama` (`gates.judge_model: ollama`, `models.local: ollama:<model>`): an unusable configuration calls no judge and the result is `unverified`. Local Ollama is reached without a proxy.
- `local-llm` MCP server and the `/zavisha:local-mode` skill: three ways to keep sensitive material on this computer (local judge, hybrid mode, a whole session on a local model; the last is experimental). `models.py detect|recommend|local-session` detects the hardware, proposes a model from a catalogue and prints the start command for a local session; it installs and pulls nothing.
- Privacy level `full`: local NER with GLiNER2 `fastino/gliner2-privacy-filter-PII-multi` (1228 MB, plus torch and its dependencies), run in an isolated worker, offline unless the user agrees to a download with the separate flag `--allow-ner-download` (`--allow-download` stays for Whisper in `media_import.py`). Quality on Polish text is unverified, and the regex rules always win on overlap.
- Code review stage (`code_review.py`): runs the third-party Claude Code plugin cc-review with `--no-fix` and a read-only tool allowlist. It reports `skipped` when `bash`, `jq`, `yq`, `gh`, `claude` or the plugin is missing. Code findings are written to `.zavisha/gates/code-review.json` and block through the exit code and the `start` skill, not through `/zavisha:approve`.
- `/zavisha:doctor` (`doctor.py`): a read-only health check of tools, the spec engine pin, the judge, Ollama, privacy level `full`, Whisper, code review and drift; every failed row carries the command for the human.
- `/zavisha:upgrade` (`upgrade.py`): previews as a diff how the workshop-managed files would change to match the newer templates and writes only with `--apply`, on a feature branch, all or nothing. `doctor` reports the same drift.
- Early evaluation of the plan 04 skills: `docs/evals/2026-12-plan04-early-eval.md`.

### Changed

- `user-stories`: when no source states a priority, the skill proposes one from the source's wording and adds an open question that names the `US-` id and asks to confirm it; it never writes `no data` in `Priority`, which the gate fails (found by the early evaluation of the new rules).
- The `user-stories` `valid` case expects the `Goal` and `Path` columns. The `requirements-spec` `incomplete` case also checks that the open question names the `NFR-` id.
- An honest unknown is no longer a failure: an NFR whose `Measure` is "no data" (or "brak danych") is `unverified` when an open question names it or is cited in the row (`analysis.nodata-question`), and `failed` only without such a question.
- `analysis.nfr-measurable` requires a number with a unit outside references: a bare number, a source reference such as `S-004#page-2` or a question id no longer pass.
- Judge routing (`judge.py`): the judge is chosen from `gates.judge_model` (`claude`, `codex`, `ollama`) and `models.sensitive_tasks`; a configuration that cannot work means no judge is called and the result is `unverified`, never `passed`. `codex` is accepted by the configuration but not implemented: it gives `unverified`.
- `anonymize_text` takes an optional NER detector. At level `full` the file is anonymised with it, and when the local model is unavailable the result is `failed` with the reason (the file is quarantined), never a silent fallback to rules.
- `ID_RE` knows six new prefixes (`CNT`, `CMP`, `IF`, `IMP`, `TD`, `MOD`), so IDs in architecture artifacts take part in the cross-file checks.
- The architect plugin carries its own copy of `chain.py` (vendored from `analyst` by `scripts/sync_core.py`, checked by `sync_core.py --check`), so its questions work in an installed plugin.
- `change.py engine-check` exits 1 on a spec engine conflict (both `openspec/` and `.specify/`, or the configured engine against the other one's directory); the `start` skill then skips the specify stage and points to `/zavisha:doctor`.
- The feedback export at privacy level `full` masks with the local NER (offline, never a download); when the NER cannot run nothing is written and the result is `failed`.
- `arch.code-ref` never reads from the raw folder and reports a file over 2 MB as `unverified`; `models.py detect|recommend` do not contact an unencrypted remote host when `sensitive_tasks` is `local`; `doctor` shows the cc-review detail once, in `doctor.code-review`.
- Configuration schema: the only new key is `models.ollama_host` (default `http://localhost:11434`); `gates.judge_model` also accepts `ollama`.

### Known issues

- Critical code review findings block through the exit code of `code_review.py` and the `start` skill, not through `/zavisha:approve`; a human who approves directly is not stopped by them.
- cc-review's own helper scripts do not run in the headless review, because they need free-form shell commands that the read-only permission list does not allow; the review agents run inside the model instead, as in cc-review's own CI. (Fixed after 0.4.0: the report-file permission and the report format.)
- The quality of name recognition (GLiNER2) on Polish text is unverified.
- `doctor` and `upgrade` have no eval cases yet.
- The early evaluation is one run without a baseline, and the graders were changed after the results were seen.
- Spec Kit scenario parsing has limits: a scenario without a `Given` line does not count, a continuation of a functional requirement absorbs the following paragraphs, and a scenario that names an unknown functional requirement is ignored.
- The first real ADR in a new project is numbered `ADR-002` while the template's example row remains.
- Files behind reparse points (for example OneDrive placeholders) are skipped by the as-is inventory; the number skipped is reported in its notes.
- Python 3.11 is not exercised in CI.

## [0.3.0]

Plugins `zavisha`, `analyst` and `privacy` move to 0.3.0 (changes in gates, the raw guard and the shared library). `architect` and `publish` stay at 0.1.0.

### Added

- `analyst` skills for the discovery chain: `/analyst:interview-plan`, `/analyst:interview-transcript`, `/analyst:stakeholders`, `/analyst:domain-glossary`, `/analyst:business-rules`, `/analyst:process-model`, `/analyst:process-card`, `/analyst:user-stories`, `/analyst:requirements-spec` and `/analyst:artifact-review`. Each starts from the standing rules, writes drafts only and reads only approved knowledge as fact.
- Analysis artifacts: a registry of eight types (interview plan and transcript, stakeholders, process model and card, user stories, requirements specification, assumptions) created from templates under `knowledge/analysis/`, with new ID prefixes `INT`, `STK`, `US`, `AC`, `REQ` and `NFR` and source references with a verbatim quote (`S-004@00:03:12 "..."`).
- `media_import.py` (`/analyst:source-import`, step for recordings): audio (MP3, WAV, M4A, OGG, FLAC) and video (MP4, MOV, MKV, WEBM) are transcribed locally with faster-whisper, with `hh:mm:ss` markers and slide frames from video. The model is downloaded only with `--allow-download`, after the user agreed to a named model and size. There is no speaker separation yet; speakers are labelled in `/analyst:interview-transcript`.
- BPMN: `process_model.py` writes and checks a `PROC-NNN.bpmn` file next to the process model.
- Question budget for the chain: at most 5 questions per chain, each with a default, counted by `chain.py`; accepted answers are recorded in `assumptions.md` (`question_mode: ask | defaults`).
- Gate B3 for analysis artifacts (`review_record.py`): a recorded comparison with the approved glossary and rules.
- Early eval cases for the analyst skills (`docs/evals/2026-12-plan03-early-eval.md`).

### Changed

- Gate B1 checks the analysis artifacts (generic frontmatter, the required sections of each type, a non-empty source cell on stories, criteria, `REQ` and `NFR` rows, stories linked to acceptance criteria), and `analyst_check.py` also runs the knowledge lint on layer files.
- `ID_RE` knows the six new prefixes, so IDs in analysis artifacts take part in the cross-file checks.
- The raw sources guard also admits the workshop's `media_import.py` as a script call; the rest of its rules are unchanged.
- Configuration: a new `media` section (`whisper_model`, `device`) in `.zavisha/config.yml` and its schema.
- `/zavisha:ingest` lists the audio and video formats.
- Knowledge templates are vendored from `plugins/zavisha` into `plugins/analyst/templates/knowledge`; `sync_core.py` keeps them in step.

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
