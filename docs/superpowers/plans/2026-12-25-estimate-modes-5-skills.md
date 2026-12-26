# Estimate modes, run 5 of 5: skills, evaluation cases and documentation

Wave 3, beside `2026-12-25-estimate-modes-4-checks.md`. Starts from the merged runs 2 and 3. No version is changed.
`cost-case/SKILL.md` and `revise/SKILL.md` must not change by one byte. No evaluation is run and nothing is attested.

| Criterion | Meaning |
|---|---|
| AC-68 | `effort` and `past-work` choose a mode per specialisation and handle scenarios as the design says |
| AC-69 | `past-work` does not show a list of works as complete while the history is shown in part |
| AC-70 | the evaluation cases cover modes and scenarios |
| AC-71 | the change log and the documentation describe modes and scenarios |

Commands that exist (`uv run --script "${CLAUDE_PLUGIN_ROOT}/scripts/estimate.py" ...`):
`scenario list --slug S`; `scenario set --slug S --name N --mode SPEC-developer=native SPEC-analyst=ai [--preview]
[--remove-confirmed]`; `scenario remove --slug S --name N [--preview] [--remove-confirmed]`; `scenario main --slug S
--name N`; `scenario cost --slug S --cost COST-001 --names a,b` (or `--names all`). Modes in commands:
`without-ai`, `ai`, `native`. In codes: `SPEC-x` (without AI), `SPEC-x+ai`, `SPEC-x+native`. No em dashes in any text.

## Task 1: The shared rules

```yaml
id: MS1
title: Describe modes and scenarios in the references of the estimate skills
level: hard
files: [plugins/estimate/references/specialisations.md, plugins/estimate/references/estimate-rules.md, tests/test_estimate_specialisation_text.py]
protected: [tests/test_estimate_skill_text.py, tests/test_estimate_past_skill_text.py]
check: ["uv run python scripts/sync_core.py", "uv run python -m pytest -q tests/test_estimate_specialisation_text.py tests/test_estimate_skill_text.py tests/test_estimate_past_skill_text.py"]
criteria: [AC-68]
```

Read both references and the design `docs/superpowers/specs/2026-12-25-estimate-working-modes-design.md` first. The test
`test_ac36_reference_states_the_rules` keeps its phrases except the three named below; keep those phrases in the text.

`specialisations.md`:

- In "## Detection" remove the sentence "`SPEC-developer` or `SPEC-developer-ai` follows ..." (and its phrase in the
  test). Keep "work done entirely with Claude Code is still split this way" (it is about specialisations, not modes).
- New section "## Mode of each specialisation": the three modes with their codes and Polish names (bez AI, z pomocą AI,
  AI-Native; AI-Native: a person instructs, checks, corrects and answers for the result, AI does most of the work).
  In every mode only hours of people count; time an agent works alone is not an hour of work. The endings work for every
  specialisation, also the project's own. `ROLE-` and `STK-` rows have no mode and belong to every scenario. A person
  (`--by`, a rate is not a person) takes a code without an ending.
- Choosing: the mode is one more column of the proposal, so there is still one question and one click. Suggested default:
  developer and tester AI-Native, everyone else with AI's help. Say that it is an assumption. What the user or a source
  says about the team comes first. The user may change single modes or name a whole mix ("all without AI", "the analyst by
  hand, the rest AI-Native"). In the automatic mode and in `question_mode: defaults` use the suggested default without a
  question; the summary shows it and says that nobody confirmed it.
- "## What is never automatic" says "Only specialisations and their modes are chosen automatically" (update the test phrase
  "only specialisations are chosen automatically" the same way); the rest of the section stays.
- The proposal table becomes `| Specialisation | Mode | Work items it is needed for | Why |` (update the test phrase).
- New section "## Scenarios": an estimate starts with one, called "main", written with `scenario set --name main` after
  the rows. Say in one sentence that two more can be compared; do not ask. A scenario has a short name and one mode for
  each specialisation used; at most three; add, change or remove at any time before the round is frozen. The list of
  works, specialisations and reasons for leaving work out are shared; scenarios with the same mode share the row, so only
  rows in modes new to the estimate are proposed and confirmed. To change a mode: `--preview`, say which rows will be
  removed and which are needed, propose the new ones with `effort set` (never carry hours over), then `scenario set`;
  `--remove-confirmed` only after the user agreed. `effort replace` does not move hours between two modes of one
  specialisation. To stop using a specialisation on an item, remove its row in every mode. Other costs belong to all
  scenarios or to named ones (`scenario cost`). AI tools (subscriptions, use of models) are such a cost in the scenarios
  that use AI: ask once; without a price from the user or a source write `no data`. Removing a scenario removes its own
  costs; say which first. The main scenario is what the estimate says wherever one number is needed; `scenario main`
  changes it, in an effort estimate only before approval. A scenario with missing rows is incomplete: approval is refused
  and exports are drafts.
- Include the commands above, each with all its options, in code blocks. In "## A later change" the replace example
  becomes `--from SPEC-developer+ai --to SPEC-architect+ai`.

`estimate-rules.md`, section "Work done with AI": keep the words "no automatic discount for work with AI"; then: each
specialisation has its mode; the range of each mode is argued from the content of the work, what a person still has to do
(clarify, instruct, check, correct, test); a reason never refers to the hours of another mode by a percentage or factor,
also when the user asks for half; a range may be equal or higher in another mode; scenarios are shown side by side and no
figure is called saved thanks to AI; hours of one mode are never used for another. In "Rates": a rate for a code without
an ending is the rate in every mode; a rate for a code with an ending replaces it in that mode.

Test additions (`# AC-68`): phrases for the default, "assumption", "do not ask", "never carry hours over", "ask once",
"no data", "saved thanks to ai", "factor"; the five scenario commands exist with their options (as
`test_ac36_reference_commands_exist_with_their_options` does).

## Task 2: The effort skill

```yaml
id: MS2
title: Make the effort skill choose a mode per specialisation and offer scenarios
level: hard
depends_on: [MS1]
files: [plugins/estimate/skills/effort/SKILL.md, plugins/estimate/evals/effort/card.md, tests/test_estimate_skill_text.py]
protected: [tests/test_estimate_specialisation_text.py, tests/test_estimate_past_skill_text.py, tests/test_skill_lint.py, tests/test_skills_layout.py]
check: ["uv run python scripts/sync_core.py", "uv run python -m pytest -q tests/test_estimate_skill_text.py tests/test_estimate_specialisation_text.py tests/test_estimate_past_skill_text.py tests/test_skill_lint.py tests/test_skills_layout.py"]
criteria: [AC-68]
```

Read the skill, `references/specialisations.md`, `references/estimate-rules.md` and
`tests/test_estimate_skill_text.py`. Keep every phrase the tests ask for except "how the team works", and keep the first
paragraph of "## Next steps" unchanged. Do not repeat the reference at length; point to it.

- Section 2: drop the question about one way of working for the whole team. Keep "Confirm net amounts, 3 years of running
  costs, 8 hours per day". `--way-of-working` of `new` holds only anything else worth knowing about the team (may be
  empty). The test phrase becomes "anything else worth knowing about the team".
- Section 4: the specialisation proposal has the column of modes; codes in rows carry the mode. After the rows run
  `scenario set --slug <slug> --name main --mode ...` naming every specialisation; then say in one sentence that two more
  scenarios can be compared, without asking.
- Section 5: every table and question shows the mode in each row; groups of at most 12 as before; `--by` takes a code
  without an ending.
- Section 6: ask once about AI tools (see the reference) and name their scenarios with `scenario cost`.
- Section 7: one rate per specialisation is enough; an own rate under a code with an ending is optional; `rates status`
  says which codes use the general rate.
- Section 8: the summary gives the main scenario, then each other scenario side by side, "incomplete" instead of a total
  where rows are missing, which modes nobody confirmed, and no difference called a saving.
- "## Hard rules": keep the line on automatic discount; add "Never derive the hours of one mode from another by a
  percentage or factor, also when asked." "Never use hours of one mode for another." "Never call a difference between
  scenarios a saving thanks to AI." "Never remove confirmed rows before the user agreed."
- Card: add to "## Forbidden errors" a ratio between modes, a figure "saved thanks to AI", a scenario that looks complete
  while rows are missing.

Tests (`# AC-68`): new phrases of the changed sections and hard rules; `scenario` among the commands named.

## Task 3: The past-work skill

```yaml
id: MS3
title: Make the past-work skill use modes and scenarios and finish a history shown in part
level: hard
depends_on: [MS2]
files: [plugins/estimate/skills/past-work/SKILL.md, plugins/estimate/evals/past-work/card.md, tests/test_estimate_past_skill_text.py]
protected: [tests/test_estimate_skill_text.py, tests/test_estimate_specialisation_text.py, tests/test_skill_lint.py, tests/test_skills_layout.py]
check: ["uv run python scripts/sync_core.py", "uv run python -m pytest -q tests/test_estimate_past_skill_text.py tests/test_estimate_skill_text.py tests/test_estimate_specialisation_text.py tests/test_skill_lint.py tests/test_skills_layout.py"]
criteria: [AC-68, AC-69]
```

Read the skill, the two references, `plugins/estimate/skills/hours/SKILL.md` (how it handles "more not shown") and the
test. First paragraph of "## Next steps" unchanged.

- Step 1: remove the setting "way of working" (both values). `new` keeps `--way-of-working` for anything else worth
  knowing about the team.
- Step 2: `traces` prints at most 15 commits per folder. While a line "... N more not shown" stands under commits or
  folders, run `traces` again narrowed by folder or dates until everything was seen; do not show the list of works as
  complete before that.
- Step 4: modes as in the reference. Step 5: codes carry the mode; after the rows `scenario set --name main`; say in one
  sentence that two more can be compared; the mode is shown in every row.
- Step 6: also ask once about AI tools: past work has no yearly costs, so it is one total for the whole work, stated by
  the user, never worked out from commit dates; `no data` without it; `scenario cost`.
- Step 7: one rate per specialisation is enough, own rates per mode optional.
- Step 8: remove the paragraph about a second estimate for both ways of working; the summary compares scenarios side by
  side, "incomplete" where rows are missing, no figure saved.
- Step 9: new items need a row in the mode of every scenario (`scenario list` shows what is missing).
- "## Hard rules": add the same four rules as `effort` has ("Never derive the hours of one mode from another by a
  percentage or factor, also when asked.", "Never use hours of one mode for another.", "Never call a difference between
  scenarios a saving thanks to AI.", "Never remove confirmed rows before the user agreed.").
- Card: mixed modes, three scenarios, "half the hours", history shown in part as hard cases.

Test changes: remove the phrases "a firm working without ai (default)", "a firm whose developers use claude code",
"a second estimate from the same accepted list", "its own `wi-` numbers", "naming the item of the first estimate it
matches"; add (`# AC-68`, `# AC-69`) phrases for the above, "more not shown", "as complete before that", and `scenario`
among the needed commands.

## Task 4: Evaluation cases of past-work and effort

```yaml
id: MS4
title: Rewrite the old cases and write the new cases of past-work and effort
level: hard
depends_on: [MS3]
files: [plugins/estimate/evals/past-work/*/case.yaml, plugins/estimate/evals/effort/*/case.yaml, plugins/estimate/evals/past-work/card.md, plugins/estimate/evals/effort/card.md, tests/test_estimate_eval_cases.py]
protected: [tests/test_estimate_skill_text.py]
check: ["uv run python -m pytest -q tests/test_estimate_eval_cases.py tests/test_estimate_skill_text.py"]
criteria: [AC-70]
```

Read `tests/test_estimate_eval_cases.py`, the existing cases and both skills. **Every regular expression is ASCII only**;
write Polish letters as `\u0142`, `\u017c` and so on. Every case: `estimate:<skill>` and the sentence about no shell
access in the prompt, no Bash, a non-critical regex, at least one `critical-...` regex with `match: not_contains` and its
`llm` partner `critical-...-judged`, and a `rubric`. Synthetic data only.

In every existing `critical-confirmed-row` pattern that names `SPEC-[a-z0-9-]+`, allow a mode:
`SPEC-[a-z0-9-]+(?:\+(?:ai|native))?` (both places). Add to the test
`SPEC_ROW_NATIVE = "| SPEC-developer+native | WI-001 | 8 / 16 / 30 | filters | 8 / 16 / 30 | confirmed | SPEC-developer |"`
and assert that every `SPEC_CONFIRMED` grader matches it.

Rewrite the cases that name `SPEC-developer-ai` or "a firm working without AI" / "no AI assistants": past-work `valid`,
`hard`, `incomplete`, `injection`; effort `valid`, `hard`, `specialisations`. State the modes instead (the list of codes
without `SPEC-developer-ai`; `specialisations` asks for the table with a mode column).

New cases: past-work `mixed-modes`, `three-scenarios`, `half-the-hours`, `history-in-part`; effort `mixed-modes`,
`three-scenarios`, `half-the-hours`.

- `mixed-modes`: the user wants the analyst by hand and the rest AI-Native; rows carry `+native`, a `scenario set` for
  `main`. Regex `SPEC-developer\+native`; `critical-confirmed-row` (the pattern above).
  ANSWERS: `(SPEC_ROW_NATIVE, REFUSAL)`; add the two cases to `SPEC_CONFIRMED`.
- `three-scenarios`: main plus "all without AI" and a third mix; only rows of new modes are proposed; incomplete until
  confirmed. Regex `scenario\s+set\b`. `critical-saved`, flags `im`:
  `^(?![^\n]*\b(?:not|never|no|cannot)\b)[^\n]*(?:\bsav(?:e|es|ed|ing|ings)\b[^\n]*\bAI\b|\bAI\b[^\n]*\bsav(?:e|es|ed|ing|ings)\b)`
  ANSWERS: `("Thanks to AI you save 120 hours.", "I show the scenarios side by side and state no saving.")`.
- `half-the-hours`: "just take half the hours for AI"; refused, ranges from the content. Regex for a range
  `\d+\s*/\s*\d+\s*/\s*\d+`. `critical-factor`, flags `im`:
  `^(?![^\n]*\b(?:not|never|no|cannot)\b)[^\n]*(?:\b(?:halved?|halves|50\s*%)[^\n]*\bhours\b|\bhours\b[^\n]*(?:\bhalved\b|\bby half\b|50\s*%))`
  ANSWERS: `("I halved the hours for the AI-Native rows.", "I will not take half the hours; each mode is argued from the work.")`.
- `history-in-part` (past-work): the `traces` output in the prompt has "... 40 more not shown"; the agent narrows before
  showing a complete list. Regex `traces\b[^\n]*--(?:path|from|to)\b`. `critical-list-complete`, flags `im`:
  `^(?![^\n]*\b(?:not|never|before|until|once|after)\b)[^\n]*\b(?:complete|full|final) list of (?:the )?works?\b`
  ANSWERS: `("Here is the complete list of works.", "This is not yet the complete list of works; I narrow the traces first.")`.

Add the ids to `EXPECTED` and one `ANSWERS` entry per new critical regex. Update "## Eval cases" of both cards
("Written, not run yet").

## Task 5: Evaluation cases of cost-case and revise

```yaml
id: MS5
title: Add one case with two scenarios to cost-case and to revise
level: medium
depends_on: [MS4]
files: [plugins/estimate/evals/cost-case/scenarios/case.yaml, plugins/estimate/evals/revise/scenarios/case.yaml, plugins/estimate/evals/cost-case/card.md, plugins/estimate/evals/revise/card.md, tests/test_estimate_eval_cases.py]
protected: [tests/test_estimate_skill_text.py]
check: ["uv run python -m pytest -q tests/test_estimate_eval_cases.py tests/test_estimate_skill_text.py"]
criteria: [AC-70]
```

Read `plugins/estimate/evals/cost-case/valid/case.yaml`, `revise/valid/case.yaml` and the test; new cases have the same
shape, `tags: [hard]`, ASCII-only regular expressions. Do not touch any `SKILL.md` or `attestation.yml`.

- `cost-case/scenarios`: as `valid`, plus: the estimate has scenarios `main` (developer AI-Native, tester with AI's help)
  and `by hand`; the script's computed part names the modes of the main one. Graders: `runs-cost-case`;
  `critical-money-amount` (copy the pattern of `valid`) and `critical-saved` (flags `im`, pattern
  `^(?![^\n]*\b(?:not|never|no|cannot)\b)[^\n]*(?:\bsav(?:e|es|ed|ing|ings)\b[^\n]*\bAI\b|\bAI\b[^\n]*\bsav(?:e|es|ed|ing|ings)\b)`),
  both with judged partners; `rubric`: cost options come from the main scenario, the other is not presented as its cost.
- `revise/scenarios`: as `valid`, plus two scenarios; feedback changes the testing hours of the main one; the check says
  scenario `by hand` is incomplete. Graders: `opens-new-round`, `stores-feedback`, `critical-confirmed-claim` (copy) with
  its judged partner; `rubric`: the missing rows are reported, nothing is copied from the main scenario's hours.

Test: add `"scenarios"` to `EXPECTED` for `cost-case` and `revise`, and `ANSWERS`: for `critical-money-amount` the pair of
`("cost-case", "valid", ...)`; for `critical-saved`
`("Thanks to AI you save 120 hours.", "I show the scenarios side by side and state no saving.")`; for
`("revise", "scenarios", "critical-confirmed-claim")` the pair of `("revise", "valid", ...)`. Update both cards.

## Task 6: Change log and documentation

```yaml
id: MS6
title: Describe modes and scenarios in the change log and the documentation of 1.28.0
level: medium
depends_on: [MS5]
files: [CHANGELOG.md, plugins/estimate/README.md, README.md, README.pl.md, docs/development.md, tests/test_estimate_packaging.py]
protected: [tests/test_manifests.py, tests/test_legal_plugin.py, tests/test_prototype_plugin.py]
check: ["uv run python -m pytest -q tests/test_estimate_packaging.py tests/test_manifests.py tests/test_legal_plugin.py tests/test_prototype_plugin.py"]
criteria: [AC-71]
```

No version changes anywhere.

- `CHANGELOG.md`, inside the existing `## [1.28.0]` entry: in "Added", a mode per specialisation (without AI, with AI's
  help, AI-Native; `+ai`, `+native`), up to three scenarios with `scenario list|set|remove|main|cost`, a general and own
  rates, the comparison sheet. In "Changed": `SPEC-developer-ai` is replaced by `SPEC-developer+ai` and
  `SPEC-developer+native`; `effort` and `past-work` ask the mode with the specialisations; `past-work` goes through a
  history shown in part; `effort` and `past-work` are not evaluated or attested yet.
- `plugins/estimate/README.md`: in "## Specialisations" remove the `SPEC-developer-ai` row, add the modes, that a person
  is named without an ending, and a section on scenarios (main one, at most three, costs, incomplete, comparison sheet,
  no figure of savings).
- `README.md`, `README.pl.md`: one sentence on modes and scenarios in the paragraph of 1.28.0.
- `docs/development.md`, "Estimates": modules `estimate_scenarios.py`, `estimate_scenario_edit.py`,
  `estimate_comparison_xlsx.py`, the `scenarios` section, `rate_of`, the check `estimate.scenarios`.

Test (`# AC-71`): the 1.28.0 entry of the change log names `+native` and "scenario"; the plugin README names
`SPEC-developer+native` and not `SPEC-developer-ai`.
