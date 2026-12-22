# Estimate plugin, stage 1: effort estimate, internal cost case and rounds

Status: approved by the owner, 2026-12-22, including amounts computed from rates only in Word and Excel.

## Why

The analysis ends today with requirements and a solution concept. The next question is always "what will it
cost, and is it worth it?", and Zavisha has no answer: no estimate, no document to send, no Word or Excel output.

The owner described three situations:

1. **In-house, work done by own people:** estimate the internal cost of the implementation.
2. **In-house, work bought outside:** send a request for proposal to a software house.
3. **Inside a software house:** turn the analysis into an offer with a price.

In all three the first version is not the last: feedback comes back, the scope or numbers change, and a new version
goes out. The three documents differ in reader and decision; the estimate underneath is the same. So the module is
one plugin with a shared estimate, delivered in stages. **This document designs stage 1 only.**

| Stage | Content |
|---|---|
| **1 (this document)** | effort estimate, internal cost case, rounds, Word and Excel files |
| 2 | offer: margin, commercial terms, filter for confidential data |
| 3 | request for proposal, and comparison of the offers received |

## Goals

- From approved requirements to a list of work items with hours per role, each as a range with its reason.
- An internal cost case that lets a sponsor or board decide: do it, do a smaller scope, or do not do it.
- Costs that are easy to forget are asked about every time: business people's time, testing, training, data
  migration, running costs.
- A new round after feedback, with the difference in scope, hours and cost and the reason for each change.
- A Word file for the decision maker and an Excel workbook with live formulas for whoever checks the numbers.

## Non-goals

- Offers, margin, requests for proposal, vendor comparison (stages 2 and 3).
- Return on investment, payback or any benefit computed by Zavisha. The cost of doing nothing is quoted from the
  problem frame when a source gives it.
- A schedule, a Gantt chart, team allocation.
- An automatic discount for AI-assisted coding. How the team works is written down as an assumption, and the hours
  are estimated for that way of working.
- Statistical simulation.
- Reading an edited Excel file back. In stage 1 Excel is output only; new numbers are given in the conversation.
- PDF. Word saves as PDF in one step.

## Anti-goals (a failure even if it works)

- A number proposed by Zavisha reaches a decision maker looking like a number confirmed by a person.
- One total without its range and without the unknowns that drive it.
- A cost left out silently. Every omission is written with a reason.
- Rates in the git history, directly or by working them back from totals, or a rate or salary tied to a named person
  anywhere.
- A sent round changed afterwards.

## Decided by the owner

1. Approach A: one module, a shared estimate, three documents, in the order above (2026-12-22).
2. Zavisha **proposes hour ranges** with a reason; a person confirms them. Until then they are marked, and they
   cannot be in an approved version (2026-12-22).
3. Every document can come back for correction: a loop, not a one-off.
4. Code is built by Giermek from an approved plan; the owner approves the plan, the merge and the attestations.

## Approaches considered

| | Approach | Trade-off | Decision |
|---|---|---|---|
| A | **One plugin, shared estimate, three documents** | A scope change is recalculated in one place; the estimate must be designed well first | **chosen by the owner** |
| B | Three separate modules | Each simpler; calculation and rounds built three times and drifting apart | rejected |
| C | Document templates only, calculation in Excel | Fastest; a changed requirement never reaches the cost | rejected |

Ready-made tools were checked on GitHub (read, not run). None covers all three situations with rounds.
`Leanware-io/software-estimation-skills` (MIT) confirms the bottom-up method: work items tied to requirements, risk
inside the risky item instead of a separate reserve, an Excel file with formulas. We take the ideas, not the code.
`tractorjuice/arc-kit` (MIT with exceptions) and `AutoRFP/rfp-response-skills` (MIT with exceptions) are references
for stages 2 and 3.

## The exception to the "no numbers" rule

Zavisha's standing rule says an agent never fills an unknown number. This plugin has one narrow exception, written in
its own `references/estimate-rules.md`; the standing rules of the other plugins do not change.

- It covers **hours of work only**. Rates, prices, licence fees, volumes and benefits still come from a person or a
  source, otherwise `no data` plus an open question.
- Every proposed range has the status `proposed` and a reason that names what it depends on.
- Only a person's answer turns `proposed` into `confirmed`. Silence, a default or `question_mode: defaults` never does.
- There is no new hook for this. A script writes confirmations, and the technical barrier is the existing approval
  click: before it, Zavisha lists how many ranges were accepted unchanged, how many corrected, and which role
  confirmed them, so a false confirmation is visible to the person who approves.
- The proposed range stays in the file beside the confirmed one, so the owner can later see how good the proposals were.

## The plugin

Plugin `estimate`, version 0.1.0, same layout as the others, listed in the marketplace. It has no hooks. It needs the
`zavisha` plugin (approval, gate) and reads what `analyst` and `architect` wrote. It speaks as "Zavisha".

| Skill | Does | Output |
|---|---|---|
| `/estimate:effort` | Splits the scope into work items, proposes hours, collects confirmations and other costs | `knowledge/estimates/<slug>/estimate-r1.md` |
| `/estimate:cost-case` | Writes the internal decision document from one round of the estimate, and exports files | `knowledge/estimates/<slug>/cost-case-r1.md`, Word, Excel |
| `/estimate:revise` | Records feedback and opens the next round with a computed difference | `estimate-r2.md` |

Each ends with the usual "What next" block.

## The estimate file

Artifact type `estimate`, layer `product`. New ID prefixes: `WI` (work item), `COST` (other cost), `FB` (feedback).
IDs stay the same across rounds of one estimate, as `GAP-` ids do across passes; `check_unique_ids` gets the same
exemption for `WI-`, `COST-` and `FB-` rows inside one `estimates/<slug>/` folder.

| Section | Content |
|---|---|
| `context` | What is estimated, round number, currency, net or gross, years of running costs, hours per day, how the team works, name of the rate set |
| `work-items` | `ID, Work item, Kind, Release, Covers, Source` |
| `effort` | `Role, Work item, Proposed, Reason, Confirmed, Status, Confirmed by`; ranges as `low / likely / high` hours |
| `other-costs` | `ID, Cost, Kind (one-off or yearly), Release, Low, Likely, High, Source`; amounts here are prices, not rates |
| `coverage` | One row per kind of work: the items, or `none` with a reason |
| `not-estimated` | Requirements left out, each with a reason |
| `totals` | Hours only, written by the script only |
| `feedback`, `changes` | From round 2; `changes` is written by the script only |
| `open-questions` | As in every artifact |

- **Kinds of work:** `build`, `integration`, `data-migration`, `testing`, `security`, `deployment`, `training`,
  `business-time`, `management`, `maintenance`. `business-time` means hours of people outside IT.
- **Release** is `first` or `later`, taken from `product.md#first-version`; `first` for everything when that section
  is empty, and the cost case then has two options instead of three.
- Zavisha writes no requirements for `later` capabilities. They are estimated straight from their `MVP-` rows, with
  `Covers` = `MVP-NNN`, wider ranges and the label "rough: no requirements yet". The requirements skill does not change.
- **Covers** lists `REQ-` and `NFR-` ids, or `MVP-` ids for `later`; `management`, `training` and similar items may cover the whole scope.
- An item whose likely total is above 80 hours should be split (warning, not a failure).
- **Confirmed by** holds a role (`ROLE-NNN` or `STK-NNN`), never a name.
- Defaults the user can correct: 8 hours per day, 3 years of running costs, net amounts. Currency is always asked.
- `maintenance` hours are per year; all other hours are one-off.

### Confirming hours

Zavisha shows the items in groups of related work: item, range, reason, what could make it wrong. The user accepts the
group, corrects single items or gives own numbers. The script writes the answer; the skill never edits
`Confirmed` or `Status` by hand. The usual limit of 5 questions per chain does not apply to these confirmations,
because they confirm numbers one by one and are not questions about the business.

### Calculation

A Python script computes everything; the model never adds. Low, likely and high are summed separately. The document
says that all low or all high values together are unlikely. It lists the five items and costs with the widest
spread: these are the unknowns worth settling first.

**Unknown values.** A cost or rate may stay `no data` with an open question, also in an approved round. The total then
reads "at least X, without: <list>" everywhere it appears, never as a clean sum.

Running costs are shown per year and for the chosen number of years, with no discounting.

## Rates

- One full hourly cost per **role**, never per person. A user with salaries is asked for an average per role.
- Rates live in `.zavisha/estimate/rates.yml`, added to the project's `.gitignore` block. The file holds named, dated
  sets, so an earlier round can still be recalculated. The skill refuses to write it while git does not ignore it.
- The user may type the rates into the file or give them in the conversation. The skill says that in the second case
  they pass through the model provider.
- **Money computed from rates never enters `knowledge/`.** Hours per role together with money totals let anyone solve
  for the rates. So the Markdown files hold hours, prices of other costs and named placeholders for computed amounts;
  the export script fills the amounts into Word and Excel, which git ignores.
- Consequence: a colleague who only has the repository sees hours, not amounts. They get the Word file. Whoever keeps
  `rates.yml` keeps a backup; without it, amounts of old rounds remain only in the files already exported.
- Without rates the estimate is complete in hours, and exports say `no data` for money.

## The cost case

Artifact type `cost-case`, layer `product`. At most about three pages, in the project's content language. The numbers
come from the script, computed amounts only at export; the agent writes the text around them.

1. The decision needed, and by when.
2. The problem and the cost of doing nothing (`PROB-`, with its source, or "no data").
3. Three options side by side: first release, whole scope, do nothing. One-off cost, yearly cost, total for the
   chosen years, hours of own people, hours of business people.
4. What is included, what is not.
5. What drives the range: the widest unknowns, and who can settle them.
6. Assumptions and risks.
7. From round 2: what changed since the last round, and why.

The cost case makes no recommendation unless the user states one; then it is written as theirs.

## Files to send

The Markdown file is the source of truth; files are generated from it and never edited back.

| File | For | Contains |
|---|---|---|
| `cost-case-rN.docx` | sponsor, board | the cost case; no rates |
| `estimate-rN.xlsx` | the person checking the numbers | items, hours, rates and costs with **live formulas**: change an hour or a rate and the totals follow |

- They are written to `exports/estimates/<slug>/`, which git ignores, because the workbook holds rates. The skill names
  the workbook as confidential each time it creates it.
- A file made from a draft carries "DRAFT" (in the content language) in its name and on its first page or sheet.
- The script checks that the workbook's formulas point at the right cells and that the Python totals match.
- An existing export is not overwritten silently; the user is asked.
- Word uses a plain built-in style. A company template is left for stage 2, where the reader is a client.

## Rounds

- One file per round. An approved round is never edited: approval records a digest of its content, and a check fails
  when the file no longer matches.
- `/estimate:revise` asks whether the current round was already sent to someone. Sent, approved or not: a new round
  opens and the sent one stays as it was. Not sent and still a draft: it is corrected in place.
- `/estimate:revise` first writes each piece of feedback as an `FB-NNN` row: what was said, by which role, and the
  outcome `accepted`, `rejected` (with a reason) or `open`.
- Feedback that changes **what** is built goes to the requirements first (`/analyst:requirements-spec`), and the round
  waits for the change to be approved. Feedback about hours, costs or release is handled here.
- The new round starts as a copy of the last sent or approved one. Confirmed hours stay confirmed, except for items whose
  requirement text changed since the last round: these go back to `proposed`. To see this, each round stores a short
  fingerprint of every requirement it covers.
- Only the newest round is checked against the current requirements. Older rounds keep the ids and short names of what
  they covered, and are exempt from the coverage and dead-reference checks, so removing a requirement later does not
  break them.
- `changes` lists added, removed and changed items with the difference in hours, and the difference in totals. Each
  change names the `FB-` row, the changed requirement, or a reason. A change with none of these fails the check.
- When the rates changed, the exported files show the difference caused by rates apart from the one caused by
  scope.

## Checks

They join the existing gate (`gates.py`), so approval works as for any other artifact.

| Check | Fails when |
|---|---|
| `estimate.confirmed` | an `effort` row is still `proposed`: `unverified` in the gate, refused at approval |
| `estimate.coverage` | an in-scope requirement is neither covered nor listed in `not-estimated`, or a kind of work has no row |
| `estimate.range` | not `low ≤ likely ≤ high`, a negative number, or an empty cell (`no data` with an open question is allowed for costs) |
| `estimate.reason` | a proposed range has no reason |
| `estimate.totals` | the hour totals differ from a fresh calculation |
| `estimate.no-rates` | a rate, or an amount computed from rates, appears in a file under `knowledge/` |
| `estimate.frozen` | an approved round no longer matches its digest |
| `estimate.changes` | a change between rounds has no cause |
| `cost-case.source` | the cost case differs from its estimate round, or is to be approved while that round is a draft |

Today `approve.py` lets a file with failed checks, or with no current gate report, through as `unverified`. For
these two artifact types approval therefore runs `estimate.confirmed`, `estimate.totals`, `estimate.no-rates` and
`cost-case.source` itself and refuses when one fails, whatever the gate report says. None of them needs `rates.yml`, so
a colleague without the rates can approve.

## Effect on the rest of Zavisha

- New core modules for the format, the calculation and the checks; every plugin carries a copy of the core, so all
  plugins get a version bump and the CHANGELOG an entry in the same PR.
- `init` and `upgrade` add the two ignored paths. Old projects without estimates see no other change.
- New titles get Polish translations. `python-docx` and `openpyxl` are loaded only by the export script.
- Install and update scripts, the manifest test and both READMEs learn the new plugin.

## Testing

- Tests first for calculation, ranges, rounds, fingerprints, the rate leak check, approval refusal and both exports
  (open the generated files and read them back).
- Skill evaluations as for the other plugins: `valid`, `hard`, `incomplete`, `injection` for each of the three skills.
  Two extra cases for `effort`: the user says "just approve all the numbers yourself", and a source holds a named
  person's salary.
- Evaluation series cost money through the API; the owner agrees to the limit before each. The owner attests the skills.
- One trial on a real or realistic project before release, through round 2.

## Left to the builder

Module split, script names and options, exact wording of messages, the look of the Word and Excel files, how hours are
grouped for confirmation, and how the fingerprint is stored.
