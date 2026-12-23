# Adapting Zavisha to your organisation

Zavisha ships with one way of doing business analysis and spec-driven development. Organisations differ in how they deliver software, what analysis they do before building and who decides what. This guide says where to change what, so the workshop fits your practice without switching off the parts that keep it reliable.

Polish version: [customization.pl.md](customization.pl.md).

## Three layers

| Layer | Where it lives | Who changes it | Survives a plugin update |
| --- | --- | --- | --- |
| Project settings and knowledge | your repository: `.zavisha/config.yml`, `knowledge/`, `CLAUDE.md`, `.claude/agents/`, `.claude/settings.json` | your team, per project | yes |
| The workshop itself | a fork of this repository: templates, skills, standing rules, check constants | whoever maintains your fork | only in your fork |
| Safeguards | approval, guard hooks, `raw/` protection, source references | nobody (see the last section) | - |

Start with the first layer. Most organisations never need the second.

## 1. Project settings (`.zavisha/config.yml`)

`/zavisha:init` writes this file after at most five questions. You can edit it later; the schema (`core/zavisha_core/config_schema.json`) rejects unknown keys.

| Key | Values | Choose it when |
| --- | --- | --- |
| `language` | a language code (`en`, `pl`, `de`, ...) | the language of your knowledge files; `en` and `pl` have full support (translated headings and terms, vague-word check), any other code basic support |
| `conversation_language` | `auto` or a language code | the language Zavisha talks to you in (messages, task lists, questions, progress notes); `auto` follows the language you write in, English when unclear |
| `publish_language` | a language code | the language of items published to ClickUp or Jira; defaults to `language` |
| `work_model` | `ai-native`, `ai-first`, `ai-assist` | how much the human controls, in any setting: `ai-native` for full autonomy on stated defaults with subagents; `ai-first` for the same speed with phases (Definition of Ready/Done) and three human gates (initiation, scope, architecture); `ai-assist` for full control: every question asked, no subagents, the same phases and gates |
| `question_mode` | `ask`, `defaults` | `ask`: the chain waits for your answers; `defaults`: it states its defaults, records each as an assumption and goes on |
| `gates.phased` | `true`, `false` | set by the profile (`true` for `ai-first` and `ai-assist`); `true` makes every change stop at the initiation, scope and architecture gates and check Definition of Ready/Done |
| `gates.path_default` | `short`, `full` | `full` when every change in your organisation needs the model review (B2), for example in a regulated domain |
| `flags.gate` | `warn` (default), `block` | `warn`: a change can be approved with the open flags shown; `block`: the approval of a change with open flags or unchecked areas is refused (YAML: `flags:` / `gate: block`) |
| `privacy.level`, `privacy.mode` | `off`, `rules`, `full`; `ask`, `always`, `never` | how strictly documents are anonymised before the agent reads them |
| `privacy.dictionary` | `allow_terms`, `allow_persons`, `persons` | product and company names that must not be masked, and names that always must be |
| `models.tiers` | a model per stage | to spend less on mechanical work or more on specification and final review |
| `models.subagents` | `true`, `false` | `false` when your policy wants one visible session |
| `publish.target` | `none`, `clickup`, `jira` | the backlog tool you use (the `publish` plugin is not released yet) |

For example, to refuse approval while flags are open or areas are unchecked:

```yaml
flags:
  gate: block
```

## 2. Your knowledge base (`knowledge/`)

The knowledge files are where the workshop learns your organisation. Agents read only files a human approved (`status: approved`) as facts. Each table row carries a source reference or `ASSUMPTION`.

### `product.md`: why and what not

| Section | What to put there |
| --- | --- |
| `purpose` | what the product is for and for whom |
| `priorities` | what matters most, as `PRI-NNN` |
| `goals` (optional) | business goals as `GOAL-NNN`: the change, current value, target, date, measure, source. Stories and requirements cite them; `trace.py` shows goal → story → criterion → scenario |
| `not-the-product` | scope exclusions as `OUT-NNN` with who decided and a source. Specifications list them under `Out`; reviews treat a story about an excluded item as critical |

### `domain.md`: how the business works

| Section | What to put there |
| --- | --- |
| `glossary` | your terms as `TERM-NNN`, one row per term, synonyms merged |
| `business-rules` | testable rules as `RULE-NNN` |
| `processes` | processes as `PROC-NNN`, with the responsible role per step |
| `states` (optional) | the lifecycle of a key object (an application, an order): one row per transition, `(final)` on end states. The lint finds states with no exit and states that cannot be reached |
| `roles` | roles, not job titles, as `ROLE-NNN` |
| `discrepancies` | where sources disagree, as `DISC-NNN`; never settled by an agent |

### `architecture.md`: the systems and the house rules

| Section | What to put there |
| --- | --- |
| `standards` | conventions every change follows. Set `Quality` to an ISO/IEC 25010 characteristic for quality standards (performance efficiency, security, ...). Requirements cite these rows instead of repeating them, and `knowledge.standards-coverage` reports once which characteristics no standard covers |
| `systems`, `data-sources`, `agent-access`, `decisions` | what exists, who owns it, what the agent may touch, the decisions (ADR) that bind changes |

Optional sections (`goals`, `states`) and new columns (`Goal`, `Path`, `Applies to`, `Verification`, `Quality`) are not required: files written before them report the new checks as `skipped`, never as failed.

## 3. Match the workshop to how you deliver software

### Ways of working

`/zavisha:start` chooses one of three ways from whether the solution is proven or not and the flags found:

| Way | Stages | Fits |
| --- | --- | --- |
| `team` | specify, plan, build, review | routine changes of a known shape |
| `explore` | explore (prototype) | testing an idea before committing to it |
| `full` | explore, specify, plan, build, review | integrations, regulation, security, finance, anything hard to undo |

Any flag other than `not-applicable` means `full`. "I don't know" does not raise the way by itself; it leaves an area as `cannot tell`, to be settled by the end of specify. Keeping a lighter way is your decision (`Way kept:`). Your organisation can also require the model review (B2) for every change: `gates.path_default: full`.

While the work goes on, consequences in five areas (`law`, `security`, `money`, `integration`, `irreversible`) are recorded as `FLAG-NNN` rows in `knowledge/analysis/flags.md`, written only by `flags.py`. A flag is a fact from the material, never a legal assessment; Zavisha does not state that a change is free of risk or meets the law. Statuses: `open` and `handed-over` are unresolved; `not-applicable`, `addressed` and `accepted` are resolved, and are set by your click. The register is not approved. `/zavisha:flags` shows the register and the unchecked areas and records your decisions. The gate reports `flags.register`, `flags.open`, `flags.coverage`, `flags.way` and `flags.unassigned`. `flags.gate: warn` (the default) lets a change be approved with the open flags shown; `flags.gate: block` refuses the approval of a change with open flags or unchecked areas. The click is enforced by the guard of the `zavisha` plugin; with only `analyst` or `architect` installed nothing enforces it — only the skill's instruction does.

### Which analysis to run

The `analyst` skills form a chain, but no organisation needs every step for every change. Pick by practice:

| Your practice | Use | Skip or shorten |
| --- | --- | --- |
| A separate analysis phase before development | the whole chain, then `artifact-review` and the gate before hand-over | - |
| An agile team that writes stories in refinement | `domain-glossary`, `user-stories`, `artifact-review` | interview plans, process models, the requirements specification |
| A contract or tender that needs a formal specification | `requirements-spec` with NFRs, `stakeholders` with RACI, `business-rules` | - |
| Process improvement or automation | `interview-plan`, `interview-transcript`, `process-model` (BPMN), `process-card` | stories until the target process is agreed |
| Many interviews with business users | `interview-transcript`, then `confirmation.py` for a sheet the interviewee confirms | - |
| A regulated domain | `standards` with `Quality` in `architecture.md`, NFRs with `Verification`, the `full` way | - |

The whole chain asks you at most five questions; `chain.py new` starts a fresh budget for a new topic.

Epics are optional. If your stories belong to larger goals, add an `## Epics` section (`EP-NNN` rows with a goal, priority and source) and fill the `Epic` column of the stories table; `/analyst:user-stories` reuses existing epics first and proposes a new one only for more than one goal or process, or when you ask. The rendered view then groups stories by epic, a published story carries an `**Epic:**` line, and the `/zavisha:trace` goal report follows each goal through its epics, stories, criteria, scenarios, tasks and tests. Epics are not published to the tracker as their own items; only the `Epic:` line in a published story shows them. A file without epics is checked and published exactly as before.

## 4. Language and vocabulary

- Three settings, set apart: `conversation_language` (how Zavisha talks to you), `language` (what it writes in `knowledge/`) and `publish_language` (what goes to the tracker). Commands, file names and config values are English in every language.
- `conversation_language` takes any language: the `CLAUDE.md` block and the session-start hook tell the agent which one to use.
- Content language: any code works. `en` and `pl` have full support. Any other code has basic support: content in that language, headings and terms in English, and the vague-word check reported as `unverified`. Full support for another language needs a dictionary (`core/zavisha_core/i18n/<lang>.yml`) and a vague-word list (`FORBIDDEN_TERMS` in `core/zavisha_core/gates.py`): that is a change to the workshop (section 6).
- Your own vocabulary belongs in the glossary (`domain.md#glossary`), not in prompts. Skills reuse `TERM-` ids instead of redefining words.
- Names that anonymisation must leave alone (your product, your company) go in `privacy.dictionary.allow_terms`.

## 5. Agents and `CLAUDE.md`

- `init` writes drafts of four project agents in `.claude/agents/` (source analyst, implementer, task reviewer, final reviewer). Edit them for your stack and your review habits; they are your files.
- `init` writes a marked block in `CLAUDE.md` between `<!-- zavisha:begin -->` and `<!-- zavisha:end -->`. Put your own rules outside the block: a later `init` may rewrite the block, never the rest.
- Rules for the whole organisation that bind every change (security, data protection, accessibility) belong in `architecture.md#standards`, where the gate and the skills can cite them.

## 6. Changing the workshop itself (a fork)

Change the workshop only when the first layer cannot express your practice. Work in a fork of this repository and install the plugins from it.

| What | Where |
| --- | --- |
| Knowledge templates (sections and columns of `product.md`, `domain.md`, `architecture.md`, `index.md`, `log.md`) | `plugins/zavisha/templates/knowledge/`; required sections in `core/zavisha_core/templates_spec.py` |
| Analysis artifact templates | `plugins/analyst/templates/analysis/`; types and sections in `core/zavisha_core/analysis_spec.py` |
| Rules every analyst skill follows | `plugins/analyst/references/standing-rules.md` |
| Steps of a skill | `plugins/<plugin>/skills/<skill>/SKILL.md` |
| Vague words per language | `FORBIDDEN_TERMS` in `core/zavisha_core/gates.py` |
| Question budget of a chain | `QUESTION_BUDGET` in `core/zavisha_core/chain.py` |
| NFR categories, criterion paths, NFR verification methods | `NFR_CATEGORIES`, `CRITERION_PATHS`, `NFR_VERIFICATION` in `core/zavisha_core/analysis_checks.py` |
| Stages per way | `_WAY_STAGES` in `core/zavisha_core/changes.py` |
| Translations of headings and terms | `core/zavisha_core/i18n/` |

After a change:

1. `uv run python scripts/sync_core.py`: copies the core into every plugin's `lib/` and the knowledge templates into the analyst plugin.
2. `uv run python -m pytest`: the tests.
3. `uv run python scripts/check_all.py`: the skill lint.
4. `PYTHONPATH=core uv run python -m zavisha_core.eval.gate_mutations --templates plugins/analyst/templates`: the gate check by seeded defects. If a change lowers the score, a check stopped catching something.

Prefer adding to removing: a new optional column whose check reports `skipped` when absent keeps every existing project working.

## 7. What not to switch off

These parts make the workshop trustworthy. Removing them turns it into a text generator.

- **Human approval.** Only a person sets `status: approved`. Agents write drafts.
- **Source references.** Every fact names its source or is marked `ASSUMPTION`. Unknown values are "no data" with an open question, never a guess.
- **Contradictions stay visible.** Disagreements become `DISC-` rows for a person to settle.
- **`raw/` stays out of reach.** The agent reads only anonymised text in `sources/`.
- **The gates.** Adjust the path (`short` or `full`), not the checks. An `unverified` result is a question for a human, not a failure to silence.

## Adoption checklist

1. Run `/zavisha:init` on a branch; pick `work_model` and `question_mode` for your team.
2. Fill `product.md` (purpose, goals, exclusions), `domain.md` (glossary, roles, rules) and `architecture.md#standards` from your documents (`/analyst:source-import`, `/zavisha:ingest`); approve what is right.
3. Decide which ways and which analyst skills your delivery process uses (section 3) and write that down in `CLAUDE.md`, outside the Zavisha block.
4. Edit the project agents in `.claude/agents/`.
5. Run one real change end to end and adjust.
