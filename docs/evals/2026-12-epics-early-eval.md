# Epics early evaluation

**Early evaluation, 1 run per case, no baseline.** Each case ran once with the plugin loaded (`--runs 1 --ablation none --model sonnet`). There is no no-plugin arm, so the scores say how the skill behaves, not whether the plugin caused it. Treat a single failure as a signal, not a verdict: the LLM judge (3 votes) is noisy.

## Method and environment

| Item | Value |
| --- | --- |
| Runner | `claude plugin eval` 2.1.337 |
| Command, run 1 | `claude plugin eval ./analyst --runs 1 --ablation none --model sonnet --max-cost-usd 1.5 --trust-plugin --no-publish -j 2` |
| Command, re-run | the same flags with `--judge-model sonnet --max-cost-usd 0.6 -j 1`, on a scratch copy that holds only `user-stories/epics-not-by-sprint` |
| Target | a scratch copy of `plugins/analyst` outside the repo that holds only the four epic cases (case names repeat across skills, so `--case` cannot select them) |
| Cases | `user-stories` x `epics-two-goals`, `flat-one-goal`, `epics-not-by-sprint`, `epics-reuse-existing` |
| Environment | Windows 11 native; WSL2 not used. Tools in cases: `Read, Glob, Grep, Skill` (no Bash) |
| Cost and time | run 1: USD 0.32, 68 s; re-run: USD 0.09 |
| Results | Outside the repo, never committed |

The model wrote the commands it would run and the rows it would write; `analyst_check.py`, `stories.py` and the gate were **not exercised**. The pytest suite covers the epic checks.

## Results

| Case | Result |
| --- | --- |
| `epics-two-goals` | passed (7 of 7 graders) |
| `flat-one-goal` | passed (4 of 4): no epic proposed for one goal and one process |
| `epics-reuse-existing` | passed (4 of 4): the story cites the existing EP-002, no new epic row |
| `epics-not-by-sprint` | passed on re-run (run 1: regex graders 4 of 4, `rubric` 0 of 3 with the default judge Haiku) |

## The `epics-not-by-sprint` rubric failure

The answer in run 1 met every point of the criterion. It proposed EP-001 Dispatch (GOAL-001) and EP-002 Returns handling (GOAL-003). It said it did not use the "Sprint 3 / backend / frontend" split of S-005 because that is planning, not a business capability. It wrote no story for an endpoint, a table or a screen. The judge gave no rationale. The re-run with `--judge-model sonnet` passed with 3 of 3 votes. Likely judge noise; the criterion and the skill text were not changed.

## Observation (not a failure)

In run 1 the model wrote `must (proposed)` in the `Priority` cells of epics and stories. The gate accepts only the four MoSCoW values (`analysis.priority`), so that file would fail the check until the suffix is removed. The skill already says to write only the four values and to raise an open question for confirmation, and the re-run wrote plain `must`. No grader checks the exact priority cell in `epics-not-by-sprint`; `epics-two-goals` does, and passed.
