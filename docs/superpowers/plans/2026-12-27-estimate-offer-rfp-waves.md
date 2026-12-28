# Offer and request for proposal: one order of building

The owner approved the build on 2026-12-27. The tasks are in `2026-12-27-estimate-rfp.md` (R) and
`2026-12-27-estimate-offer.md` (O); this file only replaces their two tables of waves. No file is in two sessions of
one wave.

| Wave | Sessions |
|---|---|
| 1 | R-S with the additions S-1 to S-7 of the offer plan (opus), R-F, O-P, O-X, O-L |
| 2 | O-F, R-A, R-C, R-D |
| 3 | O-A, O-B, R-E, R-G; then the full tests |
| 4 | O-K (opus), O-D, O-E, R-H |
| 5 | O-C, R-I; then the full tests |
| 6 | O-H |
| 7 | O-I, and R-J with O-J in one session; then the full tests |

Branches are `offer-<part>` and `rfp-<part>` as in the plans, cut from `feat/estimate-offer-rfp`. The leading session
merges, copies the core into the plugins and runs the related tests after each wave.
