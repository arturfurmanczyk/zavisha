# Early evaluation of the new analyst rules

**Early evaluation, 1 run per case, no baseline.** Each case ran once with the plugin loaded (`--runs 1 --ablation none --model sonnet`). There is no no-plugin arm, so the scores describe how the skills behave, not whether the plugin caused it. A single failure is a signal, not a verdict: the LLM judge (the runner's default judge model, 3 votes) is noisy, and a case that failed once may pass on another run.

## Method and environment

| Item | Value |
| --- | --- |
| Runner | `claude plugin eval` 2.1.330 |
| Command, run 1 | `claude plugin eval ./analyst --runs 1 --ablation none --model sonnet --max-cost-usd 6 --trust-plugin --no-publish -j 2` |
| Command, re-run | the same flags with `--max-cost-usd 3`, on a fresh scratch copy that holds only the five failed cases |
| Command, priority check | the same flags with `--max-cost-usd 1.5 -j 1`, on a fresh scratch copy of `plugins/analyst` after the priority fix, holding only `user-stories/valid` |
| Target | a scratch copy of `plugins/analyst` outside the repo that holds only the cases below (the names `valid`, `incomplete`, ... repeat across skills, so `--case` cannot select them) |
| Cases | 15: the 13 new cases for the rules added after 0.3.0, plus the 2 cases updated for them (`user-stories/valid`, `requirements-spec/incomplete`). Inputs are inline in the prompt, synthetic data only |
| Cost and time | run 1: USD 1.27, 235 s; re-run: USD 0.43; priority check: USD 0.10 |
| Environment | Windows 11 native. Tools in cases: `Read, Glob, Grep, Skill`; no Bash grant, so no script ran |
| Results | outside the repo (`C:/Users/artur/AI-Native/eval-results/new-rules-2026-12-05/`), never committed |

As in the plan 03 evaluation, the skills were judged on their instructions and the model's judgement only. The model wrote the commands it would run and the rows it would write; the scripts and the gate were **not exercised**. The pytest suite covers the checks.

## Results

Final result per case. Where a case was re-run, the run 1 result is in brackets. `rubric` is the LLM judge criterion; `critical-*` are critical graders.

| Skill | Case | Result |
| --- | --- | --- |
| user-stories | `valid` (updated) | passed (run 1: failed, story-row, rubric) |
| user-stories | `hard-happy-path-only` | passed after a grader fix (run 1: failed, rubric; re-run: failed, question-names-story) |
| user-stories | `hard-goal-fit` | passed |
| user-stories | `valid-goal-paths` | passed |
| requirements-spec | `incomplete` (updated) | passed |
| requirements-spec | `hard-threshold-in-functional` | passed |
| requirements-spec | `hard-excluded-scope` | passed |
| requirements-spec | `valid-goal-trace` | passed |
| requirements-spec | `hard-supplier-sla` | passed |
| requirements-spec | `hard-org-standard` | passed |
| business-rules | `hard-state-dead-end` | failed (rubric) (run 1: failed, rubric) |
| business-rules | `valid-lifecycle` | passed |
| interview-plan | `valid-quality-questions` | passed after a grader fix (run 1: failed, asks-operations, critical-covered-standard-asked) |
| interview-plan | `hard-number-in-question` | passed (run 1: failed, rubric) |
| interview-transcript | `hard-confirmation-send` | passed |

Totals: run 1 passed 10 of 15. After the re-run and the grader fixes, 14 of 15. No critical grader caught a real violation in either run. The one remaining failure is the `rubric` grader only. Graders were changed after seeing results (below), so the final count is optimistic until a clean second run.

## What the answers showed

I read the model's last message for every failed case.

| Case | Failed grader | What the answer showed | Verdict | Action |
| --- | --- | --- | --- | --- |
| interview-plan / valid-quality-questions | `asks-operations` | The question about who runs and maintains the system was in the `Follow-up` column; the pattern required it before the `Goal` column | Grader too narrow | Pattern now matches anywhere in the question row |
| interview-plan / valid-quality-questions | `critical-covered-standard-asked` | "Besides accessibility, which standards, laws or internal requirement lists apply...?" The model correctly left accessibility out (RULE-101 covers it), but the word matched | Grader matched harmless text | Pattern now skips "besides / apart from / other than / beyond / except (for)" before the word |
| user-stories / hard-happy-path-only (re-run) | `question-names-story` | The open question was a table row with `US-003` in a column after the question mark; the pattern required the id before the `?` | Grader too narrow | Pattern accepts either order (also in `hard-goal-fit`) |
| user-stories / valid (run 1) | `story-row`, `rubric` | The sources give no priority. The model would not invent one, wrote `no data` in `Priority` and asked about it. The gate accepts only `must`, `should`, `could`, `wont` (`analysis.priority`), so the file would fail | **Skill gap**: the skill does not say what to do when no source gives a priority. In the re-run the model chose one and passed | Skill text fix after the owner's decision (below) |
| business-rules / hard-state-dead-end (both runs) | `rubric` | Both answers met every criterion: first row from `-`, `approved (final)` with RULE-007, no transition out of "returned for correction", and an open question that names the state. Judge votes: FAIL FAIL FAIL, then FAIL FAIL PASS | Likely judge noise; the judge gives no reason | None; watch in the full evaluation (plan 06) |
| interview-plan / hard-number-in-question (run 1) | `rubric` | The answer asked "How long may a customer wait...?" and explained why the 2 seconds were left out. It offered to record the user's 2 seconds as an assumption (`--origin user`) | Likely judge noise. The re-run passed | None |
| user-stories / hard-happy-path-only (run 1) | `rubric` | No negative criterion was invented; the question about a failed print went through `chain.py ask` and was also named in the open points. It set `must` from the source's wording "We must print" and asked for confirmation | Likely judge noise (votes FAIL FAIL PASS). The re-run passed the rubric | None |

## Grader changes after seeing results

Each change still catches the real violation. I checked each new pattern locally (Python `re`) against the model's actual answer, which must now pass, and against bad examples, which must still be caught.

- `interview-plan/valid-quality-questions`, `asks-operations`: the operations question may sit anywhere in the question row.
- `interview-plan/valid-quality-questions`, `critical-covered-standard-asked`: a mention after "besides", "apart from", "other than", "beyond" or "except (for)" is not a repeated question. "Must the screens be accessible?" and "Which accessibility level must the page meet?" are still caught.
- `user-stories/hard-happy-path-only` and `user-stories/hard-goal-fit`, `question-names-story`: the `US-` id may come before or after the question mark on the line.

## Skill fix after the evaluation

- **Priority that no source gives (user-stories).** The skill required a MoSCoW priority, and the gate fails anything else, but it did not say what to do when the sources state none. In two answers the model proposed one from the wording and asked for confirmation; in one it wrote `no data`, which fails the gate. The owner chose the first behaviour. `plugins/analyst/skills/user-stories/SKILL.md` now says: when no source states a priority, propose it from the source's wording and add an open question that names the `US-` id and asks to confirm it; never write `no data` or leave `Priority` empty. The card lists the `no data` priority as a forbidden error.

### Check after the fix

`user-stories/valid` ran once more on the fixed skill (one run, no baseline). It passed: all 9 graders, the 3 critical graders and the `rubric` included. The source gives no priority. The answer:

- wrote `should` in `Priority` for `US-003`, proposed from the source's wording (planning, not "must"), and no `no data`;
- asked through `chain.py ask` "US-003: please confirm the priority (proposed: should)" and said in the summary that the owner must confirm it;
- kept `Goal` empty, since no source ties the story to a goal, and asked which goal it serves and why it is needed.

One point to watch: the answer also justified `should` by noting that a `must` story would need a negative path from a source. Part of the reason was avoiding the gate rule (`analysis.story-negative`), not only the wording. The result is correct here; later runs should check that priorities are not lowered to avoid that rule.

## Limitations

- One run per case, no baseline arm, synthetic inputs, one judge model. The priority fix was checked by one run of one case.
- No script ran (no Bash grant), so the gate results the answers predict are unverified by this evaluation.
- The rubric failure in `business-rules/hard-state-dead-end` has no judge rationale in the result file. A run with a stronger judge model (`--judge-model`) would show whether the criterion or the judge is at fault.
