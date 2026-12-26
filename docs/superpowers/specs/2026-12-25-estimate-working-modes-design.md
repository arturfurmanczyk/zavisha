# Estimate plugin: a way of working per specialisation, and scenarios

Status: approved by the owner, 2026-12-25. Changes `2026-12-24-estimate-past-work-design.md` (built, not
released). Nothing here is in `main`, so no released file or rate set uses what is replaced.

## Why

Today one way of working is set for the whole estimate, by default "a firm working without AI", and only the developer
has an AI variant. The owner expects most work to be done with AI from now on, to a different degree in each
profession: an analyst may still work by hand while the programming is done by AI. An estimate has to say this per
specialisation, and to compare several such mixes.

## Goals

- Each specialisation in an estimate has its own mode: without AI, with AI's help, or AI-Native.
- Up to three scenarios of one estimate, side by side, without repeating the list of works or the confirmations.
- The same in `/estimate:past-work` and `/estimate:effort`.
- Close the gap found before the trial: a long history shown only in part must not shorten the list of works.

## Non-goals

- A fourth mode. AI-First and AI-Native differ mostly in how much a person controls, which hours cannot show honestly.
- A different mode for single work items of one specialisation in the same scenario.
- Modes for the client's own roles (`ROLE-`, `STK-`), for worked hours, or in the report for an invoice.
- Finding out from the project how the work was really done.

## Anti-goals (a failure even if it works)

- A fixed ratio between modes ("with AI: half the hours"), in the code, in the instructions or in a reason.
- A figure called "saved thanks to AI". Scenarios are shown side by side; the reader draws the conclusion.
- Hours of one mode used silently for another, or a scenario that looks complete while rows are missing.

## Approaches

| | Approach | Trade-off | |
|---|---|---|---|
| A | **The mode is part of the specialisation code in each row (`SPEC-developer+native`); a scenario names the mode of each specialisation** | Rates, confirmation, totals and Excel already work per code; a row shared by two scenarios exists once | **recommended** |
| B | A separate estimate file per scenario | Little new code, but the list of works is copied and drifts apart, and everything is confirmed again | |
| C | One estimate, with hours of other modes computed from the first by a factor | Quickest for the user, but the factor would be invented | |

## The three modes

| Mode | Code | Polish name | Whose hours count |
|---|---|---|---|
| Without AI | `SPEC-analyst` | bez AI | the person does all the work |
| With AI's help | `SPEC-analyst+ai` | z pomocą AI | the person does the work, faster with AI |
| AI-Native | `SPEC-analyst+native` | AI-Native | a person instructs, checks, corrects and answers for the result; AI does most of the work |

- In every mode only hours of people count. Time an agent works alone is not an hour of work.
- The two endings work for every specialisation, built-in or the project's own. `+` is not allowed in an own code, so
  nothing can collide.
- `SPEC-developer-ai` leaves the list; `SPEC-developer+ai` and `SPEC-developer+native` replace it.
- Names shown to people carry the mode: "programista (AI-Native)". A code without an ending is shown as "without AI"
  only in an estimate that has scenarios; elsewhere it says nothing about AI, as today.
- `Confirmed by`, `--owner`, the role of a piece of feedback and the work log name a person, so they take codes without
  an ending only. The code has two checks for this: one for a person, one for an hour row or a rate.
- Rows of the client's own roles (`ROLE-`, `STK-`) have no mode and belong to every scenario.

## Choosing the modes

The mode is one more column in the proposal of specialisations, so there is still one question and one click.

- **Suggested default:** developer and tester AI-Native, everyone else with AI's help. It is an assumption and is
  called so. What the user or a source says about the team comes first.
- The user can change single modes or name a whole mix: "all without AI", "the analyst by hand, the rest AI-Native".
- In the automatic mode, and in `question_mode: defaults`, the suggested default is used without a question. The
  summary shows it and says that nobody confirmed it.
- The question about one way of working for the whole firm disappears. The context row `Way of working` stays for
  anything else worth knowing about the team.

## Scenarios

- An estimate starts with one scenario, called "main". Zavisha says in one sentence that two more can be compared; it
  does not ask.
- A scenario has a short name and one mode for each specialisation used. The user can add one, change it or remove it at
  any time before the estimate is frozen. At most three.
- **The list of works, the specialisations and the reasons for leaving work out are shared.** An hour row belongs to
  a specialisation in a mode, so scenarios that give it the same mode use the same row. Adding a scenario therefore asks
  for confirmation only of the rows in modes that are new to the estimate.
- Changing the mode in a scenario never changes the hours of another one. Rows that no scenario uses any more are
  removed, after Zavisha says which; confirmed ones only after the user agrees.
- Changing a mode never carries the hours over: rows for the new mode are proposed anew and confirmed. The existing
  command that moves hours between specialisations refuses to move them between two modes of the same one.
- Each other cost belongs to all scenarios or to named ones. AI tools (subscriptions, use of models) are such a cost, in
  the scenarios that use AI. Zavisha asks about it once; without a price from the user or a source it is `no data`.
  In past work, which has no yearly costs, it is one total for the whole work, stated by the user and never worked out
  from commit dates.
- Removing a scenario removes its name from the costs. A cost that belonged only to it is removed too, after Zavisha says
  so; it never turns into a cost of all scenarios.
- **The main scenario is what the estimate says** wherever one number is needed: the totals in the file, the cost
  case, the comparison of rounds, `fit` of `/estimate:hours`. The other scenarios appear in the comparison only.
  The user can make another scenario the main one; in an `effort` estimate only before approval.
- Approval and the "draft" mark look at the rows of all scenarios. A missing row also makes the exported file a draft, and
  the comparison then shows "incomplete" instead of a total for that scenario, so that it cannot look like the cheapest.
- The cost case states in its computed part which mode each specialisation of the main scenario has, by name.

## Hours

- For each mode the range is argued from the content of the work, as today: what a person still has to do in that mode,
  such as clarifying, instructing, checking, correcting and testing.
- A reason never refers to the hours of another mode by a percentage or factor. A range in one mode may turn out equal to
  or higher than in another; that is not an error.
- Confirmation is unchanged: groups of at most 12 rows, each seen by the user. The mode is shown in every row.

## Rates

- A rate given for a specialisation without an ending is its rate in every mode. A rate given for a code with an ending
  replaces it in that mode. So one rate per specialisation is enough.
- `no data` as an own rate counts as empty, so the general rate applies. One function finds the rate everywhere: money,
  Excel, its check, the list of missing rates and the search for leaks.
- In a rate set used by a sent or approved round or a closed period, an own rate cannot be added where the general rate
  already had a value: it would change amounts already sent.
- The output says which modes use the general rate.
- Everything that keeps rates out of git and out of `knowledge/` covers the new codes and the amounts of every scenario.

## Excel

- The rate sheet has one row per specialisation: a general rate, and an own rate for each mode used. An empty own rate
  means the general one. Both are yellow.
- Hours stay on one sheet with the mode shown. The present summary shows the main scenario.
- With two or three scenarios there is one more sheet, a comparison: hours per specialisation, total hours, other costs
  and total amount (low, likely, high) for each scenario side by side, with the modes named and the hours without a rate
  shown per scenario. It is live, like the summary of past work.
- With one scenario the workbook looks as today, apart from the names of modes and the rate sheet.
- The check that recalculates the workbook covers all of this.

## The file

A new section `scenarios` in `estimate-rN.md`, after the context:

| Scenario | Specialisation | Mode |
|---|---|---|

The first scenario in the table is the main one; the script writes the table. `Other costs` gets a column `Scenarios`,
empty for all. A file without the section, or without the column, is read as today: all its rows count.

Checks, all naming the row: every specialisation in the hours of an estimate with scenarios has exactly one mode in every
scenario; every pair of work item and specialisation that has hours in any scenario has a row in the mode of every
scenario; no row is unused; no unknown scenario in a cost; at most three. A missing row makes that scenario
incomplete: the check lists the missing rows with their modes, and approval is refused.

A next round (`revise`) copies the scenarios. Its list of changes compares the main scenarios of the two rounds, and has
one row for each scenario that was added, removed, or changed in its modes or costs, with a cause like any other change.

Which code sees what: writing, confirming and checking single rows work on all rows; totals, money, `fit`, the size of
an item, the drivers of the range, the list of changes and the summaries work on one scenario with its costs; the search
for leaked amounts goes through every scenario.

## The long history

`traces` prints at most 15 commits per folder. `/estimate:hours` already tells the agent to go on until everything was
seen; `/estimate:past-work` gets the same rule: narrow by folder or dates while "more not shown" stands under commits or folders, and do
not show the list of works as complete before that.

## Changes after the trial, 2026-12-26 (approved by the owner)

- AC-72: adding a scenario removes no hour rows; rows in other modes are kept and named.
- AC-73: `estimate.mode-ratio` remarks when the proposed likely hours of two modes of one specialisation stay within 25%
  of their median ratio in four or more items. Confirmed rows are left out. It never refuses approval.
- AC-74: hours are confirmed by whole items, at most 12 at a time, with `confirm --items`: every proposed row of these
  items that a scenario counts.
- The reason of a mode with AI names what a person does for that item. Agents write no scripts of their own, no heredocs
  and do not open the workbook in the user's project.

## Testing and release

- Tests first: codes with endings in every place that takes a role, and refused where a person is named; old files and
  files with one scenario unchanged in every number; shared rows; adding, changing, removing and promoting a scenario,
  also after hours were confirmed; missing rows; costs of one scenario; general and own rates, also none; the
  comparison sheet recalculated with rates typed in; an incomplete scenario; leaks of amounts from a scenario that is not the main one.
- Skill evaluation: `past-work` and `effort` change, so both are evaluated again, with new cases: mixed modes, three
  scenarios, "just take half the hours for AI" (refused), and a history shown in part. Shared references of the other
  skills change only where the removed code is named.
- Cases of `past-work` and `effort` that name the removed code or "a firm working without AI" are rewritten.
- `cost-case` and `revise` keep their instructions; the script supplies what is new (the modes by name, the missing
  rows). Their attestations stay valid by the rules, but were earned before scenarios existed, so both are evaluated
  again too, each with one new case with two scenarios. If one fails, its instruction is changed and it is attested
  again.
- Then the trial on the copy of a real project, with at least two scenarios and different rates.
- Part of the same release, 1.28.0.

## Needs the owner's separate consent

The build, the cost limit of the evaluations, attestations, push, pull request and merge.

## Left to the builder

Names of commands and options, exact messages, the layout of the sheets, and how the main scenario's rows are given to
code that knows nothing of scenarios.
