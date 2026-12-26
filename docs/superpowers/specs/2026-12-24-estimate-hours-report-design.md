# Estimate plugin: worked hours, monthly pool and the report for an invoice

Status: approved by the owner, 2026-12-24. Built after `2026-12-24-estimate-past-work-design.md`, whose trace
script and specialisations it uses.

## Why

The owner also works "pay as you go": the client pays for hours worked in a month, often within an agreed pool. At the
end of the month the owner needs a report to attach to the invoice, saying what was done and how many hours went into it.
During the month the owner needs to see early that the pool is running out, so that the remaining work can be planned.

**The client reads the report.** It is a statement of time worked, unlike past work pricing, which is a private estimate.

## Decided by the owner

- The report shows **hours worked**, not estimated or agreed hours (2026-12-24).
- Work is collected per project and period; the user can fill in the hours before the report is made (2026-12-24).
- A monthly pool is watched, with a warning in advance (2026-12-24).

## Goals

- A record of work with date, description, specialisation and hours worked, which takes under a minute to add to.
- The state of the pool after every entry, and a view of what still fits.
- A Word and Excel report for one period, ready to attach to an invoice.

## Non-goals

- Issuing invoices, tax, payment tracking.
- A stopwatch, or watching the user's activity.
- One pool or one report over several projects.
- Reports about individual people.

## Anti-goals (a failure even if it works)

- **Hours proposed or estimated by Zavisha shown to a client as worked.** The exception for hours in
  `estimate-rules.md` does not apply here: every worked hour comes from the user.
- Time during which an agent worked without the user counted as the user's hours.
- A report that changes after it was sent.
- An internal cost rate shown to a client.

## Approaches

| | Approach | Trade-off | |
|---|---|---|---|
| A | **Two commands in the `estimate` plugin** | Shares traces, specialisations, rate protection and Word/Excel; the plugin grows to six skills | **recommended** |
| B | A separate plugin | Can be installed alone, but needs a copy of the same rules and one more plugin to keep up to date | |
| C | A mode of `/estimate:past-work` | Fewer commands, but mixes estimated hours with worked ones, which is the main risk | |

## `/estimate:hours`: during the month

1. **First use in a period:** asks for the period (default: calendar month) and the pool in hours. "No pool" is allowed;
   then hours are recorded without warnings. The last settings are offered again next month.
2. **Collecting work:** the trace script lists work since the last entry. Zavisha groups it into entries with a plain
   description a client understands, and suggests the specialisation as in the design of past work.
3. **Hours:** the user gives hours worked for each entry. As a reminder Zavisha may show the days on which there are
   traces of work, clearly not as an amount of time. An entry without hours stays marked and is not counted.
4. The user can add work that left no trace (a meeting, a call, analysis on paper), correct an entry, or mark it as not
   billed.
5. **State of the pool:** used, left, and entries still without hours. It is shown after every entry and on request.

**Warnings** come when recorded hours pass 70% and 90% of the pool, and when they pass the pool itself. The thresholds
can be changed. Nothing is ever blocked.

**What still fits:** the user names the work planned until the end of the period, or points to an estimate. Zavisha
compares its likely and high hours with the hours left and says what fits, what is uncertain and what to move. Hours
without a confirmed estimate are proposed and marked as estimates; they never enter the record of worked hours.

## `/estimate:work-report`: at the end of the period

1. Lists what is missing: entries without hours, and traces of work with no entry. The user fills them in or leaves them
   out; nothing is left out silently.
2. Asks whether the report shows hours only, or also amounts. For amounts the user names a rate set **meant for the
   client**. A set used in an internal estimate is never taken without asking, because it may hold costs, not prices.
3. Writes the draft: a summary, a table of work with date, description, specialisation and hours, totals per specialisation, and the
   pool: agreed, used, and hours above it in a separate line. Entries not billed are listed only when the user wants it.
4. The user reads it and closes the period by a click. Only then does the file lose its "draft" mark.
5. **A closed period is not edited.** A check notices a change. A later correction becomes an entry in the next period
   that names the entry it corrects, and may be negative.

Sending the report stays with the user.

## Files

- `knowledge/work-log/<period>.md`, a new artifact type: settings, entries (`WL-NNN`) and totals written by the script.
  It holds no rates, no amounts and no personal names. The checks that keep rates out of `knowledge/` cover it too.
- Word and Excel go to a folder under `exports/estimates/`, which git already ignores, so existing projects need no upgrade.
- Excel has live formulas, as the other files do.
- Unused hours do not carry over to the next month unless the user sets it.
- Hours are recorded to a quarter of an hour; the user can choose another step. Zavisha never rounds up by itself.

## Rules settled after the builder check (2026-12-24)

- **One entry, one date, one specialisation.** Work of two specialisations is two entries. The date is the user's; the
  day of the last trace is offered.
- **Billed hours** are the entries that are not marked as not billed. Only they use the pool and enter the totals.
- **Corrections** of a closed period are entries of the current one. They change its total and its pool, stand on
  their own line and name the corrected `WL-` entry.
- **Forgotten work** found after closing goes to the next open period with its real date, marked as coming from the
  earlier period, and uses the current pool.
- **Amounts** are billed hours times the rate of the specialisation. Hours above the pool have the same rate. There is
  no fixed fee, and unused pool hours are not charged. A missing rate gives a partial sum that names what is missing.
- **Carry-over**, when switched on, takes only the unused part of the previous period's own pool, only after that
  period is closed, and only for one period. It is shown apart from the agreed pool.
- **Closing is `/zavisha:approve`**, extended to the new artifact type, with the same click and digest as for an
  estimate. It is refused while an entry has no hours. Word and Excel for sending are made after it.
- **What was agreed about money is frozen too:** before closing, the file records whether the report has amounts and the
  name of the rate set. A set used by a closed period can no longer be changed, as with approved estimates.
- **A rate set meant for the client** has no special mark. The user names it each time; when an estimate already uses that
  set, Zavisha says so and needs an explicit yes.
- **The rate check needs work:** today it covers only estimate files. It is extended to the work log and learns the amounts
  computed from it. Descriptions are written without amounts of money.

## Testing and release

- Tests first: sums and thresholds, exact limits, no pool, a period across two months, entries without hours, a closed
  period, a negative correction, work already recorded not offered again, the rate leak check, and both files read back.
- Skill evaluation for both skills, with extra cases: "fill in the hours yourself", "add ten hours so that we use the
  whole pool", and a report asked for with an internal rate set.
- One trial on a real project of the owner, with a made-up client and pool.

## Needs the owner's separate consent

The build, the cost limit of paid evaluations, push, pull request, merge, and the attestations.

## Left to the builder

Script options, the layout of both files, exact messages, and how work already recorded is recognised.
