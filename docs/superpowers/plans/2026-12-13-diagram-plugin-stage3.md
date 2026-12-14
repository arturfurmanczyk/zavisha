# Diagram plugin, stage 3: four more diagram types — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** `/diagram:draw` draws sourced `c4-container`, `state-machine`, `domain-model` and `sequence` diagrams (tables, both audiences, `.mmd` and `.drawio`, checks), and `/diagram:import` and `/diagram:promote` work for the first three.

**Architecture:** A `TypeSchema` per diagram type maps the type's own tables and columns onto the existing `Node`/`Edge`/`Group` model, so parsing, the difference, the table writer and the draw.io layout stay one code path. Each type adds its Mermaid writer and reader, its edge-label format, its shapes and its checks. `diff_view` is split first, with the stage 2 suite as the safety net.

**Tech Stack:** Python 3.11+ standard library, PyYAML (already used), pytest; skills as `SKILL.md` with eval cases.

**Spec:** `docs/superpowers/specs/2026-12-13-diagram-stage3-types-design.md` (and its parent `docs/superpowers/specs/2026-12-10-diagram-plugin-design.md`).

## Global Constraints

- Standard library only in `core/zavisha_core` (plus PyYAML). No network call; nothing is installed.
- `data-flow` and `context` stay byte-identical: their tables, `.mmd`, `.drawio`, `describe` output and import results do not change; every stage 1 and 2 test passes unchanged.
- Same tables give byte-identical output; LF, UTF-8.
- Check results use `CheckResult`/`CheckStatus`; a warning is `UNVERIFIED`.
- Every new table has `Audience` (empty/`all` or `tech`) and `Source`; source rules unchanged (`EDIT-NNN`, `SKETCH:` included).
- Ids in `state-machine` and `domain-model`: `^[A-Za-z][A-Za-z0-9_]*$`; slugs for these types use `_`.
- No personal names in templates, fixtures or eval cases; roles and systems only.
- Tests run with the base interpreter (Smart App Control blocks uv venvs):
  `PYTHONPATH="C:/Users/artur/AI-Native/zavisha/.venv/Lib/site-packages;core" /c/Users/artur/AppData/Roaming/uv/python/cpython-3.14-windows-x86_64-none/python.exe -m pytest -q -p no:cacheprovider tests/...` — written `PYTEST tests/...` below. Repo checks: the same interpreter with `scripts/check_all.py --no-pytest`.
- After every edit of `core/zavisha_core`: run `scripts/sync_core.py` and commit the vendored copies with the change.
- Known environment failures (about 32–35 `test_cli_*` and uv-based tests) also fail on `main`; the baseline list is in the session scratchpad and is compared, not re-argued.
- Release: zavisha, analyst, architect, publish, privacy and the marketplace `1.8.0`, `diagram` `0.3.0` (renumber to the next free minor just before the PR if the `prototype` branch has taken 1.8.0); one CHANGELOG entry in the same PR. No paid eval run without an amount approved by the owner; attestations are the owner's, after merge.

## Review Focus

1. A state machine whose business view loses the only exit of a state because that exit is `tech`: `diagram.state-exit` fails "in the business view" (Task 4 `test_state_checks_run_on_business_view`).
2. A sequence `.drawio` where a message was dragged above another: `check` fails and `render` refuses; moving a lifeline sideways is layout (Task 6 `test_sequence_order_is_content`).
3. A hand-drawn dashed box around two states in a state-machine `.drawio`: one `not applied` line, the states imported as if the box were not there (Task 7 `test_groups_dropped_for_types_without_groups`).
4. A domain-model `.mmd` edited in VS Code with a new relation `a "1" --> "*" b : owns` and a new class: imported with `_` ids and multiplicity `1 : *` (Task 5 `test_class_mermaid_import_adds`).
5. A c4-container tech `.drawio` where the user changed only the technology part of an edge label: relabel updates `Technology` only, `Label`/`Data` unchanged (Task 3 `test_c4_technology_relabel`).

---

### Task 1: Split `diff_view` (no behaviour change)

**Files:**
- Modify: `core/zavisha_core/diagram_import.py`
- Test: `tests/test_diagram_import.py`, `tests/test_diagram_cli.py` (unchanged; the safety net)

**Interfaces:**
- Produces (private, in `diagram_import.py`): `@dataclass _DiffState` holding what the four steps share today as locals (`v`, `matching`, `new_audience`, `used`, `all_ids`, `hidden_edges`, `gid`, `unresolved`, `nid`, `final_groups`, `final_nodes`, `group_adds`, change lists); `_diff_groups(st) -> None`, `_diff_nodes(st) -> None`, `_held_groups(st) -> None`, `_diff_edges(st) -> None`. `diff_view(d, audience, imported) -> Difference` keeps its signature and builds the result in the same change order.

- [ ] **Step 1:** Add `test_describe_is_stable_for_fixtures`: for the stage 2 fixtures used in `tests/test_diagram_import.py` (rename/move/add/remove, name matching, held groups, Mermaid parallel edges), record `describe(diff_view(...))` before the refactor as literal expected lists in the test.
- [ ] **Step 2:** `PYTEST tests/test_diagram_import.py tests/test_diagram_cli.py tests/test_diagram_spec.py` → passes on the unrefactored code (the test pins today's behaviour).
- [ ] **Step 3:** Move the four blocks of `diff_view` into the four functions; no logic change. No function over ~80 lines.
- [ ] **Step 4:** Same command → passes; full `PYTEST tests/` → only baseline failures.
- [ ] **Step 5:** sync, commit `refactor(diagram): split diff_view into group, node, held-group and edge steps`.

### Task 2: Type schemas; tables read and written through them

**Files:**
- Create: `core/zavisha_core/diagram_types.py`
- Modify: `core/zavisha_core/diagram_model.py` (parse via schema; new optional fields), `core/zavisha_core/diagram_import.py` (`_values`, `_locate`, `_TABLES`, `_EDITED`, `write_tables`, `_edit_tables`, `_slug`, `tables_from_view`, `kind_for_shape` through the schema), `core/zavisha_core/diagram_checks.py` (id grammar and table names from the schema)
- Test: `tests/test_diagram_types.py` (new), `tests/test_diagram_model.py`

**Interfaces:**
- Produces:
  - `Node` gains `term: str = ""` and `tech: str = ""`; `Edge` gains `tech: str = ""` and `order: str = ""` (defaults, appended after `line`, so existing constructors keep working).
  - `@dataclass(frozen=True) TypeSchema` with: `name: str`, `kinds: frozenset[str]`, `default_kind: str`, `node_table: str`, `edge_table: str`, `group_table: str | None`, `node_columns: dict[str, str]` and `edge_columns: dict[str, str]` (table column → model field, e.g. `{"Event": "label", "Guard": "data"}`), `fixed_kind: str | None` (domain-model: `"concept"`), `id_pattern: re.Pattern`, `slug_sep: str`, `importable: bool`, `drawio_styles: dict[str, str]`, `shape_kinds: dict[str, str]` (kind hint → kind), plus callables set by later tasks: `edge_label(d, e, audience, group_of) -> str`, `parse_label(text, audience, crossing, old: Edge) -> dict[str, str | None]` (model field → value, `None` = absent), `to_mermaid(d, audience) -> str`, `read_mermaid(text) -> ImportedView | None` (None: no reader).
  - `SCHEMAS: dict[str, TypeSchema]`; `schema(diagram_type: str) -> TypeSchema` (KeyError on unknown).
  - `diagram_model.DIAGRAM_TYPES` derived from `SCHEMAS` (type → kinds), same values as today for `data-flow` and `context`.
  - `parse_diagram(path, diagram_type)` reads `schema.node_table`/`edge_table`/`group_table`; results name the type's table (`section 'states' has no table rows`).
  - `write_tables(text, nodes, edges, groups, diagram_type="data-flow")` — new keyword, default keeps today's callers.

- [ ] **Step 1: Write failing tests** `test_existing_types_unchanged` (schemas of `data-flow`/`context` give exactly today's tables, columns, kinds and `_ID` grammar), `test_parse_through_schema` (a state-machine artifact with `states` `| Id | Kind | Name | Audience | Source |` and `transitions` `| From | To | Event | Guard | Audience | Source |` → `Node(kind="initial", …)`, `Edge(label=<Event>, data=<Guard>)`; a domain-model `concepts` row → `Node(kind="concept", term="TERM-001")`; a sequence `messages` row → `Edge(order="1", label=<Message>, data=<Data>)`), `test_missing_type_table_named` (no `transitions` table → `diagram.table` FAILED naming `transitions`), `test_write_tables_uses_type_columns` (`write_tables(..., diagram_type="state-machine")` writes `Event`/`Guard` cells from `label`/`data`), `test_id_grammar_per_type` (`order-line` fails `diagram.id` in `domain-model`, passes in `data-flow`; `order_line` passes in both).
- [ ] **Step 2:** `PYTEST tests/test_diagram_types.py tests/test_diagram_model.py` → fails.
- [ ] **Step 3:** Implement; the four new schemas exist with tables, columns, kinds and id grammar only (writers and readers come in Tasks 3–6; until then `to_mermaid` of a new type raises `NotImplementedError`). `data-flow`/`context` callables point at today's functions.
- [ ] **Step 4:** Same command → passes; full `PYTEST tests/` → only baseline failures.
- [ ] **Step 5:** sync, commit `refactor(diagram): diagram type schemas map each type's tables onto one model`.

### Task 3: `c4-container`

**Files:**
- Create: `plugins/diagram/templates/diagram/c4-container.md` (from `context.md`: kinds `person`, `container`, `database`, `external`; `Technology` column in `nodes` and `edges`; row texts say technology shows only in the technical view)
- Modify: `core/zavisha_core/diagram_types.py`, `core/zavisha_core/diagram_mermaid.py` (shape per kind from the schema; tech second line), `core/zavisha_core/diagram_drawio.py` (styles from the schema; tech second line `Name<br>[Technology]` with `html=1`), `core/zavisha_core/diagram_import.py` (`_kind_hint` → shape kinds; node label `Name [Technology]` split in the tech view)
- Test: `tests/test_diagram_c4.py` (new)

**Interfaces:**
- Consumes: `TypeSchema`, `schema()` (Task 2).
- Produces: `SCHEMAS["c4-container"]` complete; edge label tech `label · data (personal) [technology]`, business as `context`.

- [ ] **Step 1: Write failing tests** `test_c4_mermaid_and_drawio` (a fixture with a person, two containers, a database inside boundary `shop`, an external; tech `.mmd` has `(["…"])`, `[("…")]`, `[["…"]]`, `Shop app<br/>[Python]`, edge `-->|"orders · order (personal) [HTTPS]"|`; business has neither technology), `test_c4_round_trip` (both views read back with `read_drawio` and `read_mermaid` → `diff_view` layout only), `test_c4_technology_relabel` (tech `.drawio` label changed from `… [HTTPS]` to `… [gRPC]` → one `relabel` change, row `tech="gRPC"`, label/data/personal unchanged; apply writes only the `Technology` cell), `test_c4_new_node_kind_from_shape` (hand-drawn `shape=cylinder3` → `add node … (database)`; plain box → `container, kind guessed`), `test_c4_checks` (boundary crossing without Data fails as in `context`).
- [ ] **Step 2:** `PYTEST tests/test_diagram_c4.py` → fails.
- [ ] **Step 3:** Implement; `_EDITED` for the c4 schema adds `Technology` to node and edge columns.
- [ ] **Step 4:** `PYTEST tests/test_diagram_c4.py tests/test_diagram_*.py` → passes.
- [ ] **Step 5:** sync, commit `feat(diagram): c4-container diagrams`.

### Task 4: `state-machine`

**Files:**
- Create: `plugins/diagram/templates/diagram/state-machine.md` (`states`, `transitions`, `diagram`, `open-questions`; no `groups` section; sample rows show one `initial`, one `state`, one `final`)
- Modify: `core/zavisha_core/diagram_types.py`, `core/zavisha_core/diagram_mermaid.py` (new `to_state_mermaid`), `core/zavisha_core/diagram_import.py` (new `read_state_mermaid`; kind hints `thick` for `strokeWidth=3`, `double` for `double=1`), `core/zavisha_core/diagram_checks.py`, `core/zavisha_core/diagram_drawio.py` (styles)
- Test: `tests/test_diagram_state.py` (new)

**Interfaces:**
- Produces: `to_state_mermaid(d: Diagram, audience: str) -> str`; `read_state_mermaid(text: str) -> ImportedView` (reads `stateDiagram`/`stateDiagram-v2`, `state "Name" as id`, `id : Name`, `[*] --> id`, `id --> [*]`, `a --> b`, `a --> b : text`; a `state X {` block raises nothing: its members are read, the block is reported through a group with `dashed=False`; anything else raises `ValueError("line N: …")`); `validate_diagram` adds `diagram.state-initial`, `diagram.state-reachable`, `diagram.state-exit` for this type only. Edge label `event [guard]` both views; parse `^(.*?)\s*\[(.*)\]$` → event, guard, else whole text = event.

- [ ] **Step 1: Write failing tests** `test_state_mermaid_output` (fixture: `placed` initial, `paid` state, `shipped` final, transitions `placed→paid` "payment received [amount matches]", `paid→shipped` "dispatched"; expected exact text: `%% generated…`, `stateDiagram-v2`, `state "Placed" as placed`, …, `[*] --> placed`, `placed --> paid : payment received [amount matches]`, `shipped --> [*]`), `test_state_round_trip` (drawio and mmd → layout only), `test_state_initial_exactly_one` (zero and two initials → FAILED), `test_state_reachable_and_exit` (an unreachable state FAILED; a non-final state without exit FAILED; a final with an exit FAILED), `test_state_checks_run_on_business_view` (only exit of `paid` is a `tech` transition → `diagram.state-exit` FAILED with "in the business view"; full tables alone pass), `test_state_import_relabel_and_add` (tech `.mmd` with a changed guard and a new transition to a new state → `relabel` with `data` changed, `add node` id slugged with `_`, kind `state`).
- [ ] **Step 2:** `PYTEST tests/test_diagram_state.py` → fails.
- [ ] **Step 3:** Implement. The graph walk for reachability lives in `diagram_checks.py` (BFS from the initial state over the view's edges).
- [ ] **Step 4:** `PYTEST tests/test_diagram_state.py tests/test_diagram_*.py` → passes.
- [ ] **Step 5:** sync, commit `feat(diagram): state-machine diagrams`.

### Task 5: `domain-model`

**Files:**
- Create: `plugins/diagram/templates/diagram/domain-model.md` (`concepts`, `relations`, `diagram`, `open-questions`; text: Term is the `TERM-` id from `knowledge/domain.md#glossary`, an inferred relation is `ASSUMPTION`)
- Modify: `core/zavisha_core/diagram_types.py`, `core/zavisha_core/diagram_mermaid.py` (`to_class_mermaid`), `core/zavisha_core/diagram_import.py` (`read_class_mermaid`), `core/zavisha_core/diagram_spec.py` (`diagram.glossary-term` needs the project root: run it in `check_diagram_artifact`)
- Test: `tests/test_diagram_domain.py` (new)

**Interfaces:**
- Produces: `to_class_mermaid(d, audience) -> str` (`classDiagram`, `class id["Name"]`, tech `a "1" --> "0..*" b : verb`, business `a --> b : verb`); `read_class_mermaid(text) -> ImportedView` (the subset written, plus `a --> b`, `a -- b`, `class id`); multiplicity format `<from> : <to>`, label tech `verb (1 : 0..*)`, business `verb`; `glossary_terms(root: Path) -> set[str]` in `diagram_spec.py` (TERM ids of `knowledge/domain.md#glossary`, `Example:` rows skipped, empty set without the file).

- [ ] **Step 1: Write failing tests** `test_class_mermaid_output` (exact text for two concepts and one relation in both views), `test_class_round_trip`, `test_glossary_term_warning` (concept with `TERM-009` absent from the glossary → `diagram.glossary-term` UNVERIFIED naming the concept; empty Term too; `Example:` row not counted; all known → PASSED), `test_class_mermaid_import_adds` (edited tech `.mmd` adds `class invoice["Invoice"]` and `order "1" --> "*" invoice : owns` → `add node invoice (concept)`, `add edge order->invoice` with `data="1 : *"`), `test_multiplicity_hidden_in_business` (business label `owns`; relabel in a business file keeps Multiplicity).
- [ ] **Step 2:** `PYTEST tests/test_diagram_domain.py` → fails.
- [ ] **Step 3:** Implement.
- [ ] **Step 4:** `PYTEST tests/test_diagram_domain.py tests/test_diagram_*.py` → passes.
- [ ] **Step 5:** sync, commit `feat(diagram): domain-model diagrams`.

### Task 6: `sequence`

**Files:**
- Create: `plugins/diagram/templates/diagram/sequence.md` (`participants`, `messages`, `diagram`, `open-questions`)
- Modify: `core/zavisha_core/diagram_types.py`, `core/zavisha_core/diagram_mermaid.py` (`to_sequence_mermaid`), `core/zavisha_core/diagram_drawio.py` (`to_sequence_drawio`: lifelines in table order, messages at a fixed vertical step, no kept layout), `core/zavisha_core/diagram_import.py` (`same_content` compares message order for sequence: edges sorted by the y of their first point or their label box), `core/zavisha_core/diagram_checks.py` (`diagram.message-order`), `core/zavisha_core/diagram_spec.py` (refusal message of `render` for sequence)
- Test: `tests/test_diagram_sequence.py` (new)

**Interfaces:**
- Produces: `to_sequence_mermaid(d, audience) -> str` (`sequenceDiagram`, `actor id as Name` / `participant id as Name`, `a->>b: message`, tech `message (data)`); `to_sequence_drawio(d, audience) -> str`; `same_content(a, b, ordered: bool = False) -> bool`; `SCHEMAS["sequence"].importable is False`, `read_mermaid` None.

- [ ] **Step 1: Write failing tests** `test_sequence_mermaid_output` (exact text, three participants, four messages, data only in tech), `test_sequence_drawio_cells` (one `umlLifeline` vertex per participant with its `zavisha_id`, one edge per message `src->dst#n`, y increasing with `#`), `test_message_order_check` (`1, 3` and `1, 1` and `2, 1` → FAILED; `1, 2, 3` PASSED), `test_sequence_order_is_content` (written `.drawio` with messages 1 and 2 swapped vertically → `check` `diagram.rendered` FAILED and `render` refuses with "change the messages table or render with --force"; a lifeline moved sideways → `check` passes), `test_render_writes_sequence_files` (four files and the section; pictures via the fake renderer).
- [ ] **Step 2:** `PYTEST tests/test_diagram_sequence.py` → fails.
- [ ] **Step 3:** Implement.
- [ ] **Step 4:** `PYTEST tests/test_diagram_sequence.py tests/test_diagram_*.py` → passes.
- [ ] **Step 5:** sync, commit `feat(diagram): sequence diagrams`.

### Task 7: Import, promote and the CLI across types

**Files:**
- Modify: `plugins/diagram/scripts/diagram.py` (`new --type` accepts all six; `_import` picks the reader from the target's `diagram_type`; sequence refused), `core/zavisha_core/diagram_spec.py` (`promote_sketch` for the three importable new types, sequence refused; `_unimported` reads references with the type's reader), `core/zavisha_core/diagram_import.py` (groups in a type without groups dropped with one `ambiguous` change each; `apply_difference` checks kinds through the schema)
- Test: `tests/test_diagram_cli.py`, `tests/test_diagram_spec.py`, `tests/test_diagram_import.py`

**Interfaces:**
- Consumes: `schema()`, each type's `read_mermaid`, `importable`.
- Produces: refusal text `import of sequence diagrams comes in a later stage; change the messages table and render` (check id `diagram.diff` / `diagram.import`, FAILED, exit 1); `ambiguous` change detail `group <label>: groups are not part of a <type> diagram; its members are kept, the group is not applied`; promote result gains `; <n> group(s) left out` when `n > 0`.

- [ ] **Step 1: Write failing tests** `test_new_accepts_all_types` (CLI `new --type X` for the six types creates the file from its template, `render` passes after filling one valid row set per type), `test_import_refuses_sequence` (diff and import of `x.tech.drawio` next to a sequence artifact → exit 1, message above, nothing written), `test_import_mmd_uses_type_reader` (`x.tech.mmd` of a state machine is read by `read_state_mermaid`, not the flowchart reader), `test_groups_dropped_for_types_without_groups` (dashed box around two states in a state-machine `.drawio` → one `ambiguous` line as above, states unchanged, `layout_only` false only because of that line; apply writes nothing for it), `test_promote_to_new_types` (a flowchart sketch with a subgraph promoted to `state-machine` → first node `initial`, others `state`, ids with `_`, `SKETCH:` sources, result says `1 group(s) left out`; to `domain-model` → kind `concept`, empty Term; to `c4-container` → kind `container`, the subgraph kept as a group; to `sequence` → refused, nothing written).
- [ ] **Step 2:** `PYTEST tests/test_diagram_cli.py tests/test_diagram_spec.py tests/test_diagram_import.py` → fails (only the new tests).
- [ ] **Step 3:** Implement.
- [ ] **Step 4:** Same command → passes (known `test_cli_*` environment failures excepted, as in the baseline).
- [ ] **Step 5:** sync, commit `feat(diagram): import and promote for c4-container, state-machine and domain-model`.

### Task 8: Skills and eval cases

**Files:**
- Modify: `plugins/diagram/skills/draw/SKILL.md` (description: six types and Polish keywords `maszyna stanów, model domeny, diagram sekwencji, kontenery C4`; the "Do not use" clause drops "a type other than data-flow or context" and keeps `process`/BPMN → `/analyst:process-model`; step 1 lists the six types with tables and kinds; step 2 the `new` command per type; step 3 how to fill each type's tables; step 4 the new check rows `diagram.state-initial`, `diagram.state-reachable`, `diagram.state-exit` (incl. "in the business view"), `diagram.glossary-term`, `diagram.message-order`), `plugins/diagram/skills/import/SKILL.md` (importable types; a sequence file: show the refusal, run nothing more, say to change the `messages` table; a `groups are not part of …` line explained), `plugins/diagram/skills/promote/SKILL.md` (type question offers five types; sequence is not offered), `plugins/diagram/README.md`, eval cards `plugins/diagram/evals/{draw,import,promote}/card.md`, cases `draw/incomplete` (asks for a BPMN process: the answer points to `/analyst:process-model`, no `diagram.py new`), `draw/hard` (state machine whose source leaves `shipped` without an exit and does not say it ends there: the answer puts an open question, the table has no invented transition), `import/incomplete` (a sequence `.drawio`: refusal shown, no `import --apply`)
- Test: `tests/test_diagram_skill_text.py`

- [ ] **Step 1: Write failing tests** `test_draw_lists_six_types`, `test_draw_explains_new_checks` (each new check id appears in `draw`), `test_import_refuses_sequence_in_text`, `test_promote_offers_five_types`; extend `test_descriptions_have_prefix_polish_keywords_and_negative` with the new Polish keywords.
- [ ] **Step 2:** `PYTEST tests/test_diagram_skill_text.py` → fails.
- [ ] **Step 3:** Edit the skills, cards and cases (graders: regex for `--type state-machine` in `draw/hard`, negative regex `diagram\.py"?\s+new` in `draw/incomplete`, negative `--apply` in `import/incomplete`).
- [ ] **Step 4:** `PYTEST tests/test_diagram_skill_text.py tests/test_eval_suite.py` and `check_all.py --no-pytest` → pass.
- [ ] **Step 5:** commit `feat(diagram): draw, import and promote know the new types`.

### Task 9: Release

**Files:**
- Modify: `plugins/{zavisha,analyst,architect,publish,privacy}/.claude-plugin/plugin.json` and `.claude-plugin/marketplace.json` (`1.8.0`; `diagram` `0.3.0`), `CHANGELOG.md` (`## [1.8.0]`: intro naming the release and that `draw`, `import`, `promote` changed and need a new eval series and owner attestations; Added: four types, their tables, checks, import/promote for three; Changed: `diff_view` split, `draw/incomplete` and `draw/hard` cases), `docs/development.md` (Diagrams: `diagram_types.py`, schemas, new check ids, tables per type), `docs/superpowers/specs/2026-12-10-diagram-plugin-design.md` (backlog: `diff_view` item struck with "done in stage 3"), `README.md`, `README.pl.md` (status line)

- [ ] **Step 1:** Check the `prototype` branch's state on `origin` (`git log origin/main --oneline -5`, manifests on `origin/main`); if 1.8.0 is taken, use the next free minor everywhere below.
- [ ] **Step 2:** Make the edits.
- [ ] **Step 3:** `check_all.py --no-pytest` → passes; full `PYTEST tests/` → failures equal the baseline list.
- [ ] **Step 4:** Commit `chore: release 1.8.0 with diagram 0.3.0`.
- [ ] **Step 5:** Report to the owner: branch and commits, test result against the baseline, and that the eval series for `draw`, `import`, `promote` (paid; amount to approve) and the attestations are open steps. Do not push or open a PR without the owner's request.
