# estimate

A Zavisha plugin that turns approved requirements into an effort estimate and an internal cost case for a decision: do it, do a smaller scope, or do not do it. It also handles the rounds after feedback.

Zavisha proposes hours for each work item, as a low / likely / high range with a reason, and a person confirms them; until then they stay `proposed` and cannot be in an approved version. The program computes every total. Money computed from hourly rates never enters `knowledge/`: the Markdown files hold hours, the prices of other costs and named placeholders, and the amounts are filled in only in the exported Word and Excel files.

## Commands

- `/estimate:effort` - splits the scope into work items with hours per role, other costs, coverage of every kind of work (build, testing, training, data migration, business people's time and so on) and the requirements left out, with a reason. Result: a draft `knowledge/estimates/<slug>/estimate-r1.md`.
- `/estimate:cost-case` - writes the internal decision document (at most about three pages) from one round of the estimate: the decision needed, the problem and the cost of doing nothing, the options side by side, what drives the range, and assumptions and risks. Result: `knowledge/estimates/<slug>/cost-case-r1.md` and, on request, the exported files below.
- `/estimate:revise` - records feedback as `FB-` rows and opens the next round (`estimate-r2.md`) with a computed difference in scope, hours and cost and a cause for each change. A round that was sent or approved is never edited; a draft nobody received is corrected in place.
- `/estimate:past-work` - prices finished work for your own information, as a private calculation. It reads the git history, documents and files, you accept the list of works, a person confirms the hours per specialisation, and the Excel file takes your own rates. It needs a git repository set up with `/zavisha:init`. The history may be short or empty; then documents and files are used, and the result says so. Result: a draft `knowledge/estimates/<slug>/estimate-rN.md` with `Basis` `past work` and, on request, `exports/estimates/<slug>/estimate-rN.xlsx`.
- `/estimate:hours` - records the hours you worked in a month, against an optional pool of hours (a month with no pool is allowed). It lists the work since the last entry from the git history, groups it into entries with plain descriptions and suggests a specialisation; you give the hours for each entry, to a quarter of an hour, and Zavisha never rounds up. It shows the state of the pool after every entry and warns at 70% and 90% of the pool and when the pool is passed; nothing is blocked. An estimate is never counted as worked time. Result: the work log `knowledge/work-log/<period>.md`.
- `/estimate:work-report` - at the end of the period, lists the entries without hours and the work that has no entry, then writes the draft report: a summary, the work by date, description, specialisation and hours, totals per specialisation and the pool (agreed, used, hours above it). It shows hours only, or amounts too for a rate set meant for the client. You read the draft and close the period by a click through `/zavisha:approve`; only then the Word and Excel files are made for sending. Sending stays with you.
- `/estimate:market-rates` - when you do not know a rate, collects market rates from public pages, or from a report you give, for the specialisations of an estimate or a list you name. It keeps the source of each one (publisher, link, publication date, the day it was read), and the program computes the lowest, typical and highest rate and the mean. What a firm charges a client for its work (`client-price`), what it charges for a hired-out specialist (`staff-leasing`), a self-employed person's rate (`b2b`) and pay under an employment contract (`employment`) are never mixed or converted. Fewer than three publishers reads `no data`. You take rates into a rate set by a click, or none; a code that already has a rate keeps it. No project, client or company name goes into a search query. It is not advice on what to charge, converts no currency and has no paid databases. It is not evaluated yet.

## Where things live

| Path | What is there |
| --- | --- |
| `knowledge/work-log/<period>.md` | The work log of one period: settings, entries `WL-NNN` (date, description, specialisation, hours worked) and totals written by the script. No rates and no amounts. Closed by approval; a closed period is never edited. |
| `exports/estimates/` | The Word and Excel report of a period for the invoice. Files made before the period is closed are marked as drafts; the ones to send are made after closing. With amounts they hold the client's rates. Git ignores the folder. |
| `knowledge/estimates/<slug>/estimate-rN.md`, `cost-case-rN.md` | The Markdown source of truth, in git. Hours, never rates or amounts computed from rates. |
| `.zavisha/estimate/market-rates.yml` | The observations of market rates with their sources, and what you took from them. Ignored by git. |
| `.zavisha/estimate/rates.yml` | The hourly rates per role (never per person), in named and dated sets, so an earlier round can still be recalculated. Ignored by git. |
| `exports/estimates/<slug>/cost-case-rN.docx` | The Word file for the sponsor or board. No rates. |
| `exports/estimates/<slug>/estimate-rN.xlsx` | The Excel workbook for whoever checks the numbers, with live formulas (change an hour or a rate and the totals follow). It holds rates, so treat it as confidential. |

When the project has market rates for the currency, net or gross, country and a code of the estimate, the workbook has one more sheet, "Market rates": the figures per specialisation, the amounts of each scenario at the lowest, typical and highest rate (a code with your own rate uses your rate), and the sources. The Word files never hold it.

The exported files are generated from the Markdown and are never edited back; new numbers are given in the conversation. A file made from a draft carries "DRAFT" (in Polish "ROBOCZE") in its name and on its first page or sheet. Without rates the estimate is complete in hours, and the exports say `no data` for money.

`rates.yml` needs a backup. It is ignored by git on purpose, so it is not in the repository history; whoever keeps it keeps a copy outside the project. Without it, the amounts of old rounds remain only in the Word and Excel files already exported, and a colleague who has only the repository sees hours, not amounts.

## Specialisations

Hours can be split between specialisations, each with its own rate, even when Claude Code did all the work. The list ships with the plugin; each has a code used in files and a name in the content language:

| Code | Name |
| --- | --- |
| `SPEC-analyst` | analyst |
| `SPEC-product-manager` | product manager |
| `SPEC-architect` | architect |
| `SPEC-developer` | developer |
| `SPEC-developer+ai` | developer, with AI's help |
| `SPEC-developer+native` | developer, AI-Native |
| `SPEC-designer` | UX/UI designer |
| `SPEC-tester` | tester |
| `SPEC-devops` | DevOps administrator |
| `SPEC-project-manager` | project manager |

- A project adds its own specialisations under `estimate.extra_specialisations` in `.zavisha/config.yml` (code and name). They are not written to `knowledge/domain.md`. Every installed plugin must be at 1.27.0 for this key to be accepted.
- A code is allowed wherever a `ROLE-` or `STK-` id is allowed, including `Confirmed by` and the rates.
- `/estimate:past-work` and `/estimate:effort` choose specialisations in one of three ways: suggested (the default: Zavisha proposes, you accept or correct), automatic (only when you ask for it), or manual (you pick from the list). Hours still wait for a person's confirmation, and Zavisha never fills in a rate; for market rates there is `/estimate:market-rates`.
- A mode is the ending of a code: no ending means without AI, `+ai` means with AI's help and `+native` means AI-Native. Every specialisation takes a mode, the built-in and the project's own. `/estimate:effort` and `/estimate:past-work` ask the mode with the specialisations, with a suggested default (developer and tester AI-Native, the others with AI's help) that you can change; the default is an assumption and is called so.
- A person is named without an ending: `Confirmed by`, `--by`, `--owner`, the role of a piece of feedback and the work log take a code without an ending only. An hour row or a rate takes a code with an ending.

## Scenarios

An estimate can compare up to three scenarios, each with a mode for every specialisation. The first one is the main one, called `main`: the totals, the cost case and the comparison of rounds use it, and the others appear only in the comparison. An estimate without scenarios behaves as before.

- A scenario has a short name and one mode for each specialisation in use. Manage them with `estimate.py scenario list`, `set`, `remove`, `main` and `cost`. A cost belongs to all scenarios or to named ones; a cost of one scenario is removed with it, after Zavisha says so.
- The list of works and the hours of one mode are shared: scenarios that give a specialisation the same mode use the same rows. Adding a scenario asks for confirmation only of the rows in modes that are new to the estimate. Changing a mode never carries hours over: the rows of the new mode are proposed again and confirmed.
- A scenario with a missing row is incomplete. The comparison then shows "incomplete" instead of a total. The check names the missing rows, approval is refused and exports are drafts until every scenario is complete. The totals and the cost case use `main` only.
- Rates: a general rate for each specialisation and an own rate for each mode. An empty own rate means the general one, and the output says which modes use the general rate.
- With two or three scenarios the Excel file has a comparison sheet: hours per specialisation, other costs and totals (low, likely, high) side by side, with the modes named. Zavisha shows no figure of savings and never derives the hours of one mode from another; the reader draws the conclusion.

## What past work does not have

`/estimate:past-work` is a calculation for you, not a document for a client, so it has:

- no Word file;
- no cost case (`/estimate:cost-case` says it is a private calculation and stops);
- no rounds and no list of changes between rounds (`/estimate:revise` stops the same way);
- no approval, and no yearly costs.

Rates are typed into the yellow cells of the Excel file, which then computes the amounts (without rates they say `no data`), or kept in `.zavisha/estimate/rates.yml` and applied with `use-rates`. Zavisha does not read the Excel file back: a rate typed there stays in that file.

## Installation

Install it with the other Zavisha plugins. Run `/zavisha:upgrade` once in an existing project before you store rates, so that `.zavisha/estimate/` and `exports/estimates/` are added to the project's `.gitignore`.

The work log needs no upgrade: it lives in `knowledge/work-log/`, and its report files go to `exports/estimates/`, which git already ignores. When the project uses the work log, every installed plugin must be at 1.28.0.

## What the work log does not do

- Invoices, tax and payment tracking.
- A stopwatch, or watching your activity: every hour comes from you.
- One pool or one report over several projects.
- Reports about individual people.
- Showing hours that Zavisha estimated as worked time: an estimate never enters the record of worked hours.

## What is not in stage 1

- An offer to a client: margin, commercial terms and a filter for confidential data (stage 2).
- A request for proposal and a comparison of the offers received (stage 3).
- Return on investment, payback or any benefit computed by Zavisha. The cost of doing nothing is quoted from the problem frame when a source gives it.
- A schedule, a Gantt chart or team allocation, and statistical simulation.
- Reading an edited Excel file back: Excel is output only in stage 1.
- PDF output: Word saves as PDF in one step.
