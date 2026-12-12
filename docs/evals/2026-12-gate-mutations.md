# Gate check by seeded defects (gate B1, analysis checks)

**Seeded-defect check, deterministic, no model.** A clean reference project is copied once per mutation operator; each copy gets exactly one known defect and the deterministic analysis checks run on it. The score says how many of these defect classes gate B1 catches. It is a lower bound of gate quality, not proof that an analysis is complete: a gate can catch every seeded class and still miss a defect nobody seeded.

## Method

| Item | Value |
| --- | --- |
| Module | `core/zavisha_core/eval/gate_mutations.py`; it runs the analysis checks of the artifacts and the knowledge checks of the object lifecycle (`domain.md#states`), the scope exclusions (`product.md#not-the-product`) and the link from goals to problems (`knowledge.goal-problem`) |
| Command | `PYTHONPATH=core uv run python -m zavisha_core.eval.gate_mutations --templates plugins/analyst/templates` |
| Reference project | a product goal and exclusion, a glossary term with its lifecycle, a problem frame, user stories and a requirements specification for a meeting-room booking example (Polish, `lang: pl`), built from the analyst templates with `create_artifact`, plus the cited source `sources/S-001/S-001.md` (pages 1-3), a research round (one interview transcript `INT-001` with a relation and a conclusion far apart, and `S-001`) `sources/manifest.yml`, the assumptions register with one default assumption (`A-001`) and a gap list `gaps/pass-1.md` (four gaps: the three open questions and `A-001`, one interview session); synthetic data only |
| Mutations | 27 operators, M01-M27, one defect each (list below) |
| Detected | the mutated copy has a `failed`, `unverified` or `error` result that the clean project does not have (messages compared without file locations) |
| Alarm on clean input | any result other than `passed` on the clean project |
| Test | `tests/test_gate_mutations.py` keeps the reference clean and the known classes caught |

## Results

Four stages: 0.3.0; after the change to non-functional requirements (honest unknowns, `Applies to`, `Verification`, category); after acceptance-criterion paths and business goals; after the threshold hint for functional requirements. M16-M18 test checks added in the third stage and M19-M27 checks added later (object lifecycle, scope exclusions, problem frame, research synthesis, gap list), so they have no earlier result.

| Mutation | Defect | 0.3.0 | NFR change | Paths and goals | Threshold hint | Caught by (last stage) |
| --- | --- | --- | --- | --- | --- | --- |
| M01 | unmeasurable adjective in a requirement | yes | yes | yes | yes | b1.forbidden-term |
| M02 | requirement without a source | yes | yes | yes | yes | analysis.source |
| M03 | requirement cites a story that does not exist | yes | yes | yes | yes | analysis.req-stories |
| M04 | priority outside MoSCoW | yes | yes | yes | yes | analysis.priority |
| M05 | story role not defined in the domain | yes | yes | yes | yes | analysis.story-role |
| M06 | acceptance criterion without an outcome (Then) | yes | yes | yes | yes | analysis.criterion-gwt |
| M07 | negative path removed (happy path only) | no | no | yes | yes | analysis.story-negative |
| M08 | functional requirement with no story (orphan) | no | no | yes | yes | analysis.req-orphan |
| M09 | quality threshold in a functional requirement | no | no | no | yes | analysis.req-threshold |
| M10 | NFR measure without a unit | no | yes | yes | yes | analysis.nfr-measurable |
| M11 | NFR measure is only a source reference | no | yes | yes | yes | analysis.nfr-measurable |
| M12 | NFR 'no data' without an open question | no | yes | yes | yes | analysis.nodata-question |
| M13 | NFR applies to a requirement that does not exist | no | yes | yes | yes | analysis.nfr-applies |
| M14 | NFR verification method unknown | no | yes | yes | yes | analysis.nfr-verification |
| M15 | NFR category outside the quality model | no | yes | yes | yes | analysis.nfr-category |
| M16 | story cites a goal that does not exist | - | - | yes | yes | analysis.story-goal |
| M17 | acceptance criterion path outside the vocabulary | - | - | yes | yes | analysis.criterion-path, analysis.story-negative |
| M18 | requirement cites a goal that does not exist | - | - | yes | yes | analysis.req-goal |
| M19 | object state with no exit (dead end) | - | - | - | - | domain.state-exit |
| M20 | lifecycle object not in the glossary | - | - | - | - | domain.state-reachable, domain.state-term |
| M21 | scope exclusion without a source | - | - | - | - | knowledge.exclusion-source |
| M22 | problem without evidence | - | - | - | - | analysis.problem-evidence |
| M23 | goal cites a problem that does not exist | - | - | - | - | knowledge.goal-problem |
| M24 | theme breadth overstates its evidence | - | - | - | - | analysis.theme-breadth |
| M25 | theme backed by an analyst's conclusion | - | - | - | - | analysis.theme-not-conclusion |
| M26 | a default assumption left off the gap list | - | - | - | - | analysis.gap-coverage |
| M27 | a gap closed by an assumption | - | - | - | - | analysis.gap-closed |
| | **Detected** | **6 of 15** | **12 of 15** | **17 of 18** | **18 of 18** | |

With the lifecycle, exclusion, problem and research-theme and gap checks (M19-M27) the run detects **27 of 27**.

In 0.3.0, `nfr-measurable` passed any measure containing a digit, so "95" and "S-001#page-3" counted as thresholds (M10, M11). The NFR table had no `Applies to` or `Verification` column, so M13 and M14 had nothing to check. Nothing required a negative path (M07), and a requirement with an empty `Stories` cell passed when it had a source (M08).

### Alarms on the clean reference

| Stage | Check | Status | Message |
| --- | --- | --- | --- |
| 0.3.0 | analysis.nfr-measurable | failed | NFR-002: state a measurable threshold in Measure |
| NFR change and later | analysis.nodata-question | unverified | NFR-002: threshold unknown, open question Q-002; a human provides the value |
| Problem frame added | analysis.problem-cost | unverified | PROB-001: cost unknown, an open question asks for it; a human supplies it |

NFR-002 honestly says "no data" and the open question Q-002 names it. In 0.3.0 the gate failed it, which pushed the author to invent a number to pass. Now the gate reports it as `unverified` (exit code 2): the unknown is visible, nothing is invented, and a human supplies the value.

## Missed classes

None of the 27 seeded classes is missed. That is a statement about these operators only: see the limitations. `analysis.req-threshold` is a hint (`unverified`), so it also fires on a functional requirement that legitimately holds a time limit; a human decides.

## Limitations

- One reference project in one language (Polish); English wording of the same defects is covered by unit tests, not by this check.
- Operators are hand-written; they cover defect classes we already know. The score cannot rise above what is seeded, and checks added together with their operators (M16-M27) are caught by construction.
- Only gate B1 (deterministic checks). Gate B2 (model review) and B3 (glossary and rules) are not measured here.
- `unverified` counts as detected. A reviewer who ignores exit code 2 would still miss M07-, M09- and M12-type defects (M07 and M12 when an open question is present).
- `knowledge.goal-unused` and the other knowledge-lint checks (duplicate IDs, dead references, review dates) are not part of this score; only the lifecycle, exclusion and goal-problem (`knowledge.goal-problem`) checks are. Of the research checks only `analysis.theme-breadth` and `analysis.theme-not-conclusion` are scored; `analysis.source-kind`, `analysis.source-duplicate` and `analysis.theme-evidence` are covered by unit tests only. Of the gap checks only `analysis.gap-coverage` (M26) and `analysis.gap-closed` (M27) are scored, each caught by that check alone; `analysis.gap-from`, `analysis.gap-owner` and `analysis.session-gaps` pass on the reference and are covered by unit tests only. `analysis.gap-closed` is skipped on the reference (no gap is closed in the first pass); M27 closes a gap in pass 1 with an assumption as its evidence.
- M20 is caught twice: an object outside the glossary also counts as a second object with no initial transition.
