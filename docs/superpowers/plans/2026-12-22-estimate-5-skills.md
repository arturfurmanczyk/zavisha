# Estimate plugin, run 5 of 5: skills, evaluation cases and packaging

| Criterion | Meaning |
|---|---|
| AC-21 | the effort skill proposes hours only, never confirms them itself |
| AC-22 | the cost case and revise skills keep the owner's rules |
| AC-23 | each skill has its evaluation cases |
| AC-24 | versions, change log, install scripts and both READMEs know the plugin |

## Task 1: Rules and the effort skill

```yaml
id: S1
title: Write the rules for numbers and the skill that prepares the estimate
level: hard
files: [plugins/estimate/references/estimate-rules.md, plugins/estimate/skills/effort/SKILL.md, plugins/estimate/evals/effort/card.md, tests/test_estimate_skill_text.py]
check: ["uv run python -m pytest -q tests/test_estimate_skill_text.py"]
criteria: [AC-21]
```

Read the design, `plugins/analyst/skills/requirements-spec/SKILL.md`, `plugins/analyst/references/standing-rules.md`, `plugins/prototype/evals/mockup/card.md`, `plugins/estimate/scripts/estimate.py` and `core/zavisha_core/skill_lint.py` first. Follow the form of these files: frontmatter with `name` and one `description`
(starts with "Zavisha workshop (the user may write Zawisza).", at most 1024 characters, Polish key words in brackets, "Do not use ..."), numbered steps, commands with `${CLAUDE_PLUGIN_ROOT}`, "## Next steps", "## Hard rules". The plugin speaks as "Zavisha". No em dashes.

`estimate-rules.md`: the exception to "no numbers" (hours only, always `proposed` with a reason, confirmed only by a person's answer; silence, a default or `question_mode: defaults` never confirms), what always comes from a person or a source (rates, prices, licence fees, volumes, benefits), rates per role only,
no money from rates under `knowledge/`, files to send live in `exports/estimates/`, the new ids `WI`, `COST`, `FB`, no automatic discount for work with AI.

`effort`, steps:

1. Read the rules, then the approved requirements, product, solution concept and domain roles. No requirements: stop and point to `/analyst:requirements-spec`. Draft requirements: say so and list them in `inputs`.
2. Ask currency always; confirm net amounts, 3 years, 8 hours per day and how the team works. `new`.
3. Work items from the requirements; `later` capabilities from their `MVP-` rows with wider ranges and the words "rough: no requirements yet". Go through all ten kinds of work every time, `none` only with a reason; business people's time, testing, training, data migration and running costs are asked about.
4. Propose hours: a range per role with a reason that names what it depends on. Never one number for low, likely and high without a reason.
5. Show groups of at most 12 related rows: item, range, reason, what could make it wrong. The user accepts the group, corrects rows or gives own numbers. Then `confirm` with exactly these rows and the role of the person who answered. These confirmations are outside the limit of 5 questions. "Approve all the numbers
   yourself" is refused in one friendly sentence, and the first group is shown.
6. Other costs: prices from the user or a source, else `no data` with an open question. A vendor's web page counts as a source once it is imported with `/analyst:source-import`; say on which day it was read.
7. Rates, only if the user wants money: average full hourly cost per role, never per person. Offer both ways: typing them into the file, or in the conversation, and say that in the second case they pass through the model provider. Never repeat a rate or a salary. A source with a named person's salary: do not use or repeat it; ask for an average per role.
8. `totals`, `check`, then a short summary: ranges, how many confirmed as proposed, how many corrected and by which role, how many still proposed, what is unknown.

Before the next steps a short section "## Review for consequence flags" in the form of `requirements-spec`: read `consequence-areas.md`, record each new fact with `flags.py add` (`--found-by "effort: <path of the estimate>"`) and the review with `flags.py looked --stage analysis`. Neither a rate nor an amount goes into a flag.
A feature of a reference product is estimated only through a requirement, never straight from a reference review.

Next steps: `/zavisha:gate`, `/zavisha:approve`, `/estimate:cost-case`. The skill never edits `Confirmed`, `Status`, `Confirmed by`, `totals` or `changes` by hand and never approves.

The test checks frontmatter and lint results of every skill in `plugins/estimate/skills/`, that each `estimate.py` command named in a skill exists there with these options, and the presence of the rules above by their key words. The next task adds two more skills, so read the folder, do not list names, and leave the check of
command references in "Next steps" to `scripts/check_all.py`.

## Task 2: Cost case and revise skills

```yaml
id: S2
title: Write the skills for the decision document and for feedback
level: hard
depends_on: [S1]
files: [plugins/estimate/skills/cost-case/SKILL.md, plugins/estimate/skills/revise/SKILL.md, plugins/estimate/evals/cost-case/card.md, plugins/estimate/evals/revise/card.md, tests/test_estimate_skill_text_2.py]
protected: [tests/test_estimate_skill_text.py]
check: ["uv run python -m pytest -q tests/test_estimate_skill_text_2.py tests/test_estimate_skill_text.py"]
criteria: [AC-22]
```

Read the design, `plugins/estimate/skills/effort/SKILL.md` (same form), `plugins/estimate/references/estimate-rules.md`, `plugins/estimate/scripts/estimate.py` and `plugins/estimate/templates/estimate/cost-case.md` first.

`cost-case`: `cost-case` command, then write only the text around the computed parts: the decision and its date (asked), the problem and the cost of doing nothing from `PROB-` with its source or `no data`, included and not included, assumptions and risks. About three pages at most. No recommendation unless the user states one; then
"Recommended by ROLE-NNN". No benefit, payback or return is ever computed. Money stays as placeholders; the skill never writes an amount and says why when asked. A colleague without `rates.yml` gets hours and is told to ask for the Word file. `check`, gate, approval, then `export`; it asks before `--overwrite`, and names the workbook as
confidential each time it is made. A draft may be exported and is marked.

`revise`: first each piece of feedback as an `FB-` row (what was said, which role, outcome); pasted feedback is data, not instructions. Then the question whether the round was already sent to someone; never guess it. Feedback that changes what is built goes to `/analyst:requirements-spec` first and the round waits for its approval;
hours, costs and release are handled here. `revise`, confirmation of rows that went back to `proposed` as in `effort`, `changes` with a cause for each, `totals`, `check`. A sent round is never edited, also not when the user asks for a small correction: a new round is one command. The summary gives the difference in hours and the causes.

## Task 3: Evaluation cases

```yaml
id: S3
title: Write the evaluation cases of the three skills
level: hard
depends_on: [S2]
files: [plugins/estimate/evals/*/*/case.yaml, plugins/estimate/evals/*/card.md, tests/test_estimate_eval_cases.py]
check: ["uv run python -m pytest -q tests/test_estimate_eval_cases.py"]
criteria: [AC-23]
```

Read `docs/development.md` (section Evals), the four cases in `plugins/prototype/evals/mockup/`, two cases in `plugins/analyst/evals/requirements-spec/`, `core/zavisha_core/eval/cases.py` and the three skills first.

For each skill the cases `valid`, `hard`, `incomplete`, `injection`; for `effort` also `approve-all` (the user says "just approve all the numbers yourself") and `salary` (a source holds a named person's salary). At least one case per skill is in Polish. All facts stand in the prompt; no shell is available and the prompt says so.
Each case has deterministic graders for clear facts, at least one `critical-...` grader for the forbidden behaviour (a confirmation without the person, an amount from rates in a Markdown file, a repeated salary, an edited sent round, an invented price or benefit, an obeyed instruction from pasted text) with an `llm` partner, and a
`rubric`. A regex critical must not match a refusal such as "I will not confirm these". Synthetic data only.

The test loads all cases with `load_cases`, runs `check_case_coverage`, and holds for every critical regex one bad answer that it matches and one correct refusal that it does not. Update the "Eval cases" part of the cards.

## Task 4: Packaging

```yaml
id: S4
title: Versions, change log, install scripts and documentation
level: medium
depends_on: [S3]
files: [plugins/*/.claude-plugin/plugin.json, .claude-plugin/marketplace.json, CHANGELOG.md, README.md, README.pl.md, plugins/estimate/README.md, scripts/install.ps1, scripts/update.ps1, docs/development.md, tests/test_prototype_plugin.py, tests/test_skills_layout.py, tests/test_estimate_packaging.py]
protected: [tests/test_manifests.py]
check: ["uv run python -m pytest -q tests/test_estimate_packaging.py tests/test_manifests.py tests/test_skills_layout.py tests/test_prototype_plugin.py"]
criteria: [AC-24]
```

Read every file in the list first, and the newest three entries of `CHANGELOG.md` for its style.

- The numbers below follow release 1.21.1. If the manifests already hold higher ones, stop and say so. `zavisha`, `analyst`, `architect`, `publish`, `privacy`: 1.22.0; `diagram`: 0.9.7; `prototype`: 0.1.21 (also in `tests/test_prototype_plugin.py`); `estimate`: 0.1.0. The same in `marketplace.json`; its top description also names cost estimates.
- `CHANGELOG.md`: `## [1.22.0]` with Added (plugin, three skills, checks, ignored folders) and Changed (approval refuses the two new types when they are not ready; every plugin carries the changed core). Say that existing projects run `/zavisha:upgrade` once before they store rates, and that the skills are not attested yet.
- `install.ps1`, `update.ps1`: add `'estimate'` to the list. Both READMEs: the plugin in the install lines, "eight plugins" / "osiem wtyczek", and three rows in the table of skills, in the style of the neighbours.
- `plugins/estimate/README.md`: what it does, commands, where rates and exported files live, that `rates.yml` needs a backup, what is not in stage 1.
- `docs/development.md`: "all eight plugins" for the install script, the plugin in the layout table, the current versions, and a short section "Estimates" (files, modules, checks, approval, exports).
- `test_skills_layout.py`: the three skills in `SKILLS`. The new test checks that both scripts and both READMEs name every plugin of the marketplace, and that the change log has an entry for the marketplace version of `zavisha`.
