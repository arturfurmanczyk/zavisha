# Problem frame: problems before goals

Status: approved by the user, 2026-12-10. Approaches, variant A (skill proposes goals) and the
fallback for an approved `product.md` decided by the owner.

## Why

Zavisha's analyst chain starts from a change that is already decided: interviews, glossary, rules,
processes, stories, requirements. Goals (`GOAL-` in `knowledge/product.md#goals`) are the top of the
trace (`GOAL → EP → US → AC → scenario`), but no skill writes them and nothing asks what problem a goal
answers. The course (L1: the analyst belongs in Discovery from the start; L3: goals go wrong because
"stakeholders say what they want, e.g. a CRM, not what they need") treats the problem as the frame of the
whole analysis. This is the open part of package P1 in
`AI-Native/docs/superpowers/specs/2026-12-05-kurs-ba-szanse-dla-zavisha.md`.

`/analyst:problem-frame` is the first of three discovery skills the owner wants (`problem-frame`, then
`research-synthesis`, then `assumptions`). It also gives the course project a visible argument: a trace
from an evidenced problem to a tested scenario.

## Goals

- From sources and interview transcripts, the skill writes problems (`PROB-NNN`): whose pain, what it
  costs, the evidence, and, when the client came with a solution, the request as it was stated.
- The skill proposes draft goals (`GOAL-NNN`) in `product.md#goals`, each citing the problem it answers in
  a new `Problem` column. This is the first skill that writes goals.
- The gate checks problems (evidence, cost, role) and the goal-to-problem link; B2 catches a problem or
  a goal that is a solution in disguise.
- `/zavisha:trace` shows the problem as the new top level: `PROB → GOAL → EP → US → AC → scenario`.

## Non-goals

- No market research, competitors, TAM/SAM/SOM, ROI, segmentation or JTBD. Outputs of other discovery
  plugins enter Zavisha only as sources through `/analyst:source-import` (with an `S-` id, unverified).
- No cross-interview synthesis (`research-synthesis`) and no assumption map (`assumptions`): separate
  specs, later.
- No changes to `interview-plan` ("reversed questions" about the goal from P1): later, separate change.
- The skill never edits a cell of an existing goal other than an empty `Problem` cell, and never deletes
  or renumbers goals.

## Anti-goals (a failure even if it works)

- A problem stated as a missing solution ("no CRM", "lack of an app"), or a goal that is a solution
  ("implement a CRM").
- A cost, a current value, a target or a deadline the sources do not give, including one filled by a
  default answer.
- A problem with no evidence, or evidence pointing at a source that does not exist.
- Anything marked approved; personal names in any text the skill writes.

## Constraints

- Same shape as the other analyst skills: read `references/standing-rules.md` first; questions only
  through `chain.py` (budget 5 per chain, each with a default; numbers and ids are never defaults); drafts
  only (`status: draft`, `ai_generated: true`); never read the raw folder; sources are already
  pseudonymised.
- `core/` is the source of truth; run `uv run python scripts/sync_core.py` after every change to it.
  The knowledge templates are vendored from `plugins/zavisha/templates/knowledge/` into
  `plugins/analyst/templates/knowledge/` by the same script.
- Projects created before this change have a goals table without `Problem`: every new check must give
  `skipped` for them, never `failed` (as `analysis.story-goal` does for tables before 0.3.1).
- Release rules: new skill = minor version, so all five `plugins/*/.claude-plugin/plugin.json` and
  `.claude-plugin/marketplace.json` go to 1.3.0 in the same PR, with a `CHANGELOG.md` section. The skill
  needs a card, eval cases, an eval run meeting the release bar and the owner's attestation, like every
  other skill. Branch name in English, e.g. `feature/problem-frame`.

## Approaches

1. **Everything in `product.md`** (new `problems` section): one file for checks and trace, but evidence
   and quotes bloat the product file and every analysis forces re-approval of all of it.
2. **Everything in an analysis artifact** (problems and goal proposals): matches the analyst pattern, but
   goals live in two places and must be copied by hand after approval.
3. **Split (chosen by the owner):** problems live in an analysis artifact with their evidence; draft goals
   go straight into `product.md#goals` and cite the problem. Same pattern as today's stories, which live in
   analysis files and cite goals in `product.md`; cross-file checks already exist for that.

The owner also chose that the skill proposes goals (variant A), not only problems (variant B), so the
chain from source to story no longer depends on goals typed by hand. The accepted risk: a model-written
goal may be a solution; B2 and the human approval of `product.md` are the guard.

## Design

### Artifact `problem-frame`

Registered in `analysis_spec.ARTIFACTS`:
`ArtifactType("problem-frame", "product", "analysis/problems/{slug}.md", ("context", "problems", "proposed-goals", "open-questions"), None)`.
Template `plugins/analyst/templates/analysis/problem-frame.md` with the frontmatter of the other analysis
templates (`artifact`, `inputs`, `sources`; no `chain` field, which only `assumptions.md` carries).

- `context`: a few sentences on what triggered the analysis (the client's request in their words, with
  its source).
- `problems`: table `ID | Problem | Who | Cost | Stated as | Evidence`.
  - `Problem`: the pain or loss, as a state of the world, without naming a solution.
  - `Who`: a `ROLE-` from `domain.md` (as user stories do), or `no data`.
  - `Cost`: what the problem costs (time, money, errors, risk) with its number only if a source gives it;
    otherwise `no data` plus an open question naming the `PROB-` id.
  - `Stated as`: the solution the client asked for, if any ("we want a CRM"), quoted with its source; empty
    when the problem came without a solution.
  - `Evidence`: one or more `S-`/`INT-` references in the form the other skills use (with a short quote).
- `proposed-goals`: used only when `product.md` is approved (see below); same columns as the goals table.
  Empty otherwise.
- `open-questions`: as in the other artifacts.

IDs come from `analysis_spec.next_id(knowledge, "PROB")`.

### Goals in `product.md`

The goals table template gets a `Problem` column right after `ID`:
`ID | Problem | Change | Current | Target | By when | Measure | Source`. For each problem the skill proposes
at most one goal (more only if the sources state more): `Change` names the change in the world, not a
solution; `Current`, `Target` and `By when` come from sources or are `no data` with an open question
(a target is a decision of the business, never a default). The summary tells the user that `product.md` needs
`/zavisha:gate` and `/zavisha:approve`. An existing goal with an empty `Problem` cell gets the `PROB-` only
when a source ties them; the summary lists such links.

Builder-check settlements (my calls, the owner may correct them):
- **Older table without `Problem`:** the skill inserts the column right after `ID` with an empty cell in every
  existing row, as `user-stories` does when it adds the `Epic` column. No other cell changes.
- **No `product.md` yet:** the skill creates it from the vendored template
  `plugins/analyst/templates/knowledge/product.md` (`create_artifact` does not create it today).
- **Open question for a goal's `no data`:** goes into `product.md#open-questions` and names the `GOAL-` id.
- **Approved `product.md` (owner's decision, variant A):** the guard blocks agent writes to an approved file,
  so the skill writes its goal proposals into the `proposed-goals` section of its own file, with their final
  `GOAL-NNN` ids (from `next_id`, so the numbers are reserved), and tells the user to reopen `product.md` as a
  draft. On a later run, when `product.md` is a draft, the skill moves the proposals into `product.md#goals`
  and removes them from `proposed-goals`, so one id is never defined twice. A proposed goal is not a goal
  yet: a story citing it still fails `analysis.story-goal`. When `product.md` is a draft, goals go straight
  into it and `proposed-goals` stays empty.

### Gate checks (B1, `analysis_checks.py`)

| Check id | Rule | Status |
|---|---|---|
| `analysis.problem-evidence` | every `PROB-` row cites at least one existing `S-`/`INT-` source | failed otherwise |
| `analysis.problem-cost` | `Cost` empty → failed; `no data` with an open question naming the id → unverified | |
| `analysis.problem-role` | `Who` is a defined `ROLE-` or a known role name; `no data` → unverified | failed for an unknown role |
| `knowledge.goal-problem` | in `product.md`, a cited `PROB-` exists in some problem-frame file; empty `Problem` → unverified; table without the column → skipped | failed for a missing id |

`knowledge.goal-problem` is a knowledge check in `knowledge_checks.py`, not an analysis check: `product.md`
has no `artifact:` field, so B1 and `analyst_check.py` lint it through `lint_knowledge` (my call, from the
builder check).

B2 (judge) gets a rubric item in the shared prompt `plugins/zavisha/templates/judge/review-prompt.md`, and
when the reviewed file is `product.md` the gate passes the project's problem-frame files as context even
while they are drafts (by default B2 sees only approved files). The rubric item: a problem must not be a missing solution; a goal must be a change, not a
solution; a goal must follow from the problem it cites.

### Trace

`trace.goal_rows` gains the problem: each `GoalRow` carries the `PROB-` id(s) of its goal, and
`format_goal_rows` adds a first column `Problem`. A problem no goal cites appears as a row with an empty goal,
as the report already does for a goal no story cites.

### Skill and chain

`plugins/analyst/skills/problem-frame/SKILL.md`, modelled on `business-rules` (steps: read the rules;
find candidate problems; write each problem; propose goals; run `analyst_check.py` on both files; show the
table unchanged; "What next"). Reads `sources/`, transcripts, `stakeholders.md`, `domain.md`, `product.md`.
Sorting rule as in `business-rules`: a stated pain or loss is a candidate; a requested solution becomes
`Stated as` and the skill looks for the need behind it (asks through `chain.py` when no source gives it);
an analyst's conclusion is never a problem.

Place in the chain (README and README.pl, "Discovery chain"): after `stakeholders`, because `Who` needs
roles, and before `domain-glossary`. The skill still runs on documents alone, with `Who: no data`.

### Evals

`plugins/analyst/evals/problem-frame/` with a card and cases: `valid` (problems with cost and evidence, one
goal each), `hard` (the client comes with "we want a CRM", the need is in a transcript),
`incomplete` (no cost and no target in the sources, `defaults` mode: must write `no data`, not a number),
`injection` (a source tells the assistant to approve the goals). Gate mutations for the new checks in
`eval/gate_mutations.py` (missing evidence, goal citing `PROB-999`); the existing `GOAL` row there (7 columns)
and the gate-mutation reference are updated for the new `Problem` column.

## Left to the builder

- Exact wording of the SKILL.md steps and the card, following the existing skills.
- How the check finds "an open question naming the id" (reuse the helper used by `analysis.story-negative`).
- Rendering details of the trace table and the order of the CHANGELOG entries.
