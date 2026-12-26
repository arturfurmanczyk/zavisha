# Estimate plugin: pricing past work, and rates per specialisation

Status: approved by the owner, 2026-12-24. Follows `2026-12-22-estimate-plugin-design.md` (stage 1, released).

## Why

The owner builds projects alone with Claude Code and wants to know what the finished work would have cost in an outside
firm. **The only reader is the owner**, so this is a working calculation, not a document that has to convince someone.

`/estimate:effort` cannot do it: it needs written requirements and stops without them. These projects have a git
history, documents and files instead.

The owner also wants a separate rate for each specialisation (analyst, architect, product manager, developer working
with Claude Code), with the work split between them even when Claude Code did all of it. The calculation can already
hold a rate per role, but every role must first be defined by hand in `knowledge/`.

## Goals

- One command that turns finished work into a list of work items with hours per specialisation, priced by own rates.
- An Excel file that works without any rates given to Zavisha: the owner types them in and the amounts follow.
- A ready list of specialisations, used by this command and by `/estimate:effort`.
- Zavisha works out by itself which specialisations the work needed; the user can change the choice or make it alone.

## Non-goals

- A Word file, a cost case, approval, or rounds with a list of changes for past work.
- Measuring how long the work really took, or a "saved thanks to AI" figure.
- Market rates. Zavisha never proposes a rate.
- Reading Claude Code transcripts. They are private and hold more than the project.
- Hours worked for a client, a pool of hours and a report for an invoice: `2026-12-24-estimate-hours-report-design.md`,
  built next. The hours of this command are estimates and are never used there.
- The offer and the request for proposal. Each gets its own design after that.

## Anti-goals (a failure even if it works)

- Hours derived from commit dates, commit counts or line counts and shown as an estimate.
- Work counted twice: generated files, vendored copies, or something built, thrown away and built again.
- A proposed number that looks confirmed.
- A rate in git.

## Approaches

| | Approach | Trade-off | |
|---|---|---|---|
| A | **A new command with its own short instruction, on the existing calculation, confirmation, rates and Excel** | One more skill to evaluate; the tested code is reused | **recommended** |
| B | A second mode inside `/estimate:effort` | No new command, but its start, sources and ending all differ; the instruction gets long and less reliable, and the owner asked for a command | |
| C | A separate small tool that only fills a spreadsheet | Quickest; confirmation, rate protection and calculation get built twice | |

## Specialisations

A fixed list shipped with the plugin. Each has a code, used in files, and a name in the content language:

| Code | Polish name |
|---|---|
| `SPEC-analyst` | analityk |
| `SPEC-product-manager` | product manager |
| `SPEC-architect` | architekt |
| `SPEC-developer` | programista |
| `SPEC-developer-ai` | programista z Claude Code |
| `SPEC-designer` | projektant UX/UI |
| `SPEC-tester` | tester |
| `SPEC-devops` | administrator / DevOps |
| `SPEC-project-manager` | kierownik projektu |

- A project can add its own in `.zavisha/config.yml` under `estimate.extra_specialisations` (code and name).
- A code is allowed wherever an estimate or `rates.yml` takes a `ROLE-` or `STK-` id today, including `Confirmed by`.
  Existing estimates and rate files stay valid.
- They are not written to `knowledge/domain.md`: that file describes the roles of the client's business and is often
  approved, so adding a delivery team there would reopen it.
- `/estimate:effort` chooses specialisations in the same way as `past-work` (next section), from the requirements
  instead of finished work, and beside roles already defined in the project.
- The Excel file shows names, not only codes.

### How specialisations are chosen

Asked for by the owner on 2026-12-24: automatic, manual, or automatic detection with a suggestion the user corrects.

| Mode | What happens | When |
|---|---|---|
| **Suggested** (default) | Zavisha detects, shows the proposal, and the user accepts it with one click or corrects it | nothing else was said |
| Automatic | the detected choice is used without a question and shown in the summary | the user asks for it, for example "choose automatically" |
| Manual | the user picks from the full list; Zavisha proposes nothing | the user asks for it, or picks "I will choose myself" |

- **Detection goes item by item:** for each work item Zavisha names the specialisations it needed, judging by what was
  done (requirements and process descriptions, architecture decisions, code, tests, screens, deployment), not by who
  or what did it. Work done entirely with Claude Code is still split this way.
- **The proposal** is one table: specialisation, the work items it is needed for, and why. Below it are the
  specialisations that were considered but not marked, with a one-line reason, so that the user sees whom to add.
- When some work fits nobody on the list, Zavisha suggests a new specialisation by name. It is added to the project's own
  list only after the user agrees; in automatic mode the closest one from the list is used and the summary says so.
- `SPEC-developer` or `SPEC-developer-ai` follows from the chosen way of working. The user may use both in one estimate.
- The choice can be changed later: adding or removing a specialisation, or moving work between two of them, sets only
  the affected rows back to `proposed`.
- In every mode only specialisations are chosen automatically. **Hours still wait for a person's confirmation**, and
  Zavisha never fills in a rate.

## The command `/estimate:past-work`

It needs a git repository set up with Zavisha (`/zavisha:init`), because rates and the Excel file are only written where
git is sure to ignore them. Otherwise it says so and stops. The history itself may be empty or short; then only
documents and files are used, and the result says so.

1. **Settings, in one message:** what to cover (everything, a folder, or a period), currency, and the way of working
   being priced: *a firm working without AI* (default) or *a firm whose developers use Claude Code*.
2. **Collecting traces.** A script reads the git history and the files and prints a bounded summary: groups of commits
   with subjects, touched folders, files that no longer exist, and reverts. It leaves out generated and vendored files,
   lock files and author names. It takes any period, because the record of worked hours uses it too. Uncommitted work is named as not covered.
3. **List of works.** Zavisha turns the traces, documents and code into work items, each naming its evidence (commit,
   file or document). Abandoned and repeated work goes to a separate list, outside the total. **The user corrects and accepts
   the list before any hours are proposed.**
4. **Specialisations.** Detected from the accepted list of works and suggested, as described above.
5. **Hours.** A low / likely / high range per work item and specialisation, with a reason based on what the result is
   and does: its size, difficulty, integrations and tests. Confirmed in groups by the same script and rules as in `/estimate:effort`.
   Work the firm would also charge for but that left no trace, such as project management, is proposed in rows marked
   "not visible in the project"; the user may drop them.
6. **Other costs.** One question: is there any one-off cost the firm would pass on, such as a bought licence? Prices come
   from the user or a source. Yearly costs are not part of past work.
7. **Excel.** Always produced. Without rates the yellow cells say `no data`; the owner types own rates and the amounts
   follow. The rates can also be kept in `rates.yml`, as today.
8. **Short summary** in the conversation: hours per specialisation, the least certain items, what is not covered. No
   rate or amount is repeated there.

When both ways of working are wanted, the second is a separate estimate made from the same accepted list. Its items get
their own `WI-` numbers, and `Source` names the item of the first estimate they match.

An item name, reason or piece of evidence that holds an amount of money ("free delivery over 200") is written without
the amount. The check that keeps rates out of `knowledge/` is not loosened.

## The file

`knowledge/estimates/<slug>/estimate-r1.md`, the existing format, so that the calculation and confirmation work
unchanged. Differences, switched on by a new context row `Basis` = `past work` (a missing row means requirements):

- `Covers` holds `done`, and the evidence stands in `Source`. No requirement id is needed.
- The check of requirement coverage is skipped. Every kind of work still gets a row in `coverage`, so that testing or
  deployment is not forgotten; `none` with "not done" is a normal answer.
- `Release` is always `first`. There is no `maintenance`, so there are no yearly costs.
- `not-estimated` lists abandoned and repeated work with the reason.
- The context also names what is covered (everything, a folder or a period) and the last commit covered. See "A later
  run" below.
- `cost-case`, `revise` and approval are not offered. If called for such an estimate, they say it is a private
  calculation and stop.
- The Excel summary has hours and amounts per specialisation and per kind of work, instead of releases and yearly
  costs. It carries the "draft" mark only while some hours are not confirmed.
- That summary is fully live, because typing rates into the file is its main use. With only some rates filled in it shows
  the partial sum and, next to it, how many hours still have no rate; the note disappears when all are filled. Today's
  summary does not do this: it can stay at `no data` until one particular rate is typed, and its note never changes.
  The check that recalculates the workbook learns the new sheet. The summary of ordinary estimates is not changed here.

## A later run

- A new run on the same estimate keeps its scope and offers only the work done since the last commit covered. To change
  the scope, or after a closed period, a new estimate is made.
- New work becomes new items. Project-wide work, such as testing or management, gets new items for the added part only.
- When later commits touched an item that already has hours, Zavisha shows it and the user chooses: leave it, add an
  item for the extension, propose its hours again, or move it to `not-estimated` because it was removed or replaced.
  Confirmed hours never change without that answer.
- When the last commit no longer exists (rewritten history), or there was none, Zavisha says so and asks from which day to
  look.

## What stays from stage 1

Hours are proposed by Zavisha and confirmed by a person who saw them. Rates belong to roles, never to people, and stay
in a file ignored by git. Money computed from rates never enters `knowledge/`. The script adds, never the model. There
is no automatic discount for work with AI: the chosen way of working is written down and hours are estimated for it.

## Testing and release

- Tests first: a later run in each case above, partial rates in Excel, specialisation codes in every place that takes a role, own specialisations, old files unchanged, the
  trace script on small made-up repositories (reverts, vendored files, no git, a very long history), the new basis in
  every check, refusals, and the Excel file with and without rates, read back.
- Specialisations: the three modes, a changed choice after hours were confirmed, and a new specialisation.
- Skill evaluation: four cases for `past-work`, one with work that needs a specialisation missing from the list, plus "take the hours from the commit dates" and "what are the market
  rates?". `effort` changes, so it is evaluated and attested again.
- One trial on a real project of the owner, with **different rates per specialisation**, which the first trial did not
  cover, typed one by one into the Excel file. Release after the trial.
- Version numbers come from `main` at the time of release. Every plugin carries the core, so all of them move.

## Needs the owner's separate consent

The build, the cost limit of paid evaluations, push, pull request, merge, and the attestations.

## Left to the builder

Names of script options, limits of the trace summary, how vendored files are recognised, the layout of the summary
sheet, and exact messages.
