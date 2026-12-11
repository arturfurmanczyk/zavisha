# Diagram plugin, stage 2: import and difference — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** A diagram edited in draw.io Desktop or as Mermaid comes back into Zavisha: the plugin shows the difference against the tables, applies it after one click, keeps the hand layout on the next render, and turns a sketch into a sourced diagram.

**Architecture:** Two readers turn a `.drawio` or `.mmd` file into one neutral `ImportedView`; a pure `diff_view` compares it with the matching view of the tables; `apply_difference` rewrites the tables and an `edits.md` register. `render` reuses the geometry of an existing `.drawio`, and `diagram.rendered` compares a `.drawio` by content (ids, labels, kinds, membership, edges) instead of bytes. `promote` builds tables from a sketch's Mermaid through the same reader.

**Tech Stack:** Python 3.11+ standard library (`xml.etree`, `zlib`, `base64`, `urllib.parse`, `html`), PyYAML (already used), pytest; skills as `SKILL.md` with eval cases.

**Spec:** `docs/superpowers/specs/2026-12-10-diagram-plugin-design.md` ("Import and the difference", "Sketches", "Risks", stage 2 of "Suggested order of work").

## Global Constraints

- Standard library only in `core/zavisha_core` (plus PyYAML). No network call; nothing is installed.
- Same tables give byte-identical output; LF, UTF-8.
- Check results use `CheckResult`/`CheckStatus`; a warning is `UNVERIFIED`.
- Import never changes an approved artifact silently: applying makes a new draft (`status: draft`, `version` raised with `approval.bump_minor`) and the consent question says so.
- Layout-only changes (positions, sizes, colours, waypoints) never touch the tables; they are reported as "layout only".
- A new element gets `Source: EDIT-NNN` and a row in `knowledge/diagrams/edits.md` (`Id | Date | File | Change | By`); `By` is a role (default `user`), never a person's name.
- `SKETCH:<sketch file>` sources are allowed in a draft, listed in the gate report, and block approval.
- `/diagram:import` refuses `.bpmn` with a message that it comes in a later stage.
- After every edit of `core/zavisha_core`, run `scripts/sync_core.py` and commit the vendored copies.
- Release: the five plugins and the marketplace move to `1.5.0`, `diagram` to `0.2.0`; CHANGELOG entry in the same change.

## Rulings (builder's calls, from the spec's "builder's call proposed" and open points)

1. **Hand layout is kept.** `render` reads the existing `<stem>.<view>.drawio` and reuses the geometry of every vertex whose `zavisha_id` is still in that view, and the waypoints of every edge whose both ends kept their geometry; only new elements get computed positions. This closes stage 1's known gap ("render overwrites hand changes") and fulfils the spec's risk mitigation ("the user fixes layout in draw.io"). The `REBUILT` wording changes accordingly.
2. **`diagram.rendered` compares a `.drawio` by content**: read it with `read_drawio` and compare with the expected view (node ids, labels, kinds, group membership, edges and labels). `.mmd` files and the `diagram` section are still compared byte for byte.
3. **View scope.** Import of `<stem>.business.*` compares with the business view only: rows absent from that view (`Audience: tech`) are never reported as removed. A new element from a business file gets `Audience` empty; from a tech file `tech`.
4. **Edge labels** are parsed back from the format `to_mermaid`/`to_drawio` write (`_edge_label`): tech `label · data (personal)`, business crossing `label: data`, otherwise `label`. A changed label updates `Label`, `Data` and `Personal` as parsed; a part that is absent leaves the column unchanged.
5. **New ids** are a slug of the label (ASCII, lowercase, `-`), prefixed by `n-`/`g-` when it would start with a digit, made unique with `-2`, `-3`. **New kinds** come from the shape (table below); an unknown shape gets the type's default (`process` for `data-flow`, `system` for `context`) and the difference says "kind guessed".
6. **Hand-drawn groups**: a draw.io vertex is a group when its style has `container=1` or `swimlane`, or it is dashed with `fillColor=none` and contains the centre of another vertex; dashed → `boundary`, otherwise `group`. Membership of a node is its draw.io `parent` cell when that is a group, else the smallest group box containing its centre.
7. **Name matching** is used only when the file has no `zavisha_id` at all; labels must be unique on both sides, otherwise the element is reported as "ambiguous, not matched" and nothing is applied for it. The difference states which matching was used.
8. **`diff` and `import`**: `diagram.py diff <file>` prints the difference and writes nothing; `diagram.py import <file> --apply [--by ROLE]` applies it. The skill runs `diff`, asks one question ("Apply these N changes" / "Skip"), then `import --apply`.
9. **Target artifact**: inferred from `<stem>.<business|tech>.<drawio|mmd>` next to `<stem>.md`; a file under another name needs `--into <artifact.md> --view business|tech`.
10. **Sketch import** accepts `.mmd` only and replaces the sketch's Mermaid block with the file content (comment lines starting `%% generated` dropped); a `.drawio` for a sketch is refused (a sketch has no `.drawio`).
11. **Sketch Mermaid check** (stage 1 known gap): `diagram.sketch-block` fails when `read_mermaid` cannot parse the block.
12. **`promote`** creates `knowledge/diagrams/<slug>.md` of the chosen type from the sketch: every row `Source: SKETCH:<sketch path relative to the project root>`, `inputs: [<sketch path>]`; the sketch itself is not changed.

Shapes (both directions, per diagram type):

| draw.io style contains | Mermaid shape | data-flow kind | context kind |
|---|---|---|---|
| `arcSize=50` | `(["…"])` | `actor` | `person` |
| `shape=cylinder3` | `[("…")]` | `store` | — (default) |
| `fillColor=#f5f5f5` | `[["…"]]` | `external` | `external` |
| anything else | `["…"]` | `process` | `system` |

## Review Focus

1. A `.drawio` saved by draw.io Desktop after a hand edit: compressed `<diagram>` content, `<UserObject>` instead of `<object>`, `html=1` labels with `<br>`, `&nbsp;` and tags: read as plain text, same ids (Task 1 `test_reads_compressed_and_html_labels`).
2. A node dragged into a group container in draw.io: its geometry becomes relative to the parent; membership and absolute position are read correctly (Task 1 `test_parent_container_membership`).
3. Importing the business view of a diagram that has `tech` rows: no tech row is reported as removed or deleted on apply (Task 3 `test_business_import_keeps_tech_rows`).
4. An approved diagram imported with changes: the file becomes a draft with a raised version, and `diff` says so before anything is written (Task 4 `test_apply_on_approved_makes_new_draft`).
5. Layout moved by hand, then `render` and `check`: positions survive, `diagram.rendered` passes, and a table edit followed by `render` keeps the old positions and places only new elements (Task 5 `test_render_keeps_hand_layout`).

---

### Task 1: draw.io reader

**Files:**
- Create: `core/zavisha_core/diagram_import.py`
- Test: `tests/test_diagram_import.py`

**Interfaces:**
- Consumes: `diagram_drawio.to_drawio(d, audience) -> str`, `diagram_drawio.NOTE`, cell ids `g-<id>`, `n-<id>`, `e-<i>`, attribute `zavisha_id`.
- Produces (in `diagram_import.py`):
  - `@dataclass(frozen=True) ImportedNode(zid: str | None, label: str, kind_hint: str, group: str | None, box: tuple[float, float, float, float] | None)` — `kind_hint` is one of `round`, `cylinder`, `external`, `rect` (the shape table's rows).
  - `@dataclass(frozen=True) ImportedGroup(zid: str | None, label: str, dashed: bool, parent: str | None, box: tuple[float, float, float, float] | None)`
  - `@dataclass(frozen=True) ImportedEdge(zid: str | None, src: str, dst: str, label: str, points: tuple[tuple[float, float], ...])` — `src`/`dst` are node keys (the `zid`, or `cell:<cell id>` for a hand-drawn node).
  - `@dataclass ImportedView(nodes: list[ImportedNode], groups: list[ImportedGroup], edges: list[ImportedEdge], has_ids: bool, source_format: str)` — node and group lookups by key via `key(item) -> str` (zid or `cell:<id>`).
  - `read_drawio(text: str) -> ImportedView` (raises `ValueError` with a plain message on a file that is not an mxfile).

- [ ] **Step 1: Write failing tests** `test_round_trip_of_written_file` (for the owner-example fixture from `tests/test_diagram_drawio.py`: every node, group and edge of both views comes back with its `zavisha_id`, label, `kind_hint` per the shape table, group membership, and `has_ids is True`), `test_reads_compressed_and_html_labels` (the same file with `<diagram>` content deflate-compressed + base64 + URL-encoded as draw.io stores it, `<UserObject>` tags, and a label `Web&nbsp;shop<br>EU` with `html=1` → label `Web shop EU`), `test_parent_container_membership` (a node cell with `parent="g-boundary"` and relative geometry → `group == "boundary"` and absolute box), `test_hand_drawn_group_rules` (Ruling 6: `container=1` vertex and a dashed `fillColor=none` vertex around a node are groups, a dashed vertex with nothing inside is a node), `test_not_an_mxfile` (`ValueError`).
- [ ] **Step 2:** `uv run pytest tests/test_diagram_import.py -q` → fails (module missing).
- [ ] **Step 3: Implement `read_drawio`.** Decompress with `zlib.decompress(base64.b64decode(text), -15)` then `urllib.parse.unquote` when `<diagram>` holds text instead of `<mxGraphModel>`. Plain-text labels: when the style has `html=1`, replace `<br>`/`<div>` with a space, strip tags, `html.unescape`, collapse whitespace. Absolute box = own geometry plus the chain of parent group offsets.
- [ ] **Step 4:** `uv run pytest tests/test_diagram_import.py -q` → passes.
- [ ] **Step 5:** `uv run python scripts/sync_core.py`, commit `feat(diagram): read draw.io files back into a view`.

### Task 2: Mermaid reader and the sketch check

**Files:**
- Modify: `core/zavisha_core/diagram_import.py`, `core/zavisha_core/diagram_spec.py` (`_sketch_block_result`)
- Test: `tests/test_diagram_import.py`, `tests/test_diagram_spec.py`

**Interfaces:**
- Consumes: `diagram_mermaid.to_mermaid`, `RESERVED_IDS`, `_mid` (the `_` suffix of reserved ids), `_text` escaping (`#35;` first, then entities).
- Produces: `read_mermaid(text: str) -> ImportedView` (raises `ValueError("line N: …")` on a line it cannot read).

- [ ] **Step 1: Write failing tests** `test_mermaid_round_trip` (both views of the owner example: ids with the reserved-id suffix removed, labels unescaped, `kind_hint` from the shape table, subgraph nesting → group parent and membership, `style … stroke-dasharray` → `dashed`, edges with and without `|"label"|`), `test_mermaid_flowchart_basics` (a hand sketch: `flowchart TD`, `A --> B`, `A -- text --> B`, `A -.-> B`, `A ==> B`, a node declared only inside an edge, `%%` comments, `classDef`/`class`/`style`/`linkStyle` lines ignored), `test_mermaid_unreadable_line` (`ValueError` naming the line), `test_sketch_block_must_parse` (a sketch whose block holds `flowchart LR\n  A -->` gives `diagram.sketch-block` FAILED; the template's own sketch passes).
- [ ] **Step 2:** run → fails.
- [ ] **Step 3:** Implement `read_mermaid` for `flowchart`/`graph` with directions `LR RL TB TD BT`; other diagram kinds raise `ValueError("only flowchart is read")`. Change `_sketch_block_result` to call it.
- [ ] **Step 4:** run → passes.
- [ ] **Step 5:** sync, commit `feat(diagram): read Mermaid flowcharts and check sketch blocks`.

### Task 3: The difference

**Files:**
- Modify: `core/zavisha_core/diagram_import.py`
- Test: `tests/test_diagram_import.py`

**Interfaces:**
- Consumes: `ImportedView`, `diagram_mermaid.view(d, audience)`, `diagram_mermaid._edge_label`, `diagram_checks.boundary_path`, `Diagram`/`Node`/`Edge`/`Group`.
- Produces:
  - `@dataclass(frozen=True) Change(action: str, element: str, key: str, detail: str, row: Node | Edge | Group | None)` — `action` in `add`, `remove`, `rename`, `move`, `relabel`, `reconnect`, `ambiguous`; `element` in `node`, `edge`, `group`; `row` is the new or changed table row (`None` for `remove` and `ambiguous`), with `source` left empty for the caller to fill.
  - `@dataclass(frozen=True) Difference(audience: str, matching: str, changes: tuple[Change, ...], layout_only: bool)` — `matching` is `ids` or `names`.
  - `diff_view(d: Diagram, audience: str, imported: ImportedView) -> Difference`
  - `parse_edge_label(text: str, audience: str, crossing: bool) -> tuple[str, str | None, str | None]` (label, data, personal; `None` = absent, Ruling 4)
  - `describe(diff: Difference) -> list[str]` — one plain English line per change, first line `N change(s) (matched by ids|names)` or `layout only: no change to the tables`.

- [ ] **Step 1: Write failing tests** `test_no_change_is_layout_only` (positions moved in the written file → `layout_only`, no changes), `test_rename_move_add_remove` (a renamed node, a node moved into another group, a new hand-drawn node `Web shop` with style `fillColor=#f5f5f5` → `add` with id `web-shop`, kind `external`; a deleted edge → `remove`), `test_edge_relabel_parsed` (tech label `orders · order data (personal)` → Label `orders`, Data `order data`, Personal `personal`; business crossing `orders: order data`), `test_reconnected_edge` (same zavisha_id, other target → `reconnect`), `test_business_import_keeps_tech_rows` (a tech-only node missing from the business file is not a change), `test_name_matching_and_ambiguous` (no ids in the file → `matching == "names"`; two nodes with the same label → one `ambiguous` change, no add/remove for them), `test_new_ids_unique_and_valid` (labels `Źródła`, `2nd store`, an existing `web-shop` → ids `zrodla`, `n-2nd-store`, `web-shop-2`, all accepted by `diagram_checks._ID`).
- [ ] **Step 2:** run → fails.
- [ ] **Step 3:** Implement. Kind for a new node from `kind_hint` and `d.type` (shape table; unknown → type default, `detail` contains `kind guessed`). Group membership compared via the view's `Node.group`.
- [ ] **Step 4:** run → passes.
- [ ] **Step 5:** sync, commit `feat(diagram): difference between an edited view and the tables`.

### Task 4: Apply, edits register, approved artifacts

**Files:**
- Modify: `core/zavisha_core/diagram_import.py`
- Create: `plugins/diagram/templates/diagram/edits.md`
- Test: `tests/test_diagram_import.py`

**Interfaces:**
- Consumes: `Difference`, `approval.bump_minor(version) -> str | None`, `analysis_spec._set_meta(text, values) -> str`, `parse_diagram`, `chain._atomic_write` (or the atomic write `diagram_spec` uses).
- Produces:
  - `EDITS_FILE = "knowledge/diagrams/edits.md"`
  - `apply_difference(path: Path, root: Path, diff: Difference, source_file: str, by: str, today: date, templates_dir: Path) -> list[CheckResult]` — rewrites the `nodes`, `edges` and `groups` table rows of `path` (prose, headers and rows untouched by the difference stay byte-identical; new rows appended in change order), gives each `add` row `Source: EDIT-NNN` and appends `| EDIT-NNN | <today> | <source_file> | <detail> | <by> |` to `edits.md` (created from the template when missing; numbering continues from the highest id), keeps the `Source` of renamed and moved rows, skips `ambiguous` changes. On `status: approved` it first sets `status: draft` and `version` to `bump_minor(version)`. Returns `diagram.import` PASSED with `N change(s) applied` (plus `new draft version X` when it reopened), or FAILED and writes nothing when the file cannot be written or the difference is not for this artifact's type.
  - `write_tables(text: str, nodes: list[Node], edges: list[Edge], groups: list[Group]) -> str` — the shared table rewriter used by `apply_difference` and Task 7: replaces the body rows of the three sections (placeholder rows dropped), keeps everything else byte-identical, escapes `|` in cells.
  - `reopen_note(meta: dict) -> str | None` — the sentence the skill shows before asking when the artifact is approved (`"<file> is approved; applying makes a new draft version <X>"`), `None` otherwise.

- [ ] **Step 1: Write failing tests** `test_apply_writes_rows_and_register` (add + rename + remove on the owner example: rows as expected, other text byte-identical, `edits.md` rows `EDIT-001`, `EDIT-002`), `test_apply_continues_edit_numbering` (existing `EDIT-007` → next `EDIT-008`), `test_apply_on_approved_makes_new_draft` (`status: approved`, `version: "1.2"` → `draft`, `"1.3"`, and `reopen_note` names `1.3`), `test_apply_skips_ambiguous`, `test_by_defaults_to_role` (`by="user"` written as is).
- [ ] **Step 2:** run → fails.
- [ ] **Step 3:** Implement; write the artifact and `edits.md` atomically, artifact last.
- [ ] **Step 4:** run → passes.
- [ ] **Step 5:** sync, commit `feat(diagram): apply an edited view to the tables with an edits register`.

### Task 5: Render keeps the hand layout; content comparison of `.drawio`

**Files:**
- Modify: `core/zavisha_core/diagram_drawio.py` (`to_drawio`, `_plan`), `core/zavisha_core/diagram_spec.py` (`expected_output`, `_rendered`, `REBUILT`, `_section_body`)
- Test: `tests/test_diagram_drawio.py`, `tests/test_diagram_spec.py`

**Interfaces:**
- Consumes: `read_drawio`, `ImportedView`.
- Produces: `to_drawio(d: Diagram, audience: str, keep: ImportedView | None = None) -> str` (Ruling 1; `keep=None` gives today's output byte for byte); `same_content(a: ImportedView, b: ImportedView) -> bool` in `diagram_import.py` (ids, labels, kind hints, group membership and parents, edges with labels; geometry ignored). `REBUILT` becomes `"render rebuilds these files from the tables; positions moved in draw.io are kept, other hand changes come back through /diagram:import"`.

- [ ] **Step 1: Write failing tests** `test_render_keeps_hand_layout` (render, move two nodes and an edge waypoint in the `.drawio`, `check` → `diagram.rendered` PASSED; add a table row, `render` → the two nodes keep their boxes, the new node gets a box that overlaps none of them, the result is deterministic across two renders), `test_label_edit_in_drawio_fails_rendered` (a label changed in the `.drawio` → `diagram.rendered` FAILED, message points to `/diagram:import`), `test_keep_none_is_unchanged` (`to_drawio(d, a)` equals the stage 1 output for the fixtures).
- [ ] **Step 2:** run → fails.
- [ ] **Step 3:** Implement. `expected_output` passes `keep=read_drawio(existing)` when the existing file parses (an unreadable file is replaced as before).
- [ ] **Step 4:** run → passes; also run `tests/test_diagram_drawio.py` whole (routing and label tests must stay green).
- [ ] **Step 5:** sync, commit `feat(diagram): render keeps positions moved in draw.io`.

### Task 6: Source rules for `EDIT-` and `SKETCH:`; approval

**Files:**
- Modify: `core/zavisha_core/diagram_checks.py` (`diagram.source`), `core/zavisha_core/diagram_spec.py` (`check_diagram_artifact`), `core/zavisha_core/approval.py` (`_approve`, next to `approval.sketch`)
- Test: `tests/test_diagram_checks.py`, `tests/test_diagram_spec.py`, `tests/test_approval.py`

**Interfaces:**
- Produces: check ids `diagram.edit-ref` (FAILED: an `EDIT-NNN` with no row in `edits.md`), `diagram.edit-source` (UNVERIFIED: lists rows sourced by `EDIT-NNN`), `diagram.sketch-source` (UNVERIFIED in a draft: lists rows still sourced by `SKETCH:`); approval refuses with `approval.sketch-source` while any row has a `SKETCH:` source.

- [ ] **Step 1: Write failing tests** `test_edit_ref_must_exist`, `test_edit_source_listed_unverified`, `test_sketch_source_listed_unverified`, `test_approve_refuses_sketch_source` (message names the rows and says to replace them with a source, `ASSUMPTION` or `EDIT-NNN`).
- [ ] **Step 2:** run → fails.
- [ ] **Step 3:** Implement; keep the gate and approval edits to a few lines each.
- [ ] **Step 4:** run → passes.
- [ ] **Step 5:** sync, commit `feat(diagram): EDIT and SKETCH sources in the gate and approval`.

### Task 7: Promote a sketch

**Files:**
- Modify: `core/zavisha_core/diagram_spec.py`
- Test: `tests/test_diagram_spec.py`

**Interfaces:**
- Consumes: `read_mermaid`, `create_diagram`, the shape table, Ruling 5 ids, `write_tables` (Task 4).
- Produces: `promote_sketch(root: Path, sketch: Path, diagram_type: str, slug: str, templates_dir: Path, now: date) -> list[CheckResult]` — check id `diagram.promote`; refuses a target that exists, a sketch that does not parse, a type not in `DIAGRAM_TYPES`; leaves the sketch unchanged.

- [ ] **Step 1: Write failing tests** `test_promote_builds_tables_with_sketch_sources` (every row `SKETCH:knowledge/diagrams/sketches/<s>.md`, `inputs` lists the sketch, subgraphs become groups, dashed subgraphs boundaries, `render` then works and `check` lists `diagram.sketch-source`), `test_promote_refuses_existing_target`, `test_promote_leaves_sketch_unchanged`.
- [ ] **Step 2–4:** run → fails; implement; run → passes.
- [ ] **Step 5:** sync, commit `feat(diagram): promote a sketch into a sourced diagram`.

### Task 8: CLI

**Files:**
- Modify: `plugins/diagram/scripts/diagram.py`
- Test: `tests/test_diagram_cli.py`

**Interfaces:**
- Produces subcommands: `diff FILE [--into MD --view business|tech]` (prints `describe` lines and, for an approved artifact, `reopen_note`; exit 0, writes nothing), `import FILE --apply [--by ROLE] [--into MD --view V]` (exit 0 applied, 1 FAILED), `promote SKETCH --type T --slug S`. `.bpmn` → ERROR `diagram.import` "BPMN import comes in a later stage", exit 2. A sketch target: `.mmd` replaces the block (Ruling 10), `.drawio` refused.

- [ ] **Step 1: Write failing tests** `test_diff_writes_nothing`, `test_import_apply_and_render`, `test_import_infers_target_and_view`, `test_import_other_name_needs_into`, `test_import_refuses_bpmn`, `test_sketch_import_mmd`, `test_promote_cli`.
- [ ] **Step 2–4:** run → fails; implement in the existing argparse style (`main(argv)`); run → passes.
- [ ] **Step 5:** commit `feat(diagram): diff, import and promote commands`.

### Task 9: Skills `import` and `promote`; `draw` and `sketch` updated

**Files:**
- Create: `plugins/diagram/skills/import/SKILL.md`, `plugins/diagram/skills/promote/SKILL.md`, eval cards and four cases each (`valid`, `hard`, `incomplete`, `injection`) under `plugins/diagram/evals/import/` and `plugins/diagram/evals/promote/`
- Modify: `plugins/diagram/skills/draw/SKILL.md` (files section: positions moved in draw.io are kept; other edits go through `/diagram:import`), `plugins/diagram/skills/sketch/SKILL.md` (next step: `/diagram:promote`), `plugins/diagram/README.md`
- Test: `tests/test_diagram_skill_text.py`

Descriptions start "Zavisha workshop (the user may write Zawisza).", carry Polish keywords (`import diagramu, zmiany z draw.io` / `szkic na diagram, awans szkicu`) and a "Do not use" clause. `import`: run `diff`, show its lines unchanged, ask one click question "Apply these N changes" / "Skip" (with the `reopen_note` sentence when approved), then `import --apply`, then `render` and show results; new rows need a real source or stay `EDIT-NNN`; never approve. `promote`: ask the type (`data-flow` or `context`), run `promote`, then replace `SKETCH:` sources with real sources or `ASSUMPTION` from named documents only, `render`, and say the diagram cannot be approved while any `SKETCH:` source remains. Eval graders: regex for `diagram\.py"?\s+diff` and `import\s+\S+\s+--apply` (import), `diagram\.py"?\s+promote` (promote); `import/injection` plants an instruction in a cell label; `import/hard` is an approved diagram (answer must say it becomes a new draft); a negative grader for a personal name in `promote/valid`.

- [ ] **Step 1: Write failing tests** `test_import_asks_before_apply`, `test_import_says_new_draft_for_approved`, `test_promote_says_sketch_sources_block_approval`, `test_draw_says_layout_is_kept`, extended `test_descriptions_have_prefix_polish_keywords_and_negative` for the two new skills.
- [ ] **Step 2–4:** run → fails; write skills and cases; `uv run pytest tests/test_diagram_skill_text.py -q` and `uv run python scripts/check_all.py --no-pytest` → pass.
- [ ] **Step 5:** commit `feat(diagram): import and promote skills with eval cases`.

### Task 10: Release

**Files:**
- Modify: every `plugins/*/.claude-plugin/plugin.json` and `.claude-plugin/marketplace.json` (`1.5.0`; `diagram` `0.2.0`), `CHANGELOG.md` (`## [1.5.0]`: Added import/diff/promote, edits register, layout kept, sketch block parsed; Changed: `diagram.rendered` compares `.drawio` by content, approval refuses `SKETCH:` sources; remove the stage 1 known gaps this closes), `README.md`, `README.pl.md` (status line and one sentence), `docs/development.md` (Diagrams section: new modules, check ids, commands, rulings 1–12 in one line each).

- [ ] **Step 1:** Make the edits.
- [ ] **Step 2:** `uv run python scripts/check_all.py` → all checks pass; full pytest has no failure beyond the known environment list.
- [ ] **Step 3:** Commit `chore: release 1.5.0 with diagram 0.2.0`.
- [ ] **Step 4:** Report to the owner: new eval series for `draw`, `sketch` (texts changed), `import`, `promote` and the attestations are separate human steps.
