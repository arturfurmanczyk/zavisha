# Diagram plugin

Status: proposed, 2026-12-10.

## Why

The owner wants to ask Zavisha for a diagram of a topic and get something they can show: to business people
(a process, the context, how data flows, the life of an order), to the development team, or to a tech lead in
an architecture talk. Today two skills already draw: `process-model` (BPMN file plus Mermaid, generated from a
flow table by `core/zavisha_core/bpmn.py`) and `solution-concept` (a C4 or flowchart Mermaid block written by
the agent). Everything else (data flows, state machines, domain models, sequences) is missing, there is no
quick sketch, a diagram cannot be edited by hand and brought back, and nothing produces a picture to paste
into a presentation or an email.

The owner's example of what they mean is a data flow with a trust boundary: a dashed frame "our server",
boxes and arrows inside, one arrow leaving the frame to an external language model. That kind is added to
the catalogue as `data-flow`.

## Goals

- One plugin, `diagram`, that draws on request, in two kinds:
  - **sketch**: quick, from a conversation or one document, written as Mermaid, labelled as a sketch without
    sources. It can be shown, never approved or published.
  - **sourced**: generated from tables in `knowledge/`, every element with a source or an `ASSUMPTION`,
    checked by the B1 gate like every other artifact.
- Two audiences per sourced diagram: a **business** view and a **technical** view of the same model (the
  technical one shows data, protocols, technical-only elements; the business one hides them).
- Diagram types: `process` (the existing BPMN flow, reused), `data-flow` (with trust boundaries), `context`,
  `state-machine`, `domain-model`, `sequence`, `c4-container`.
- Files to take to other tools and bring back: Mermaid `.mmd`, draw.io `.drawio`, BPMN `.bpmn` (processes
  only, as today), and, when a renderer is installed, `.svg` and `.png`. These cover the tools the owner
  named: draw.io and Lucid read `.drawio` and Mermaid; Camunda, Bizagi, Enterprise Architect and Visual
  Paradigm read BPMN 2.0; Visio is reached through draw.io's `.vsdx` export; slides and email take PNG/SVG.
  No other format (JSON, PlantUML, Excalidraw, XMI) until a concrete consumer asks for it (owner,
  2026-12-10).
- Pictures are set up at install time: `/diagram:setup` asks once whether the user wants PNG/SVG, says what
  for and what it needs, and offers the install command when the renderer is missing (owner, 2026-12-10).
- Import of an edited file: Zavisha reads it, shows the difference against the tables, and applies it only
  after the user agrees.
- Diagrams as a standard part of some artifacts: a `diagram` section that these skills fill by default (see
  "Default sections").

## Non-goals

- No live connection to draw.io, Lucid, Miro, FigJam or any other diagram service in this plugin. The
  exchange is through files. (Decided by the owner on 2026-12-10.)
- No sending of diagrams to Jira or ClickUp. Attaching a PNG to a tracker item is a later extension of the
  `publish` plugin, under its plan/consent/ledger rules, designed separately.
- No full UML. Only the five UML-like views above (state machine, domain model as a class diagram, sequence;
  activity is covered by BPMN; use cases stay in `user-stories`).
- No pixel-perfect layout engine. Layout is good enough to read and is fixed by hand in draw.io if needed.

## Anti-goals

- A sourced diagram that shows an element no source or assumption supports. Same rule as the flow table:
  never invent a step, a system or a data flow.
- An import that silently changes the knowledge base. Every change from an edited file is shown first and
  accepted by the user.
- Any diagram content sent to an outside service as a side effect of drawing or rendering (no public kroki.io,
  no mermaid.ink). Rendering is local or not at all.
- Personal names in any diagram, sketches included (the standing rule applies).

## Approaches

- **A. Tables as the source.** Every diagram is a set of tables in a Markdown artifact (nodes, edges,
  boundaries; type-specific tables for states and messages). Python generates Mermaid and draw.io from the
  tables, reads edited files back and computes the difference. Pros: checks, deterministic output, the same
  pattern as `bpmn.py`. Cons: the most code.
- **B. Mermaid as the source.** The agent writes Mermaid directly; draw.io import of Mermaid does the rest.
  Little code, but no checks, no reliable difference after a hand edit, output varies between runs.
- **C. Mixed.** Sketches follow B, sourced diagrams and default sections follow A.

**Chosen: C** (owner, 2026-12-10). A sketch needs speed, not discipline; a sourced diagram must keep the
discipline. `bpmn.py` already proves pattern A.

## Design

### Plugin and skills

New plugin `plugins/diagram` (listed in `.claude-plugin/marketplace.json`, its own `plugin.json`, a `lib/`
copy of `zavisha_core` made by `scripts/sync_core.py`, like the others). Skills:

| Skill | Does |
|---|---|
| `/diagram:sketch <topic>` | Writes a sketch from the conversation or one named document. |
| `/diagram:draw <type> <subject>` | Creates or updates a sourced diagram from `knowledge/`, renders all files. |
| `/diagram:import <file>` | Reads an edited `.drawio`, `.mmd` or `.bpmn`, shows the difference, applies it after consent. |
| `/diagram:promote <sketch>` | Turns a sketch into a sourced diagram: tables are created, every row starts with `Source: SKETCH:<file>` and must get a real source, an `ASSUMPTION` or an `EDIT-NNN` before it can be approved. |

Rendering is a script, `scripts/diagram.py` (`render`, `import`, `diff`, `check`), called by the skills and by
other plugins' skills for their default sections. Python decides; the agent fills tables and runs commands, as
in the other plugins.

### The model (sourced diagrams)

A sourced diagram is a Markdown artifact with frontmatter like every other (`layer`, `status`,
`ai_generated`, `sources`, `inputs`) plus `diagram_type`. Tables (all with a `Source` column, same reference
rules as elsewhere):

- `nodes`: `Id | Kind | Name | Group | Audience | Source`. `Kind` depends on the type (for `data-flow`:
  `actor`, `process`, `store`, `external`; for `context`: `person`, `system`, `external`; for `c4-container`:
  `person`, `container`, `database`, `external`). `Audience` is `all` or `tech`.
- `edges`: `From | To | Label | Data | Audience | Source`. `Data` names what travels (for `data-flow`
  required on an edge that crosses a boundary, together with whether it holds personal data:
  `personal`, `pseudonymised`, `none`).
- `groups`: `Id | Name | Kind | Parent | Source`, `Kind` is `boundary` (trust boundary, dashed frame) or
  `group` (visual grouping, like the "privacy gate" box in the owner's example).
- `state-machine` uses `states` (`Id | Name | Final | Source`) and `transitions`
  (`From | Event | Guard | To | Source`) instead of nodes and edges.
- `sequence` uses `participants` and `messages` (`# | From | To | Message | Data | Source`).
- `domain-model` uses `concepts` (names must exist in the glossary) and `relations`
  (`From | Verb | To | Multiplicity | Source`); a relation inferred by the agent is an `ASSUMPTION`.
- `process` keeps the existing flow table and `bpmn.py`; the diagram plugin only adds the new export
  formats for it. `PROC-NNN.bpmn` keeps its name and there is no audience split for processes (a BPMN
  process is already the business view; builder's call proposed), so existing projects and `bpmn.render` do
  not change. The new files are `PROC-NNN.mmd` and `PROC-NNN.drawio`.

### Audiences

The business view drops rows with `Audience: tech` and the `Data` labels except on boundary crossings (those
stay, in plain words). The technical view shows everything. Both views are generated every time, as two
Mermaid blocks in the artifact's `diagram` section and as two file sets.

### Files and where they live

Sourced diagrams of a skill live next to that skill's artifact (for example
`knowledge/analysis/processes/PROC-001-model.md` with `PROC-001.bpmn` next to it, as today). Stand-alone
sourced diagrams live in `knowledge/diagrams/<slug>.md`. Sketches live in `knowledge/diagrams/sketches/`.
Generated files sit next to their source, named `<base>.business.<ext>` and `<base>.tech.<ext>`:

| Format | Made by | Opens in |
|---|---|---|
| `.mmd` | Python (sourced) or the agent (sketch) | VS Code, GitHub, Lucid and draw.io Mermaid import |
| `.drawio` | Python, standard library, layered layout like `bpmn.py` | draw.io Desktop, Lucid draw.io import |
| `.bpmn` | existing `bpmn.py` | Camunda Modeler, bpmn.io |
| `.svg`, `.png` | draw.io Desktop export of the `.drawio` file, else `mmdc`; only when installed and `diagrams.pictures` is not `off` | anything |

Generated files carry a "generated, do not edit here; edit and use /diagram:import" note where the format
allows (an XML comment, a Mermaid `%%` comment). Every element in `.drawio` carries its table id
(`zavisha_id` attribute on the cell) so import can match it.

### Import and the difference

`diagram.py import <file>` parses the file into the same model and compares it with the tables: added,
removed and renamed nodes and edges, moved group membership. Layout-only changes (positions, colours) are
ignored for sourced diagrams and reported as "layout only". The skill shows the difference and asks one click
question ("Apply these N changes" / "Skip"). Applied changes:

- a renamed or removed element keeps or loses its row; its `Source` stays as it was;
- a new element gets `Source: EDIT-NNN`, a new entry in `knowledge/diagrams/edits.md`
  (`Id | Date | File | Change | By`). (Builder's call proposed: a separate register rather than `A-NNN`,
  because the chain question budget of 5 would run out on a large edit, and an edit is a statement by the
  user, not an assumption by the agent.) The gate treats `EDIT-NNN` like `ASSUMPTION`: allowed in a draft,
  listed in the gate report.

Elements without a `zavisha_id` (drawn by hand) are new elements. A `.drawio` whose ids were lost (copy and
paste into a new file) is matched by name and the difference says so.

Source rule for diagram rows (builder's call proposed): a row follows the rule of the layer it lives in.
In `knowledge/architecture/` an `ASSUMPTION` needs an `A-NNN`, as `architecture_checks` requires today; in
`knowledge/analysis/` and `knowledge/diagrams/` the `knowledge_checks` rule applies. Two more source forms
are accepted in every layer: `EDIT-NNN` (above) and `SKETCH:<sketch file>` (below, from `promote`). Both are
allowed in a draft and listed in the gate report; `SKETCH:` blocks approval until replaced by a real source,
an `ASSUMPTION` or an `EDIT-NNN`.

Approved artifacts (builder's call proposed, same as any edit of an approved file): import never changes an
approved artifact silently. The consent question says the artifact is approved and that applying the change
makes a new draft version. On "Apply" the skill sets `status: draft` and raises `version` before writing, so
the gate's version check stays consistent. Re-rendering after a table edit follows the same path, because a
table edit of an approved file already requires it. `diagram.rendered` on an approved artifact whose tables
did not change can only fail if someone edited the generated block by hand, which is the right result.

For a sketch, import simply replaces the sketch's Mermaid with the converted file content (no tables, no
difference beyond a short summary).

### Sketches

A sketch file has `kind: sketch`, `status: draft`, `ai_generated: true`, `sources` listing what it was drawn
from (the document, or "conversation <date>"). The agent writes Mermaid directly, picks the type and the
audience the user asked for (default: business). `approve.py` refuses `kind: sketch`; `publish` skips it. No
personal names (the standing rule; sketches from a conversation are the easiest place to break it).

### Default sections

Built in stage 4; the design that was built is
[`2026-12-14-diagram-default-sections-design.md`](2026-12-14-diagram-default-sections-design.md), which wins where
it differs from this section (the host's own check script draws the section, not `diagram.py render`; the
`state-machine` is drawn per object; `solution-concept` draws a `c4-container` diagram from new `actors` and
`relations` tables). The table as built:

| Skill | Diagram |
|---|---|
| `analyst:process-model` | `process` (BPMN, already), plus the export files `PROC-NNN.mmd` and `PROC-NNN.drawio` |
| `analyst:domain-glossary` | `domain-model` from a new `relations` table in `domain.md` |
| `analyst:business-rules` | `state-machine`, one per object of `domain.md#states` |
| `architect:interface-spec` | `sequence` from new `participants` and `flow` tables |
| `architect:as-is-architecture` | `data-flow` with trust boundaries, from new `data-flows` and `boundaries` tables |
| `architect:solution-concept` | `c4-container` from its containers and new `actors` and `relations` tables |

The original proposal, kept for the record:

Where the model of a default section comes from (builder's call proposed: one place for each fact, no
copies that can drift):

- The diagram tables are sections **inside the host artifact**, not a separate file. There is no
  `<base>-diagram.md`; the generated files sit next to the host artifact.
- Where the host already holds a fact, the diagram reads it instead of copying it: `solution-concept` and
  `as-is-architecture` containers are the nodes, glossary terms are the `domain-model` concepts, the
  `interface-spec` operations are the `sequence` messages when the spec has them. The plugin has one small
  adapter per host type that maps host tables to the model.
- Only the facts the host lacks get new sections in the host template (for example `edges` and `groups`
  with `Data` and personal-data values in the architecture artifacts, `relations` in the glossary,
  `transitions` in business rules).
- Import writes back to wherever the fact lives, through the same adapter (a renamed container changes the
  container row).

New config key `diagrams.sections`: `required` (a missing or stale section fails B1), `suggested` (a warning;
default, builder's call proposed), `off` (no section). `/diagram:setup` asks it next to `diagrams.pictures`;
a missing key means `suggested`.

### Checks (B1)

- `diagram.edge-endpoints`: every edge points to existing nodes.
- `diagram.orphan-node`: a node with no edge (warning).
- `diagram.boundary-crossing`: an edge that crosses a `boundary` group has `Data` and a personal-data value
  (failed when missing).
- `diagram.state-reachable` and `diagram.state-exit`: every state is reachable; every non-final state has an
  exit.
- `diagram.glossary-term`: a `domain-model` concept not in the glossary (warning).
- `diagram.rendered`: the generated `.mmd` and `.drawio` and the Mermaid blocks match the tables (like the
  existing BPMN render check).
- `diagram.sketch-not-approved`: a sketch with any status other than `draft` fails.

### Pictures and setup

Pictures come from the `.drawio` file through **draw.io Desktop**'s command-line export
(`draw.io --export --format png|svg --output <out> <in.drawio>`). One free, offline program then serves both
hand editing and pictures. Checked on 2026-12-10 on the owner's Windows machine (draw.io Desktop in
`C:\Program Files\draw.io\`): PNG and SVG are written without a window, Polish characters are correct,
about 5 s per file. `mmdc` (mermaid-cli: Node.js plus a downloaded headless browser of about 300 MB) is the
fallback for someone who has Node.js and does not want draw.io. A sketch has no `.drawio`, so its picture
needs `mmdc`; without it a sketch gets only `.mmd`.

Config key `diagrams.pictures`: `auto` (draw.io Desktop if found, else `mmdc`, else none) or `off`. A missing
key behaves as `auto`, because rendering is local and harmless; the setup question exists so the user learns
what pictures need and can install it.

`/diagram:setup` (new skill, like `publish setup`):

1. Finds the renderers: draw.io Desktop on `PATH` (`draw.io`, `drawio`) or in the standard install places
   (Windows `%ProgramFiles%\draw.io\draw.io.exe` and `%LOCALAPPDATA%\Programs\draw.io\draw.io.exe`, macOS
   `/Applications/draw.io.app/Contents/MacOS/draw.io`), then `mmdc`.
2. Asks one question with the question tool, saying what pictures are for (PNG/SVG for slides, documents and
   email) and what they need. When draw.io Desktop is found: "Turn pictures on (Recommended)" / "No
   pictures". When nothing is found: "Install draw.io Desktop (Recommended)" with the install command shown
   for the user to run (Windows `winget install JGraph.Draw`, macOS `brew install --cask drawio`; the
   builder checks the package ids), "Pictures later", "No pictures".
3. Writes only `diagrams.pictures` into `.zavisha/config.yml`, after the click, through a script command
   (`diagram.py setup --pictures auto|off`) that validates against the config schema. The skill never installs
   software itself.

Where it is asked:

- `/zavisha:init` calls `/diagram:setup` as one optional step when the `diagram` plugin is installed (and skips
  it otherwise).
- `/zavisha:upgrade` keeps its rule of never editing the configuration: when the config has no `diagrams` key,
  its "What next" offers `/diagram:setup` as an option.
- `/zavisha:doctor` gets `doctor.diagram.pictures`: `skipped` when the `diagram` plugin is not installed
  (the row is optional for everyone else, following doctor's convention for optional tools) or when
  `diagrams.pictures` is `off`; with the plugin installed, `passed` with the renderer found, `unverified` with
  "run /diagram:setup" when no renderer is found or the key is missing. (Amended 2026-12-10 after task review:
  the first version made doctor exit 2 for every Zavisha user.)

### Privacy

Rendering runs locally. The plugin never calls a web renderer. Diagram text follows the same anonymisation
rules as other outputs (privacy level from config); the `privacy` plugin's output check covers
`knowledge/diagrams/`.

### Releases

All plugins share `lib/zavisha_core`, so this change touches every plugin: bump all plugin manifests, the
marketplace entries and the CHANGELOG in the same PR, as the release rule requires. The new plugin starts at
`0.1.0` (builder's call proposed: 1.0.0 needs owner attestations of its skills). Each new skill gets eval cases
in `plugins/diagram/evals/<skill>/` like the other skills.

### Suggested order of work

1. Core model, `data-flow` and `context` types, Mermaid and draw.io export, both audiences, `/diagram:draw`,
   `/diagram:sketch`, the checks for these types, pictures (draw.io Desktop, `mmdc` fallback),
   `diagrams.pictures`, `/diagram:setup` and its place in `init`, `upgrade` and `doctor`.
2. Import and difference (`.drawio`, `.mmd`), `edits.md`, `/diagram:import`, `/diagram:promote`.
3. `state-machine`, `domain-model`, `sequence`, `c4-container`.
4. ~~Default sections in the five skills, `diagrams.sections` config (asked in `/diagram:setup`).~~ Done in
   stage 4 (release 1.11.0, `diagram` 0.5.0) for six skills; see "Default sections" above.
5. `.bpmn` import (Camunda Modeler or bpmn.io edits back into the flow table). Last, because it needs a
   BPMN parser and round-trip tests; until then `/diagram:import` refuses `.bpmn` and says it comes later.

Each step can ship as its own release.

### Backlog after stage 2

Found while building and reviewing stage 2 (release 1.6.0/1.6.1, `diagram` 0.2.1) and left for later on purpose.
None of these blocks the current skills.

- ~~Colours and fills set by hand in draw.io are lost on the next `render`: only positions, sizes and waypoints
  are kept (Ruling 1).~~ Done in 1.9.4 (`diagram` 0.3.4), see "Decided in 1.9.4" below.
- ~~A changed shape (for example a process redrawn as a cylinder) is treated as layout, so the node's kind in the
  table is not updated; the user changes the kind in the table instead.~~ Done in 1.10.0 (`diagram` 0.4.0), see
  "Decided in 1.10.0" below.
- ~~Reading a large `.drawio` is slow: about 4 s for 3000 dashed boxes, because group detection compares every
  pair of boxes.~~ Done in 1.9.5 (`diagram` 0.3.5): a grid over the page hands out only nearby boxes (about 0.1 s),
  the same answer as a full comparison.
- ~~`diagram_import.diff_view` is about 250 lines mixing groups, nodes, held rows and edges; split it into
  smaller steps before stage 3 touches it.~~ Done in stage 3 (release 1.9.0).
- Smaller gaps from the reviews: ~~a `.drawio` with several pages is read from the first page only~~ (done in
  1.9.4); an edit of only the data part of a business edge label is read as a label change; ~~ids with `--` or a
  trailing `-` do not survive Mermaid (writer side)~~ (done in 1.9.3); ~~removals and renames are not recorded in
  `edits.md` (only new elements are)~~ (done in 1.9.4).
- ~~Still open from stage 1: the role colours of the owner's example (see the 1.4.0 "Known gaps").~~ Done in 1.9.5,
  see "Decided in 1.9.5" below.

Decided in 1.9.4 (owner, 2026-12-14, variant B: code only, no skill text, no evaluation series):

- **Colours live in the `.drawio` file, not in the tables.** Like positions (Ruling 1), `render` keeps the colour
  keys of every element of the existing file (`fillColor`, `strokeColor`, `fontColor`, `gradientColor`,
  `gradientDirection`, the opacities, `labelBackgroundColor`, `labelBorderColor`, `swimlaneFillColor`) and lays them
  over the style the writer gives the element's kind. The tables decide what an element is, the file decides its
  colour. A value the writer itself puts on that kind of element (the grey `#f5f5f5` of `external`, `none` of a
  group) is not a hand colour, so a colour of an old kind is never carried to a new one; an element removed from
  the tables loses its colour. Colours stay layout: `diff`, `check` and `diagram.rendered` ignore them, and the
  business and technical files keep their own, as they do positions. The `.mmd` files are always rebuilt (no
  colours kept). Rejected: a `Style` column in the tables (a schema change for every type and the `draw` text) and
  a separate layout file (new machinery, while positions are already taken from the file itself).
- **One page is the diagram.** In a `.drawio` with several pages the diagram is the first page whose cells carry a
  `zavisha_id`, else the first page; `diff` names every other page (`page "X" not read (only the diagram's page is;
  render keeps it unchanged)`, not counted as `not applied`) and `render` writes them back unchanged in their
  places. Rejected: one page per diagram (a page without ids has no table to go to) and merging pages (guessing).
- **Every applied import change is in `edits.md`.** New elements get their `EDIT-NNN` first (numbers as before,
  the new rows cite them), then renames, moves, removals, relabels and reconnects, whose table rows keep their
  Source as the spec says.

Decided in 1.9.5 (owner, 2026-12-14, from a sample shown before the code; code only, no skill text):

- **Role colours.** Gate `#fff2cc`/`#d6b656`, human decision `#dae8fc`/`#6c8ebf`, external `#f5f5f5`/`#666666`,
  result `#d5e8d4`/`#82b366` (draw.io's own fill and stroke pairs). There is no "gate" kind in the tables: the gate of
  the owner's example was a group box, so a group of kind `group` is a gate (a `boundary` stays a dashed frame
  without fill), and so is a process gateway. Human decision is `actor` and `person` and a process user task;
  result is a `final` state and a process end event. The same colours in draw.io styles and Mermaid `classDef` /
  `style` lines; Mermaid sequence diagrams have no classes.
- **A hand colour still wins.** Each draw.io box records the kind it was drawn as (`zavisha_kind`), so the writer's
  colours are those of that kind only: a role colour is not carried to a new kind, and a hand colour equal to another
  kind's role colour is kept. Rejected: counting every role colour as the writer's (a box painted from draw.io's
  palette would lose its colour on the next `render`).

Decided in 1.10.0 (owner, 2026-12-15, variant A of the backlog session; skill text changed, paid evaluation series
of `import` and `draw`):

- **A shape that names a kind is a kind change.** In a `.drawio`, a box redrawn as a round box, a cylinder, with a
  thick or double border, or as a plain rectangle gets `change kind node X: process → store` in `diff` when that
  shape names another kind of the type (`shape_kinds`; a plain rectangle is the type's default kind). It is applied
  after the click like any other change, edits `Kind` and is recorded in `edits.md`. The shape is read without its
  colour, so a colour alone never changes the kind of an existing box (colours stay in the `.drawio`, 1.9.4); an
  `external` box is drawn as a rectangle and is told from the default kind by its colour only, so it is never made
  `external` by a shape. Two marks at once or another draw.io shape (an ellipse) name no kind and stay layout.
- **Compared with the kind the box was drawn as.** The shape is compared with the one the writer drew for the
  box's `zavisha_kind`, so a file not rendered again after a kind was changed in the table takes nothing back; a box
  without the attribute (a file written before 1.9.5) is compared with the table. `diagram.rendered` reports such a
  shape and `render` refuses to overwrite it until it is imported.
- **Out of scope:** `.mmd` files (a Mermaid bracket shape is not clear: `((…))` is read as a rectangle), groups
  (`boundary` and `group` differ by their dash), `domain-model` (one kind) and `sequence` (render only). Rejected:
  taking the kind from a colour (a hand colour would change what an element is).
- **The `c4-container` columns** are listed in the `draw` skill in the template's order.

### Backlog after stage 3

Found while building and reviewing stage 3 (release 1.9.0/1.9.1, `diagram` 0.3.1). Release 1.9.2 (`diagram`
0.3.2) took the items that could be fixed in code alone, without changing any skill text; the rest stays here.

Done in 1.9.2:

- ~~`diagram_import.py` is about 1800 lines and the fallback to the `data-flow` schema is written 13 times.~~ Split
  into `diagram_view`, `diagram_read_drawio`, `diagram_read_mermaid`, `diagram_rows`, `diagram_diff`,
  `diagram_table_write`, `diagram_apply` and `diagram_import_record`; `diagram_import` only gathers the public
  names. One `diagram_types.schema_for` replaces the fallbacks; the Mermaid readers share their header, view and
  edge-key code. Output for every existing type is unchanged byte for byte.
- ~~`_DiffState.gpairs` is unused.~~ Removed.
- ~~A line with only `;` in a flowchart `.mmd` stops the reader with an internal error.~~ It is an empty statement.
- ~~Groups of the same name in a type without groups give one `not applied` line each.~~ One line per name.
- ~~An edge drawn to a box that a type without groups leaves out is reported with the box's cell id.~~ With its
  label.
- ~~`_shape` works out the kind-to-shape map again for every node.~~ Once per type.
- ~~Missing tests:~~ an edge to a dropped group; the CLI with a `domain-model` `.mmd`; the group step of
  `diff_view` (rename and move in one edit, two groups of the same name); `promote` re-slugging a Mermaid id the
  target type does not accept; the `TypeSchema` wrappers that load the readers.

Done in 1.9.3 (`diagram` 0.3.3), checked with `mmdc` (mermaid 12.4) where Mermaid was the question:

- ~~An empty `Message` is written as `a->>b:`; not checked against Mermaid.~~ Mermaid renders it; no change.
- ~~The vertical order of sequence messages is taken from the first waypoint only.~~ Kept: draw.io draws an edge
  without waypoints at the lifelines' centre, so there is no position to read; such an edge sorts last.
- ~~A composite state used as the end of a transition in a `.mmd` becomes a new state.~~ One rule for both
  formats: it is a group only, and a transition to it is `not applied`.
- ~~c4-container, ids matching: a copied box loses its technology.~~ With ids, a box without one is new and its
  text is split; without ids the old rule stays (a box whose whole text is a row's is that row).
- ~~`states.py` and `diagram.glossary-term` each read the glossary.~~ One reader, `states.glossary_ids`.
- ~~`CLASS_RESERVED_IDS` not compared with Mermaid.~~ `classDiagram` added; the rest checked.
- ~~Hyphenated ids tested only against our own reader.~~ Real Mermaid fails on a flowchart id whose first part is
  a keyword (`end-user`) or that holds `--`, and on a sequence id whose first part is a keyword, whose later part
  starts with `x`, or that holds `--` or ends in `-`. Those are written escaped (`_end_huser`); `end_` now round
  trips in a flowchart too.
- ~~Eval graders: `draw/incomplete` not anchored; `draw/hard` invented-exit and open-question loose, rubric lacks
  shipped-left-out.~~ `draw/incomplete` was already anchored; `draw/hard` tightened.

Still open:

- ~~The column order of `c4-container` is not stated in the `draw` skill.~~ Done in 1.10.0 (`diagram` 0.4.0): the
  `draw` skill lists the three tables' columns in the template's order.

Done in 1.9.5 (`diagram` 0.3.5), checked with `mmdc` (mermaid 12.4.1):

- ~~State-machine and sequence Mermaid keywords other than the reserved-id lists were not swept with `mmdc`.~~
  Every word of the two lexers was tried as an id: `accDescr`, `accTitle`, `click`, `default`, `href`, `scale` and
  `stateDiagram` fail as a state id, `accDescr`, `accTitle`, `off`, `par_over` and `sequenceDiagram` as a participant
  id; they get the reserved-id `_`. Words that pass but were listed before stay listed, so older files read the same.
- ~~`bpmn.py` has its own Mermaid id writer (`_mid`), which was not checked against hyphenated keyword ids.~~ It uses
  `diagram_mermaid.any_mid`: the flowchart writer's ids, and any other character escaped so step ids never meet.

## Risks

- draw.io layout from a simple layered algorithm may look crowded on larger diagrams. Mitigation: the user
  fixes layout in draw.io; layout-only edits never touch the tables.
- Mermaid produced by the agent for sketches may not parse. Mitigation: `diagram.py check` parses it (via
  `mmdc` when present, otherwise a structural check of the subset we generate) and the skill fixes it.
- Lucid's import of `.drawio` and Mermaid is not verified for fidelity (groups, dashed boundaries).
- Ids lost in draw.io make import fall back to name matching, which can mistake a rename for a remove plus
  add. The difference says which matching was used.

## Left to the builder

- Exact Mermaid shapes and styles per kind (keep the four role colours of the owner's example: gate, human
  decision, external, result), and the draw.io style strings.
- The layout algorithm for `.drawio` (start from `bpmn.py`'s layered layout).
- Parsing scope for `.mmd` import: only the Mermaid subset the plugin generates, plus flowchart basics for
  sketches.
- Message wording and i18n keys (`en`, `pl`).
