# Diagram plugin, stage 4: default diagram sections in the host skills

Status: approved by the owner, 2026-12-14. Extends `2026-12-10-diagram-plugin-design.md` ("Default
sections" and "Suggested order of work", item 4). Where this document is more specific, it wins.

## Intent

Stages 1 to 3 let the owner draw sourced diagrams on purpose, with `/diagram:draw`. Stage 4 makes diagrams a
normal part of the analysis: the skills the owner uses every day draw their own diagram from the tables they
already fill, with no extra step. The owner will use this on the FinTech case after the course meeting of
2026-12-14 and attach the result to the course work (deadline 11.01.2027), so the diagrams must appear from
ordinary work, not from a separate diagram session.

The rule from the plugin design stays: one place for each fact. A diagram reads the host artifact's tables;
it never keeps a copy that can drift.

## Goals

- Six host skills fill a generated diagram section when their check runs:

  | Host skill | Host file | Diagram type |
  |---|---|---|
  | `analyst:process-model` | `knowledge/analysis/processes/PROC-NNN-model.md` | `process` (BPMN as today) plus `PROC-NNN.mmd` and `PROC-NNN.drawio` |
  | `analyst:business-rules` | `knowledge/domain.md` (`states`) | `state-machine`, one per `Object` |
  | `analyst:domain-glossary` | `knowledge/domain.md` (`glossary` + new `relations`) | `domain-model` |
  | `architect:interface-spec` | `knowledge/architecture/interfaces/<slug>.md` | `sequence` |
  | `architect:as-is-architecture` | `knowledge/architecture/as-is.md` | `data-flow` with trust boundaries |
  | `architect:solution-concept` | `knowledge/architecture/concepts/<slug>.md` | `c4-container` |

- New config key `diagrams.sections` (`required`, `suggested`, `off`), asked by `/diagram:setup`.
- `/diagram:import` of a file generated from a host writes the accepted changes back into the host's tables.
- All six in one release (owner, 2026-12-14: "całość naraz").

## Non-goals

- No `.bpmn` import (stage 5). `PROC-NNN.mmd` and `PROC-NNN.drawio` are export-only: `/diagram:import` refuses
  them and says to edit the flow table.
- No import of `sequence` diagrams (not supported since stage 3; unchanged).
- No new diagram types, no new export formats, no changes to standalone diagrams in `knowledge/diagrams/`.
- No diagram for skills outside the table (for example `user-stories`, `requirements-spec`).

## Anti-goals

- A diagram row that is not in the host's tables. The diagram never adds a fact; a missing fact is added to
  the host table, with its source, or it is not drawn.
- A copied table (`nodes`, `edges`) next to the host table that holds the same fact.
- Breaking existing projects: a project with no `diagrams.sections` key and old host files must keep passing
  the gates it passed before (new findings are warnings only).
- Making the five core plugins depend on the optional `diagram` plugin.

## Constraints

- Release: the five core plugins and the marketplace go to the next minor (1.10.0 if main is still at 1.9.0);
  `diagram` goes to 0.4.0 (its `setup` and `import` change); `prototype` gets a patch bump because its vendored
  core changes (builder's call, by the version rule). Version bump plus CHANGELOG in the same PR.
- Every changed `SKILL.md` (the six hosts, `diagram:setup`, `diagram:import`) needs a paid evaluation series and
  a new owner attestation. Paid runs only after the owner approves an amount.
- The core is vendored with `scripts/sync_core.py`; never hand-edit `plugins/*/lib`.
- Python 3.12, no new dependencies. Tests run with `py -3.12 -m pytest -q -p no:cacheprovider`.

## Approaches

- **A. The host's own check script renders the section, from the vendored core.** `analyst_check.py` and
  `architect_check.py` already run on these files; the diagram modules are already in both plugins' `lib`.
  Works without the `diagram` plugin; the same pattern as `process-model` and `bpmn.py` today. Pictures
  (PNG/SVG) only when `diagrams.pictures` is set and a renderer is found. **Chosen by the owner, 2026-12-14.**
- B. The host skill calls the `diagram` plugin's `diagram.py`. One place for rendering, but the core plugins
  would depend on an optional plugin, and with `required` the check would always fail without it. Rejected.
- Rejected in the plugin design already: a separate `<base>-diagram.md`, or a standalone diagram drawn by
  `/diagram:draw`. Both copy facts.

## Design

### Rendering

A new core module `diagram_host.py`:

- `adapter_for(art) -> HostAdapter | None` picks the adapter from the artifact type (`process-model`,
  `domain`, `interface-spec`, `as-is-architecture`, `solution-concept`).
- `HostAdapter.diagrams(art, root) -> list[HostDiagram]`: builds the existing `Diagram` model from the host
  tables. Every node and edge keeps a pointer to the host row it came from (section, row id, line), so check
  findings and import write-back point at the host row.
- `render_host(path, root) -> list[CheckResult]`: for each `HostDiagram`, writes the generated files and the
  Mermaid blocks of the host's diagram section, the same way `diagram.py render` does for a standalone diagram.
  It writes nothing when a check of the model fails (as `bpmn.render`).

`analyst_check.py` and `architect_check.py` call `render_host` after the type checks pass, unless
`diagrams.sections` is `off`. `approve.py` does not render; it only checks (`diagram.section-current`).

### Per host

- **process-model.** BPMN and the Mermaid `diagram` section stay as they are (`bpmn.render`). New: the flow
  table is mapped to a flowchart (steps as nodes, lanes as groups, gateway conditions as edge labels) and
  written as `PROC-NNN.mmd` and `PROC-NNN.drawio` next to the model. No audience split, no new tables.
- **business-rules (`domain.md#states`).** One `state-machine` per distinct `Object` (a `TERM-NNN`). `From`
  `-` is the initial state; a `To` with `(final)` is final; `Event` is the event, `Rule` (a `RULE-NNN`) the
  guard. New section `state-diagrams` in `domain.md`: one Mermaid block per object, headed by the term name.
  No new table.
- **domain-glossary (`domain.md#glossary` + new `relations`).** New section `relations` in `domain.md`:
  `From | Verb | To | Multiplicity | Source`, `From` and `To` are `TERM-NNN`. A relation the agent inferred is
  `ASSUMPTION`. Concepts are only the terms that appear in a relation (a glossary of 80 terms is not drawn
  whole). New section `domain-model-diagram` with one Mermaid block. The skill proposes relations from the
  definitions and asks the user before writing an inferred one.
- **interface-spec.** New sections `participants` (`Id | Kind | Name | Source`, `Kind` is `actor`, `system`
  or `provider`; exactly one `provider`, the system that offers this interface; a `system` or `provider` `Id`
  is a `SYS-NNN` defined in `knowledge/`; builder's call) and `flow` (`# | From | To | Message | Data | Source`). A message to the `provider`
  names an operation of the contract (`operationId` or `METHOD /path`); a message naming no operation of the
  contract is a warning (`diagram.contract-operation`). Generated section `diagram`. Both sections are optional:
  an interface spec without them gets the `diagrams.sections` finding, nothing else.
- **as-is-architecture.** Nodes: `systems` rows (`process`), `data-stores` rows (`store`). Edges:
  `integrations` rows. New section `data-flows`: `Integration | Data | Personal | Source` (one row per
  `IF-NNN`, `Personal` is `personal`, `pseudonymised` or `none`), and new section `boundaries`:
  `Id | Name | Members | Source` (`Members` lists `SYS-`/`SRC-` ids). The existing `diagram.boundary-crossing`
  check applies: an integration that crosses a boundary needs a `data-flows` row. Generated section `diagram`
  with business and technical views. How a data store connects to its system is left to the builder (see
  below).
- **solution-concept.** Nodes: `containers` rows (`container`, or `database` when the technology is a database
  — builder's rule), plus the people and external systems the concept names in a new section `actors`
  (`Id | Kind | Name | Source`, `Kind` is `person` or `external`). New section `relations`:
  `From | To | Label | Data | Personal | Technology | Source`. The existing hand-written `diagram` section
  becomes generated (business and technical views). Components are not drawn (non-goal of the skill already).

  Existing concepts with a hand-written diagram (owner, 2026-12-14, variant A): while a concept has no
  `relations` rows, the check does not render; it keeps the hand-written section and reports a warning that the
  diagram is not generated yet (also under `required`, so old projects keep passing). When the skill next runs
  on such a concept, the agent proposes `relations` and `actors` rows read from the old diagram, each with a
  real source or `ASSUMPTION`, and writes them only after the user confirms. From the first `relations` row on,
  the section is generated and replaces the hand-written one. `arch.diagram` changes: it accepts the generated
  section (two blocks) and keeps its current rule (one block, every container shown) only for a hand-written
  section.

### Files

Generated files sit next to the host file, named after it:

- `PROC-NNN.mmd`, `PROC-NNN.drawio` (no audience split).
- `<base>.business.mmd|drawio` and `<base>.tech.mmd|drawio` for the architecture hosts (`as-is.business.*` in
  `knowledge/architecture/`, `<slug>.business.*` for concepts and interfaces).
- `domain.md` is shared, so its diagrams go to `knowledge/domain-diagrams/`: `TERM-NNN.states.mmd|drawio` per
  object and `domain-model.mmd|drawio`. No audience split (the domain is the business view).
- Pictures (`.png`/`.svg`) next to them when `diagrams.pictures` is on.

### `diagrams.sections`

- `required`: a host file whose diagram section is missing or stale fails `diagram.section-current` (B1).
- `suggested` (default, also when the key is missing): the same finding is a warning.
- `off`: the checks do not render and do not report; existing sections are left as they are.

`/diagram:setup` asks it right after `diagrams.pictures`, explains the three values in one line each, and
writes only that line of `.zavisha/config.yml`. `doctor` reports the value.

A host file with no data for a diagram yet (for example an as-is with no integrations) is not stale: the
section says "no data yet" and the check passes.

### Checks

- The existing model checks (`edge-endpoints`, `orphan-node`, `boundary-crossing`, `state-reachable`,
  `state-exit`, `glossary-term`) run on each host diagram, with findings pointing at the host row.
- New `diagram.section-current`: the section and the generated files match the host tables
  (missing or stale per `diagrams.sections`).
- New `diagram.contract-operation` (warning): see interface-spec.

### Import back into the host

`/diagram:import <file>` recognises a file generated from a host (a marker the writer puts in the `.drawio`
and `.mmd`, naming the host file and diagram). It shows the difference as today and, after consent, writes each
accepted change into the host row the fact lives in, through the adapter: a renamed container changes the
`containers` row; a new relation becomes a new `relations` row with `Source: EDIT-NNN` and an `edits.md` entry,
as for standalone diagrams. A change the host cannot hold (a new node kind the host has no table for, or a
box redrawn in a shape that names another kind: `change kind`, since the host's kind lives in its own table) is
listed and left out.

Renames (builder's call, from the anti-goal against silent changes):

- A name defined in the host file (container, participant, actor, data store) is renamed in its row.
- A state name repeats in `From`/`To` of one table (`domain.md#states`): all rows of that object are renamed
  together, and the difference lists each row.
- A name defined outside the host file (a `SYS-` name in `knowledge/architecture.md`, a glossary `Term`) is not
  written: import lists it and says which skill changes it (`/architect:as-is-architecture`,
  `/analyst:domain-glossary`). Refused: `PROC-NNN.*` (stage 5) and `sequence` (as today).

### Skills

Each host `SKILL.md` gains a short paragraph: what the diagram shows, which new table feeds it, that the check
draws it, and that the diagram is never edited by hand (edit the table, or edit in draw.io and run
`/diagram:import`). The `Result:` line names the generated files. `diagram:setup` gains the question;
`diagram:import` gains the host write-back. The plugin design's "Default sections" table is updated to point
here.

### Evaluation

Each changed skill gets at least one new case that exercises the diagram (a host file with data that must be
drawn, and one with an inferred relation or a crossing without data that must not pass silently). Series and
attestations at release, as in earlier releases.

## Calls made after the builder check

- The as-is host is the single file `knowledge/architecture/as-is.md` (as in the repository).
- `interface-spec` participants gain the kind `provider` (exactly one); `system`/`provider` ids are `SYS-NNN`.
- Import renames: written in the host row when the name is defined there; state renames apply to all rows of
  the object; `SYS-` names and glossary terms are listed and not written.
- `prototype` gets a patch bump (vendored core changes).
- `Rule` in `domain.md#states` holds a `RULE-NNN`.

## Calls made during the build

- The host of a generated `.drawio` is read from a marker on the `<mxfile>` root, then from a marker on the
  `<diagram>` page (draw.io Desktop may drop the first on save), then from the file's place and name, confirmed
  through the host's adapter.
- Import writes a new box as a new host row (next free id, other cells `TBD`, `Source: EDIT-NNN`) when the host
  has a table for its kind; a box whose fact lives outside the host (a `SYS-` system, a glossary term) is listed.
- Removed or reconnected edges, moved boxes and group changes are listed, never written (no silent deletion).
  While any change is listed and not written, the import is not recorded, so render keeps refusing to overwrite
  the file until the table matches it or the user deletes the `.drawio`.
- A kind change (a box redrawn in a shape that names another kind, 1.10.0's shape-as-kind) is listed and not
  written, as a removal is: the kind lives in the host's own table (Kind, Technology, the flow's step type).
  The check compares shapes too, so such an edit makes the file stale, also in the export-only `PROC-NNN.drawio`.
- An approved host is never written: no host text, no generated files and no missing pictures until a new draft
  version.
- While a concept keeps a hand-written `diagram` section, the files the check once generated for it are removed,
  each view only when its `.mmd` and `.drawio` still carry the host marker and read as the same diagram; a view
  holding edits is kept and named in a warning.
- `diagram.section-current` as a warning does not take the verdict from the approval gate (`approval`); as a
  failure under `required` it does.
- An old process model with empty `Source` cells is still drawn under `suggested`, with a warning per flow row.
- Several first transitions of one object are drawn from one initial point, each with its event; no state is
  added. One object's broken table does not stop the other diagrams of `domain.md`.
- Data stores and the flows into them appear in both views of the as-is diagram.
- An approved host is never redrawn: when its diagram would change, nothing is written and `diagram.render` warns
  that a new draft version is needed (`diagram.section-current` keeps reporting the stale section).
- A row whose `Source` is `EDIT-NNN` passes `arch.source` with a warning, so the diagram is still drawn; the warning
  holds approval until the source is replaced with a real one or `ASSUMPTION`.
- Under `suggested`, a stale generated concept diagram is reported only by `diagram.section-current`, not by
  `arch.diagram`.

## Left to the builder

- The flowchart layout of `PROC-NNN.drawio` and how gateways look.
- How a data store connects to its system in as-is (a `Owner`/system column, an integration, or a group).
- The rule for `container` vs `database` in solution-concept.
- The exact marker that ties a generated file to its host.
- The wording of findings and of the "no data yet" line.
- `domain.md` is rendered by both `analyst_check.py` and `architect_check.py` (both plugins ship it).
- `diagram.section-current` lives in the shared `check_artifact` path, so B1 sees it without rendering.
- `process_model.py` stays; the PROC flowchart files are written by the check script.
