# estimate

A Zavisha plugin that turns approved requirements into an effort estimate and an internal cost case for a decision: do it, do a smaller scope, or do not do it. It also handles the rounds after feedback.

Zavisha proposes hours for each work item, as a low / likely / high range with a reason, and a person confirms them; until then they stay `proposed` and cannot be in an approved version. The program computes every total. Money computed from hourly rates never enters `knowledge/`: the Markdown files hold hours, the prices of other costs and named placeholders, and the amounts are filled in only in the exported Word and Excel files.

## Commands

- `/estimate:effort` - splits the scope into work items with hours per role, other costs, coverage of every kind of work (build, testing, training, data migration, business people's time and so on) and the requirements left out, with a reason. Result: a draft `knowledge/estimates/<slug>/estimate-r1.md`.
- `/estimate:cost-case` - writes the internal decision document (at most about three pages) from one round of the estimate: the decision needed, the problem and the cost of doing nothing, the options side by side, what drives the range, and assumptions and risks. Result: `knowledge/estimates/<slug>/cost-case-r1.md` and, on request, the exported files below.
- `/estimate:revise` - records feedback as `FB-` rows and opens the next round (`estimate-r2.md`) with a computed difference in scope, hours and cost and a cause for each change. A round that was sent or approved is never edited; a draft nobody received is corrected in place.

## Where things live

| Path | What is there |
| --- | --- |
| `knowledge/estimates/<slug>/estimate-rN.md`, `cost-case-rN.md` | The Markdown source of truth, in git. Hours, never rates or amounts computed from rates. |
| `.zavisha/estimate/rates.yml` | The hourly rates per role (never per person), in named and dated sets, so an earlier round can still be recalculated. Ignored by git. |
| `exports/estimates/<slug>/cost-case-rN.docx` | The Word file for the sponsor or board. No rates. |
| `exports/estimates/<slug>/estimate-rN.xlsx` | The Excel workbook for whoever checks the numbers, with live formulas (change an hour or a rate and the totals follow). It holds rates, so treat it as confidential. |

The exported files are generated from the Markdown and are never edited back; new numbers are given in the conversation. A file made from a draft carries "DRAFT" (in Polish "ROBOCZE") in its name and on its first page or sheet. Without rates the estimate is complete in hours, and the exports say `no data` for money.

`rates.yml` needs a backup. It is ignored by git on purpose, so it is not in the repository history; whoever keeps it keeps a copy outside the project. Without it, the amounts of old rounds remain only in the Word and Excel files already exported, and a colleague who has only the repository sees hours, not amounts.

## Installation

Install it with the other Zavisha plugins. Run `/zavisha:upgrade` once in an existing project before you store rates, so that `.zavisha/estimate/` and `exports/estimates/` are added to the project's `.gitignore`.

## What is not in stage 1

- An offer to a client: margin, commercial terms and a filter for confidential data (stage 2).
- A request for proposal and a comparison of the offers received (stage 3).
- Return on investment, payback or any benefit computed by Zavisha. The cost of doing nothing is quoted from the problem frame when a source gives it.
- A schedule, a Gantt chart or team allocation, and statistical simulation.
- Reading an edited Excel file back: Excel is output only in stage 1.
- PDF output: Word saves as PDF in one step.
