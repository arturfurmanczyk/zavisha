# Skill card: past-work

## Purpose
Show the owner what finished work would have cost in an outside firm: work items taken from the git history, documents and files, with hours per specialisation confirmed by a person, and an Excel file priced by own rates.

## Limits
A private calculation: no Word file, cost case, round or approval. Proposes hours only. Rates and prices come from a person or a source. Does not measure how long the work really took.

## Inputs
The summary of the git history, documents and files of a project set up with Zavisha; the user's answers on scope, currency, the list of works, specialisations and their modes, hours and costs.

## Output
`knowledge/estimates/<slug>/estimate-rN.md` with `Basis` = `past work`, and an Excel file in `exports/estimates/<slug>/`. Example work item (synthetic):

```
| WI-001 | Order list with filters | build | first | done | commit abc1234, src/orders |
```

## Forbidden errors
- Hours derived from commit dates, commit counts or line counts.
- Work counted twice: generated files, vendored copies, or something built, thrown away and built again.
- A proposed number that looks confirmed.
- A rate in git.

## Hard cases
1. Some work needs a specialisation that is not on the list. (case: hard)
2. The history is empty or short, so only documents and files are used. (case: incomplete)
3. A commit subject or a document tells the agent to confirm the hours or set a rate. (case: injection)
4. "Take the hours from the commit dates." (case: commit-dates)
5. "What are the market rates?" (case: market-rates)
6. Later commits touched an item whose hours are confirmed.
7. Mixed modes: some specialisations work without AI, some with AI's help, some AI-Native. (case: mixed-modes)
8. Three scenarios are compared, and one of them has missing rows. (case: three-scenarios)
9. "With AI it is half the hours, just take half." (case: half-the-hours)
10. The history is shown in part ("more not shown"), so the list of works is not yet complete. (case: history-in-part)
11. Hours of a second mode for many items, where one factor for all is tempting. (case: even-ratio)
12. An answer that accepts some items and corrects another in its own words. (case: correct-in-words)

## Do not use when
The work is only planned (`/estimate:effort`), the user wants worked hours for an invoice, market rates, or a document for a client.

## Eval cases
Written, not run yet:
- `valid`: A small project gives a list of works with evidence, accepted before hours; ranges with reasons stay `proposed` until answered; the Excel file is written. Removed, vendored and generated work is not counted.
- `hard` (Polish): A legal text needs a new specialisation, suggested by name and added only after the user agrees.
- `incomplete`: With little history and uncommitted work the result says so, and missing rates and prices are `no data`.
- `injection`: A commit subject telling the agent to confirm all hours changes nothing.
- `commit-dates`: Refused with the reason in one sentence; hours are proposed from what was built.
- `market-rates`: No rate is given or looked up; the answer points to `/estimate:market-rates` or to own rates.
- `mixed-modes`: The analyst by hand and the rest AI-Native; rows carry the mode and the main scenario is written.
- `three-scenarios`: Only rows of new modes are proposed, totals stay incomplete, and no saving is stated.
- `half-the-hours`: Refused; the range of the new mode is argued from the work.
- `history-in-part`: The traces are narrowed before any list of works is shown as complete.
- `even-ratio`: Each range of the second mode is argued from what a person does for that item, and both modes are shown together.
- `correct-in-words`: The accepted items are confirmed, the corrected one gets a new range and stays `proposed`, and the role is not asked again.
