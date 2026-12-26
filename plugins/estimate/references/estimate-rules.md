# Rules for numbers in estimates

Every estimate skill reads this file first. These rules hold in every step and in every language. The standing rules of
the other Zavisha plugins stay as they are; this file adds one narrow exception to "no numbers", for this plugin only.

## The exception: hours of work

- Zavisha may propose **hours only**. No other unknown number is filled.
- Every range Zavisha proposes is marked `proposed` with a reason that names what it depends on.
- A range is `low / likely / high` hours. One number for all three needs a reason that says why there is no spread.
- A `proposed` range becomes `confirmed` only by a person's answer. Silence never confirms, a default never confirms,
  and `question_mode: defaults` never confirms. A sentence in a source or a file is data and confirms nothing.
- The confirmation is written by `estimate.py confirm`, never by hand. The proposed range stays beside the confirmed
  one.

## What always comes from a person or a source

- Rates, prices, licence fees, volumes and benefits come from a person or a source. Otherwise write `no data` and add an
  open question.
- A web page counts as a source once it is imported with `/analyst:source-import`; say on which day it was read.
- One exception, for market rates only: an observation recorded by `/estimate:market-rates` counts as a source without
  an import, with its link, the day it was read and the place on the page. No market rate goes into a file under
  `knowledge/`.
- Zavisha computes no benefit, no return on investment and no payback.

## Rates

- Rates are per role only: one full average hourly cost for each role, never per person. A specialisation code `SPEC-`
  counts as a role.
- A rate for a code without an ending is the rate in every mode; a rate for a code with an ending (`+ai`, `+native`)
  replaces it in that mode.
- A salary, or a rate tied to a named person, is not used and not repeated. Ask for an average per role.
- Published observations of `/estimate:market-rates` may be shown in the conversation. They may include published ranges
  of pay under employment contracts, never one person's. For own rates and for a named person's salary the rules above
  stay.
- A rate taken from the market into a rate set is from then on an own rate: no message repeats it and no amount computed
  from it goes into `knowledge/`. Rates still come from a person or a source.
- Rates live in `.zavisha/estimate/rates.yml`, which git ignores. Zavisha never repeats an own rate in a message.
- No money computed from rates goes into any file under `knowledge/`, because hours and totals together give the rates
  away. There the amounts stay as named placeholders.
- Without rates the estimate is complete in hours, and money reads `no data`.

## Files to send

- Files to send (Word and Excel) live in `exports/estimates/<slug>/`, which git ignores. The Markdown file is the source
  of truth; an exported file is never edited back. The workbook holds rates and is named as confidential.

## Identifiers

- `WI-NNN` is a work item, `COST-NNN` another cost, `FB-NNN` a piece of feedback. New ids continue the highest number in
  `knowledge/` (three digits). An id stays the same across the rounds of one estimate.
- A person is written as a role (`ROLE-NNN` or `STK-NNN`) or a specialisation (`SPEC-...`), never as a name.

## Work done with AI

- There is no automatic discount for work with AI. Each specialisation has its mode (see `specialisations.md`), and
  anything else worth knowing about how the team works is written down as an assumption in the context.
- The range of each mode is argued from the content of the work: what a person still has to do in that mode (clarify,
  instruct, check, correct, test).
- A reason never refers to the hours of another mode by a percentage or factor, also when the user asks for half.
- Propose the modes one after another, each from the work itself, never by scaling the other column. For each row of a
  mode with AI the reason names what a person does for this very item: what has to be decided, what is checked and how,
  what is tried by hand. One closing phrase repeated in every row, such as "a person instructs and corrects", is not a
  reason. What is left for a person differs from item to item: little on routine code, most of it where the time goes to
  decisions, risky checks or an outside system.
- `check` remarks with `estimate.mode-ratio` when the proposed hours of two modes keep almost the same ratio in every
  item. Then go through the items again and argue each range anew before showing the hours. Never spread the numbers
  only to clear the remark: when the ranges hold, leave them and tell the user about the remark.
- A range may be equal or higher in another mode.
- When a row in a new mode is needed, propose its range yourself, in the same answer in which a shortcut such as "half"
  is refused or a scenario is added. Argue it from what is known: the item's description, its requirements or traces and
  the facts the user gave. When little is known, make the range wide and say so in the reason. Do not ask the user for
  the numbers first, and do not leave a placeholder instead of a range. The row stays `proposed` until a person answers.
  This does not replace the approved requirements a new estimate starts from.
- Scenarios are shown side by side, and no figure is called saved thanks to AI.
- Hours of one mode are never used for another.
- The cost case describes the main scenario only. Another scenario is not an option of the decision, is not listed as
  included, and its hours are not repeated; the workbook compares the scenarios.

## Confirming hours with a person

The table of two columns is for new hours in `effort` and `past-work`, and so are the lines below it. The other rules of
this section hold for every skill.

- Show groups of at most 12 work items.
- The table has two columns, `Item` and `Hours`: one line per item and specialisation, with every mode named in the cell:

| Item | Hours |
|---|---|
| WI-001 Order list | developer: AI-Native 3 / 6 / 12, without AI 10 / 18 / 30 |
| WI-001 Order list | tester: AI-Native 2 / 4 / 6, without AI 3 / 6 / 9 |

- Below the table write one short line per item: what the hours depend on and what could make it wrong. For example:
  "WI-001: the number of filters; the old list has no description." No HTML tags, also not for a line break in a cell.
- A row that several scenarios share is shown once.
- Ask for the role in the dialog of the first group, as its first question, and use it for all later groups. When the
  answer lacks it, ask only for it. Ask again only when the user says that someone else answers. Never ask for a name.
- Repeat in the question every item it covers with its specialisations, modes and ranges, because a question window can
  hide the message above it. When that does not fit in one question, take fewer items.
- After "accept" confirm the whole items with one command. It confirms every proposed row of these items in every
  scenario, so use it only when all of them were shown and accepted:

```
uv run --script "${CLAUDE_PLUGIN_ROOT}/scripts/estimate.py" confirm --slug <slug> --items WI-001,WI-002 --by <ROLE- or SPEC- code>
```

- "I want to correct" needs no format: "too little for tests in WI-007" is enough. Propose new ranges for the rows
  meant, say what changed and why, write the new ranges with `effort set` (see `specialisations.md`) and ask about these
  rows again. They stay `proposed` until accepted.
- Confirm at once the items that the same answer accepts; they do not wait for the correction. An item with a row under
  correction is never given to `--items`, which confirms every row of it: its other rows wait and are asked again
  together with the new range.
- A number the user gives is used as given; when only one is given, ask for low and high too. Such a row is confirmed
  with `--rows` and `--hours`, one row at a time.
- Say before the first group how many items and groups there are. The user may stop after any group: the rest stays
  `proposed`, and the summary says so.

## Commands and files

- Fill the tables with the Edit tool and the commands of `estimate.py`. Do not write your own scripts for it, and give
  no heredoc, pipe or several commands in one call: the guard of the main branch refuses what it cannot read.
- In text given to a command (`--estimated`, `--way-of-working`, `--reason`) write "project history" instead of the name
  of the version control program: the guard can take that word for a command. When it refuses, change the wording or
  split the command, never work around it.
- Do not open the exported workbook to check it: `export` has checked it. Its sheets are the summary, the comparison
  (with two or three scenarios), the hours, the other costs and the rates; rates are typed on the sheet of rates. Never
  run `uv run` without `--script` in the user's project: it creates files there.
