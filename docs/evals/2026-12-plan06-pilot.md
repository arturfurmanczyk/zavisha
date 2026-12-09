# Plan 06 pilot: analyst:user-stories (live, paid)

**Pilot of the eval engine on one skill before the full series.** It measures cost, time, judge agreement and fidelity of the queue executor (Message Batches with emulated tools) against the native runner (`claude plugin eval`). Synthetic cases only. Result: the engine works and is cheap, but fidelity is 57% (below the 80% bar) and the without arm is not a real control, so the full series waits for the fixes listed below.

## Method

| Item | Value |
| --- | --- |
| Series | 1 skill, 7 cases (hard x3, valid x2, incomplete, injection), 3 runs x {with, without} = 42 queue runs |
| Evaluated version | commit `175e8c3`, skill digest `3fbaf4a1bdaf` (recorded at `plan`) |
| Executor | `claude-sonnet-5-5`, Message Batches (half price) |
| Judges | `claude-batch` (`claude-haiku-5-5`, 3 votes, primary); `ollama` (`gemma4:12b`, sample 20); Codex not run (not installed) |
| Fidelity | `native --plugin analyst --cases user-stories/<7 cases>`, 1 with-run per case, judged by the runner (haiku) |
| Owner consent | 8 USD cumulative cap (run 5, grade 6, native 8) |

## Results

| Measure | Value |
| --- | --- |
| Queue runs | 42 done, 0 errors, 149 requests |
| Pass with / without | 90% / 90% (delta +0 pp) |
| Critical failures | 0 |
| Flaky cases | hard-happy-path-only, valid |
| Judge agreement | claude-batch vs ollama: 20 of 20 common grades agree |
| Fidelity | 4 of 7 (57%) |
| Cost | 1.45 USD: executor batch 1.00, native 0.43, judge claude-batch 0.02, ollama 0 |

Estimate at `plan` was 2.52 USD for the executor (3 turns per run assumed); real runs averaged fewer turns.

## Fidelity differences

| Case | Native | Queue | Cause |
| --- | --- | --- | --- |
| hard | failed | passed | case defect: regex `disc-row` wants a table row; the native answer gave DISC-002 as a bullet, behaviour correct, rubric passed in both |
| hard-happy-path-only | passed | failed (2 of 3) | case defect: `story-row-must` does not match `ROLE-002 (Picker)`; behaviour correct in all runs |
| valid-goal-paths | failed | passed | judge difference and noise: the runner's haiku rubric split FAIL/PASS/FAIL without stored reasons; claude-batch passed 3 of 3 on the same structure |

The environment difference (real plugin and system prompt, 3 turns, against the emulated sandbox, 2 turns) explains style, not verdicts.

## Findings that block the full series

1. **The without arm is not a control.** The Skill tool is refused, but the plugin folder stays readable in the sandbox, and all 21 without-runs read `SKILL.md` with Glob and Read. The delta of +0 pp says nothing about the skill.
2. **Brittle case regexes** (`disc-row`, `story-row-must`) fail correct answers.
3. **Native fidelity with one run** cannot tell noise from a real difference, and native judge reasons are not stored.
4. **Report wording:** "Plugins ready for 1.0.0" is judged only from the skills in the series (`report.py`), so a partial series names a plugin with 11 skills with cases as ready.

## Codex

Not run: Codex is not installed on the owner's machine. The Plus-plan capacity estimate for about 800 grades and the live step of Task 5a stay open; until then the full series uses claude-batch as the primary judge and ollama as the second opinion on a sample.

## Recommendation

Fix 1, 2 and 4 in code and cases (no cost), run native with 3 runs per case or re-judge native answers with claude-batch (3), then repeat this pilot (about 1.5 USD, new consent) before the full series.

## Repeat pilot (after the fixes)

Fixes `e4f0c04..3c417b6`: the without arm sees no plugin files; the `disc-row` and `story-row-must` graders accept the correct phrasings and reject answers that pick a side; native answers are judged again by the primary judge and native runs 3 times per case; plugin readiness needs every skill with cases in the series. New series at commit `3c417b6`, cap 3 USD.

| Measure | Value |
| --- | --- |
| Queue runs | 42 done, 0 errors, 119 requests |
| Native runs | 21 (7 cases x 3) |
| Pass with / without | 100% / 14% (delta +86 pp) |
| Critical failures | 0 |
| Flaky cases | none |
| Judge agreement | claude-batch vs ollama: 19 common grades, 95% agree (1 ollama error); claude-batch vs the runner's haiku on native answers: 21 grades, 86% agree |
| Fidelity | 7 of 7 (100%), both sides judged by claude-batch |
| Cost | 1.94 USD: executor batch 0.59, native 1.32, judge claude-batch 0.03, ollama 0 |

Cost per run at pilot prices: queue about 0.014 USD, native about 0.063 USD, judge about 0.0005 USD per item. The `plan` estimate (3 turns x 0.02 USD) is about 4 times the real queue cost; it stays the cap basis because it is conservative.
