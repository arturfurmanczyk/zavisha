# Diagram default sections Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Six host skills (process-model, business-rules, domain-glossary, interface-spec, as-is-architecture,
solution-concept) get a generated diagram section drawn from their own tables by their own check script, with a
`diagrams.sections` setting and `/diagram:import` writing edits back into the host tables.

**Architecture:** A new core module `diagram_host.py` holds one adapter per host type that maps host tables to the
existing `Diagram` model (`diagram_model.py`) and keeps, for every node and edge, a pointer to its host row.
`render_host` reuses the existing Mermaid and draw.io writers and picture export; `analyst_check.py` and
`architect_check.py` call it; `section_current` is a read-only check the gates use. `/diagram:import` recognises
host files by a marker and writes back through the same adapter.

**Tech Stack:** Python 3.12 stdlib, existing `zavisha_core` modules, pytest, Markdown skills, the eval harness.

**Spec:** `docs/superpowers/specs/2026-12-14-diagram-default-sections-design.md` (approved 2026-12-14). Parent
design: `docs/superpowers/specs/2026-12-10-diagram-plugin-design.md`.

## Global Constraints

- One place for each fact: a diagram never adds a node or edge that is not a host row; no copied `nodes`/`edges`
  tables in host files.
- Edit only `core/zavisha_core`; vendor with `py -3.12 scripts/sync_core.py`; never hand-edit `plugins/*/lib`.
- Tests: `py -3.12 -m pytest -q -p no:cacheprovider <files>`; repo check: `py -3.12 scripts/check_all.py --no-pytest`.
  Four known teardown errors in `test_media_import` and `test_merge_click` on this machine are environmental.
- No new dependencies. Generated files use `\n` line endings, UTF-8.
- `diagrams.sections` values exactly `required`, `suggested`, `off`; a missing key behaves as `suggested`.
- Check ids exactly: `diagram.section-current`, `diagram.contract-operation`; existing model checks keep their ids.
- New host sections, exact names and columns:
  - `domain.md`: `relations` = `From | Verb | To | Multiplicity | Source`; generated `state-diagrams`,
    `domain-model-diagram`.
  - interface-spec: `participants` = `Id | Kind | Name | Source` (`Kind`: `actor`, `system`, `provider`; exactly
    one `provider`; `system`/`provider` ids are `SYS-NNN`); `flow` = `# | From | To | Message | Data | Source`;
    generated `diagram`.
  - as-is (`knowledge/architecture/as-is.md`): `data-flows` = `Integration | Data | Personal | Source`
    (`Personal`: `personal`, `pseudonymised`, `none`); `boundaries` = `Id | Name | Members | Source`; generated
    `diagram`.
  - solution-concept: `actors` = `Id | Kind | Name | Source` (`Kind`: `person`, `external`); `relations` =
    `From | To | Label | Data | Personal | Technology | Source`; `diagram` becomes generated.
- File names: `PROC-NNN.mmd`, `PROC-NNN.drawio` (no audience split); `<base>.business.mmd|drawio`,
  `<base>.tech.mmd|drawio` for architecture hosts (`as-is.*` in `knowledge/architecture/`); domain diagrams in
  `knowledge/domain-diagrams/`: `TERM-NNN.states.mmd|drawio`, `domain-model.mmd|drawio` (no audience split).
- Host marker in every generated file: first line of `.mmd` is `%% zavisha-host: <posix path from root>#<key>`;
  the `.drawio` root `<mxfile>` carries attribute `zavisha-host="<posix path>#<key>"`. `<key>` is `process`,
  `states-TERM-NNN`, `domain-model`, `as-is`, `concept`, `interface`.
- `diagrams.sections: off` renders nothing and reports nothing; existing sections stay untouched.
- Solution-concept variant A (owner): while `relations` has no data rows, never overwrite a hand-written
  `diagram` section; report a WARNING (also under `required`).
- A host with no data for a diagram writes the line `No data yet.` in the section and passes.
- Versions: five core plugins + marketplace to the next minor (1.10.0 if main is at 1.9.0); `diagram` 0.4.0;
  `prototype` patch bump; CHANGELOG + both READMEs in the same PR.
- Paid eval series only after the owner approves an amount; attestations only by the owner
  (`--by "Artur Furmańczyk"`).
- All text the plugins show says "Zavisha". Branch: `feature/diagram-default-sections`.

## Review Focus

1. An old project (no `diagrams.sections`, old host files without the new sections) must pass every gate it
   passed before; new findings are warnings. Test in Task 7.
2. A solution concept with a hand-written diagram and no `relations` keeps its section byte for byte after the
   check runs. Test in Task 5.
3. A host row id that is not a valid diagram id (for example `SYS-001` in a type with underscore ids, or a
   state name with spaces) still renders and round-trips through import. Tests in Tasks 3 and 8.
4. A `.drawio` edited outside Zavisha that lost the `zavisha-host` attribute is treated as a standalone file
   (no write into a host), with a clear message. Test in Task 8.
5. Two runs of the check on unchanged tables write identical files (no churn in git). Test in Task 2.

---

### Task 1: `diagrams.sections` config key

**Files:**
- Modify: `core/zavisha_core/config.py`, `core/zavisha_core/diagram_pictures.py`, `core/zavisha_core/doctor.py`,
  `plugins/diagram/scripts/diagram.py`
- Test: `tests/test_config.py`, `tests/test_diagram_pictures.py`, `tests/test_doctor.py`, `tests/test_diagram_cli.py`

**Interfaces:**
- Produces: `WorkshopConfig.diagram_sections: str | None` (None = no key); `SECTIONS_VALUES = ("required",
  "suggested", "off")`; `sections_mode(root: Path) -> str` (never None; `suggested` for no file, no key or an
  invalid config); `set_sections(root: Path, value: str) -> list[CheckResult]` writing only the
  `diagrams.sections` line (same approach as `set_pictures`); `diagram.py setup --sections VALUE`.

- [ ] **Step 1: Tests** — `test_sections_default_is_suggested` (no config → `sections_mode == "suggested"`),
  `test_sections_invalid_value_is_config_error`, `test_set_sections_keeps_other_lines` (a config with
  `diagrams.pictures: auto` and comments keeps them), `test_doctor_reports_sections` (doctor line names the
  value), `test_cli_setup_sections` (`setup --sections required` writes the key, exit 0).
- [ ] **Step 2: Run, expect FAIL.**
- [ ] **Step 3: Implement** in the files above; `--pictures` and `--sections` may be given together.
- [ ] **Step 4: Run, expect PASS.**
- [ ] **Step 5: Commit** `feat(diagram): diagrams.sections setting`.

### Task 2: `diagram_host` core and the process-model adapter

**Files:**
- Create: `core/zavisha_core/diagram_host.py`
- Test: `tests/test_diagram_host.py`

**Interfaces:**
- Consumes: `Diagram`, `Node`, `Edge`, `Group` (`diagram_model.py`), `validate_diagram`, `to_mermaid`/
  `to_state_mermaid`/`to_class_mermaid`/`to_sequence_mermaid`, `to_drawio`/`to_sequence_drawio`,
  `find_renderer`, `sections_mode` (Task 1).
- Produces:
  - `@dataclass(frozen=True) class RowRef: section: str; row_id: str; line: int`
  - `@dataclass class HostDiagram: key: str; diagram: Diagram; refs: dict[str, RowRef]; files_base: Path;
    split_audience: bool; section: str; heading: str` (`refs` keys: node id, or `"edge:<src>-><dst>#<n>"`)
  - `class HostAdapter(Protocol): host_type: str; def diagrams(self, art: Artifact, root: Path) -> list[HostDiagram]`
  - `adapter_for(art: Artifact) -> HostAdapter | None`, `register(adapter: HostAdapter) -> None`
  - `expected_host_output(art: Artifact, root: Path) -> tuple[list[CheckResult], dict[Path, str], str | None]`
    (results, files to write, new markdown text; no files and None text on any FAILED result)
  - `render_host(path: Path, root: Path) -> list[CheckResult]` (honours `off`; writes files, section, pictures)
  - `section_current(art: Artifact, root: Path) -> list[CheckResult]` (`diagram.section-current`, status by mode)
  - `HOST_MARKER = "zavisha-host"`
  - Process adapter, `host_type == "process-model"`: steps → nodes, lanes → groups (`group`), gateway
    conditions → edge labels; `split_audience=False`; writes `PROC-NNN.mmd` and `PROC-NNN.drawio` only (the
    BPMN and its Mermaid `diagram` section stay with `bpmn.render`).

- [ ] **Step 1: Tests** — `test_process_writes_mmd_and_drawio` (fixture `PROC-001-model.md` with three steps and
  one gateway → both files exist, `.mmd` first line `%% zavisha-host: knowledge/analysis/processes/PROC-001-model.md#process`,
  `.drawio` has `zavisha-host=`), `test_render_twice_is_identical` (Review Focus 5),
  `test_off_writes_nothing`, `test_failed_model_writes_nothing`, `test_section_current_stale_is_warning_under_suggested`,
  `test_section_current_stale_fails_under_required`, `test_no_data_yet_passes`.
- [ ] **Step 2: Run, expect FAIL.**
- [ ] **Step 3: Implement** `diagram_host.py`; reuse the writers, do not fork them; layout of the PROC flowchart is
  the builder's call (left to right, lanes as swimlane groups).
- [ ] **Step 4: Run, expect PASS.**
- [ ] **Step 5: Commit** `feat(core): diagram_host with the process-model adapter`.

### Task 3: `domain.md` adapters (state machines and domain model)

**Files:**
- Modify: `core/zavisha_core/diagram_host.py`; the three `templates/knowledge/domain.md` copies (`zavisha`,
  `analyst`, `architect`) get `relations`, `state-diagrams`, `domain-model-diagram`
- Test: `tests/test_diagram_host_domain.py`

**Interfaces:**
- Produces: adapter `host_type == "domain"` (the `knowledge/domain.md` layer file). `states` rows grouped by
  `Object` → one `state-machine` per `TERM-NNN` (key `states-TERM-NNN`, heading = the term's name); `From` `-` →
  `initial`; `To` containing `(final)` → `final`; `Event` → edge label; `Rule` (`RULE-NNN`) → guard. Glossary +
  `relations` → one `domain-model` (key `domain-model`), concepts = only terms named in a relation. Files in
  `knowledge/domain-diagrams/`, `split_audience=False`. State and concept ids are derived to valid ids
  (`_UNDERSCORE_ID`) and mapped back through `refs`.

- [ ] **Step 1: Tests** — `test_states_one_machine_per_object` (two objects → two blocks in `state-diagrams`, files
  `TERM-001.states.mmd` and `TERM-002.states.mmd`), `test_state_names_with_spaces_render` (Review Focus 3),
  `test_final_and_initial_mapping`, `test_domain_model_only_related_terms` (5 terms, 1 relation → 2 concepts),
  `test_relation_to_unknown_term_fails` (`diagram.edge-endpoints`), `test_template_has_new_sections` (all three
  copies identical in the new sections).
- [ ] **Step 2–4: FAIL, implement, PASS.**
- [ ] **Step 5: Commit** `feat(core): domain.md state and domain-model diagrams`.

### Task 4: as-is-architecture adapter

**Files:**
- Modify: `core/zavisha_core/diagram_host.py`, `plugins/architect/templates/architecture/as-is-architecture.md`
- Test: `tests/test_diagram_host_asis.py`

**Interfaces:**
- Produces: adapter `host_type == "as-is-architecture"`, type `data-flow`, key `as-is`, `split_audience=True`.
  Nodes: `systems` (`process`, name read from the row; a `see SYS-NNN` row takes the name from
  `knowledge/architecture.md`), `data-stores` (`store`). Edges: `integrations`, with `Data`/`Personal` from the
  `data-flows` row of the same `IF-NNN`. Groups: `boundaries` (`boundary`), membership from `Members`. How a store
  links to its system is the builder's call; record it in the template's section text.

- [ ] **Step 1: Tests** — `test_asis_nodes_and_edges`, `test_crossing_without_data_flow_fails`
  (`diagram.boundary-crossing`), `test_data_flow_for_unknown_integration_fails`, `test_business_view_hides_tech`,
  `test_files_named_as_is` (`knowledge/architecture/as-is.business.mmd` …).
- [ ] **Step 2–4: FAIL, implement, PASS.**
- [ ] **Step 5: Commit** `feat(core): as-is data-flow diagram`.

### Task 5: solution-concept adapter and `arch.diagram`

**Files:**
- Modify: `core/zavisha_core/diagram_host.py`, `core/zavisha_core/architecture_checks.py` (`arch.diagram`),
  `plugins/architect/templates/architecture/solution-concept.md`
- Test: `tests/test_diagram_host_concept.py`, `tests/test_architecture_checks.py` (or the existing file that tests
  `arch.diagram`)

**Interfaces:**
- Produces: adapter `host_type == "solution-concept"`, type `c4-container`, key `concept`, `split_audience=True`.
  Nodes: `containers` (`container`, or `database` per the builder's technology rule) and `actors`. Edges:
  `relations`. `arch.diagram`: a generated section (two Mermaid blocks with the marker comment) passes when it is
  current; a hand-written section keeps today's rule.

- [ ] **Step 1: Tests** — `test_hand_written_diagram_kept_without_relations` (Review Focus 2: bytes identical, one
  WARNING `diagram.section-current` mentioning "not generated yet"), `test_hand_written_kept_under_required`,
  `test_first_relation_switches_to_generated`, `test_arch_diagram_accepts_generated_section`,
  `test_relation_to_unknown_container_fails`.
- [ ] **Step 2–4: FAIL, implement, PASS.**
- [ ] **Step 5: Commit** `feat(core): solution-concept C4 diagram from tables`.

### Task 6: interface-spec adapter and `diagram.contract-operation`

**Files:**
- Modify: `core/zavisha_core/diagram_host.py`, `plugins/architect/templates/architecture/interface-spec.md`
- Test: `tests/test_diagram_host_interface.py`

**Interfaces:**
- Produces: adapter `host_type == "interface-spec"`, type `sequence`, key `interface`, `split_audience=True`.
  `provider` maps to sequence kind `system`. `diagram.contract-operation` (WARNING): a `flow` message whose `To` is
  the provider and whose `Message` names neither an `operationId` nor `METHOD /path` of the YAML contract.

- [ ] **Step 1: Tests** — `test_sequence_from_flow`, `test_two_providers_fail`, `test_message_names_operation_id`,
  `test_message_names_method_path`, `test_unknown_operation_is_warning`, `test_no_flow_is_no_data_yet`.
- [ ] **Step 2–4: FAIL, implement, PASS.**
- [ ] **Step 5: Commit** `feat(core): interface-spec sequence diagram`.

### Task 7: wire into the check scripts and the gates

**Files:**
- Modify: `plugins/analyst/scripts/analyst_check.py`, `plugins/architect/scripts/architect_check.py`,
  `core/zavisha_core/analysis_checks.py` and the architecture check path (call `section_current`),
  `core/zavisha_core/gates.py` if B1 needs it; then `py -3.12 scripts/sync_core.py`
- Test: `tests/test_diagram_host_wiring.py`

**Interfaces:**
- Consumes: `render_host`, `section_current`, `sections_mode`.
- Produces: the check scripts render each host file they check (including `knowledge/domain.md` when named, from
  both scripts) after its own checks pass; `approve.py` and B1 see `diagram.section-current` without rendering.

- [ ] **Step 1: Tests** — `test_old_project_passes_gates` (Review Focus 1: a fixture project copied from the
  existing gate fixtures, no `diagrams` key, old host files → no FAILED result that was not there before),
  `test_analyst_check_renders_domain`, `test_architect_check_renders_concept`, `test_approve_does_not_render`.
- [ ] **Step 2–4: FAIL, implement, PASS;** then `sync_core.py` and the full suite.
- [ ] **Step 5: Commit** `feat: host check scripts draw their diagrams`.

### Task 8: `/diagram:import` writes back into hosts

**Files:**
- Modify: `core/zavisha_core/diagram_import.py` (or a new `diagram_host_import.py`), `plugins/diagram/scripts/diagram.py`
- Test: `tests/test_diagram_host_import.py`

**Interfaces:**
- Consumes: `HOST_MARKER`, `adapter_for`, `HostDiagram.refs`, `diff_view`, `describe`.
- Produces: `host_of(file: Path, root: Path) -> tuple[Path, str] | None`; `apply_host_difference(host: Path,
  key: str, root: Path, diff: Difference, source_file: str, by: str, today: date) -> list[CheckResult]`. Rules:
  a name defined in the host row is renamed there; a state rename changes every `From`/`To` of that object; a
  `SYS-` name or a glossary term is listed and not written (message names `/architect:as-is-architecture` or
  `/analyst:domain-glossary`); a new edge becomes a new host relation row with `Source: EDIT-NNN` and an
  `edits.md` entry; a change the host has no table for is listed and left out; `PROC-NNN.*` and `sequence` are
  refused.

- [ ] **Step 1: Tests** — `test_rename_container_writes_row`, `test_rename_state_all_rows`,
  `test_rename_system_not_written`, `test_new_relation_becomes_edit_row`, `test_proc_refused`,
  `test_missing_marker_is_standalone` (Review Focus 4), `test_round_trip_derived_ids` (Review Focus 3).
- [ ] **Step 2–4: FAIL, implement, PASS.**
- [ ] **Step 5: Commit** `feat(diagram): import writes edits back into host tables`.

### Task 9: skill texts, setup question, docs

**Files:**
- Modify: `SKILL.md` of `analyst/process-model`, `analyst/business-rules`, `analyst/domain-glossary`,
  `architect/interface-spec`, `architect/as-is-architecture`, `architect/solution-concept`, `diagram/setup`,
  `diagram/import`; `docs/superpowers/specs/2026-12-10-diagram-plugin-design.md` ("Default sections" points to the
  new spec); README.md, README.pl.md (diagram paragraph)
- Test: `tests/test_diagram_skill_text.py`, `tests/test_analyst_skill_text.py`, the architect skill-text test file

**Interfaces:**
- Produces: each host skill has one paragraph naming its new table(s), that the check draws the diagram, that the
  diagram is never edited by hand, and its generated files in `Result:`. `domain-glossary` proposes inferred
  relations and asks before writing them (`ASSUMPTION`). `solution-concept` describes variant A (propose `relations`
  and `actors` from an old hand-written diagram, write after confirmation). `diagram:setup` asks
  `diagrams.sections` after `diagrams.pictures`. `diagram:import` describes host write-back and the rename rules.

- [ ] **Step 1: Tests** — one assertion per skill on the key phrases (new table name, "never edit the diagram",
  file names); `test_setup_asks_sections_after_pictures`.
- [ ] **Step 2–4: FAIL, edit texts, PASS.**
- [ ] **Step 5: Commit** `docs(skills): diagram sections in host skills`.

### Task 10: evaluation cases

**Files:**
- Create/modify: `plugins/<p>/evals/<skill>/<case>/` for the eight changed skills
- Test: `tests/test_cases.py`, `tests/test_skills_layout.py`

**Interfaces:**
- Produces: per host skill at least one case where the diagram must be drawn from data, and one where it must not
  pass silently (an inferred relation not confirmed, a crossing without `data-flows`, a message to the provider
  with no contract operation, a hand-written concept diagram that must be kept). `diagram/setup`: one case that
  asks `diagrams.sections`. `diagram/import`: one host write-back case and one `SYS-` rename refusal. Graders follow
  the existing cases (quoted-file runs may give file content instead of writing; accept that wording).

- [ ] **Step 1:** write cases; **Step 2:** `py -3.12 -m pytest -q -p no:cacheprovider tests/test_cases.py tests/test_skills_layout.py` PASS; **Step 3:** commit `test(evals): diagram section cases`.

### Task 11: release

**Files:** manifests (five core plugins, marketplace, `diagram`, `prototype`), `CHANGELOG.md`, README.md,
README.pl.md, `docs/development.md`

- [ ] **Step 1:** merge current `origin/main`; choose the next free versions (Global Constraints).
- [ ] **Step 2:** bump versions, CHANGELOG section listing the six hosts, the setting, import write-back, and
  "awaits evaluation series and owner attestations" for the eight skills.
- [ ] **Step 3:** `py -3.12 scripts/sync_core.py`, full suite, `check_all.py --no-pytest`: no failed rows except
  missing attestations.
- [ ] **Step 4:** commit `release: diagram default sections`.

### Task 12: evaluation series, attestations, PR (needs the owner)

- [ ] Ask the owner to approve an amount; run the series for the eight skills; regrade only after a grader fault
  is shown on outputs; give the owner the attest commands; commit attestations; update CHANGELOG/README with
  results; push; open the PR; merge only when the owner says so.
