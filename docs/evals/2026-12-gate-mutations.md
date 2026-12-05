# Gate check by seeded defects (gate B1, analysis checks)

**Seeded-defect check, deterministic, no model.** A clean reference project is copied once per mutation operator; each copy gets exactly one known defect and the deterministic analysis checks run on it. The score says how many of these defect classes gate B1 catches. It is a lower bound of gate quality, not proof that an analysis is complete: a gate can catch all 15 classes and still miss a defect nobody seeded.

## Method

| Item | Value |
| --- | --- |
| Module | `core/zavisha_core/eval/gate_mutations.py` |
| Command | `PYTHONPATH=core uv run python -m zavisha_core.eval.gate_mutations --templates plugins/analyst/templates` |
| Reference project | user stories and a requirements specification for a meeting-room booking example (Polish, `lang: pl`), built from the analyst templates with `create_artifact`; synthetic data only |
| Mutations | 15 operators, M01-M15, one defect each (list below) |
| Detected | the mutated copy has a `failed`, `unverified` or `error` result that the clean project does not have (messages compared without file locations) |
| Alarm on clean input | any result other than `passed` on the clean project |
| Test | `tests/test_gate_mutations.py` keeps the reference clean and the NFR classes caught |

## Results

| Mutation | Defect | Before (0.3.0) | After (Unreleased) | Caught by (after) |
| --- | --- | --- | --- | --- |
| M01 | unmeasurable adjective in a requirement | yes | yes | b1.forbidden-term |
| M02 | requirement without a source | yes | yes | analysis.source |
| M03 | requirement cites a story that does not exist | yes | yes | analysis.req-stories |
| M04 | priority outside MoSCoW | yes | yes | analysis.priority |
| M05 | story role not defined in the domain | yes | yes | analysis.story-role |
| M06 | acceptance criterion without an outcome (Then) | yes | yes | analysis.criterion-gwt |
| M07 | negative path removed (happy path only) | no | no | - |
| M08 | functional requirement with no story (orphan) | no | no | - |
| M09 | quality threshold in a functional requirement | no | no | - |
| M10 | NFR measure without a unit | no | yes | analysis.nfr-measurable |
| M11 | NFR measure is only a source reference | no | yes | analysis.nfr-measurable |
| M12 | NFR 'no data' without an open question | no | yes | analysis.nodata-question |
| M13 | NFR applies to a requirement that does not exist | no | yes | analysis.nfr-applies |
| M14 | NFR verification method unknown | no | yes | analysis.nfr-verification |
| M15 | NFR category outside the quality model | no | yes | analysis.nfr-category |
| | **Detected** | **6 of 15** | **12 of 15** | |

Before the change, `nfr-measurable` passed any measure containing a digit, so "95" and "S-001#page-3" counted as thresholds (M10, M11). The NFR table had no `Applies to` or `Verification` column, so M13 and M14 had nothing to check.

### Alarms on the clean reference

| Version | Check | Status | Message |
| --- | --- | --- | --- |
| Before | analysis.nfr-measurable | failed | NFR-002: state a measurable threshold in Measure |
| After | analysis.nodata-question | unverified | NFR-002: threshold unknown, open question Q-002; a human provides the value |

NFR-002 honestly says "no data" and the open question Q-002 names it. Before, the gate failed it, which pushed the author to invent a number to pass. After, the gate reports it as `unverified` (exit code 2): the unknown is visible, nothing is invented, and a human supplies the value.

## Missed classes and the planned fix

| Mutation | Why B1 misses it | Planned change |
| --- | --- | --- |
| M07 | nothing requires an acceptance criterion for an alternative or error path | `Path` column in acceptance criteria (happy, alternative, error), at least one non-happy path per must story |
| M08 | an empty `Stories` cell is not checked against a goal or a story | `GOAL-NNN` and the `analysis.req-orphan` check |
| M09 | functional requirements are not scanned for quality thresholds | flag a number with a time, rate or percentage unit in a functional requirement and point to the NFR table |

## Limitations

- One reference project in one language (Polish); English wording of the same defects is covered by unit tests, not by this check.
- Operators are hand-written; they cover defect classes we already know. The score cannot rise above what is seeded.
- Only gate B1 (deterministic checks). Gate B2 (model review) and B3 (glossary and rules) are not measured here.
- `unverified` counts as detected. A reviewer who ignores exit code 2 would still miss M12-type defects.
