# Diagram plugin, stage 3: four more diagram types

Status: proposed, 2026-12-13. Extends `2026-12-10-diagram-plugin-design.md` ("Suggested order of work", item 3).

## Why

Stage 1 and 2 gave the owner sourced `data-flow` and `context` diagrams that can be edited in draw.io and brought
back. The owner also needs the views a tech lead and a development team expect in an architecture talk or a
handover: how an object moves through its statuses, which business concepts exist and how they relate, who calls
whom in which order, and which containers a system is made of. The parent spec lists these as `state-machine`,
`domain-model`, `sequence` and `c4-container`; stage 4 will make three of them default sections of other skills,
so their tables and output have to be settled now.

## Goals

- `/diagram:draw` draws all four types as sourced diagrams in `knowledge/diagrams/<slug>.md`: type-specific tables,
  both audiences (business, tech), Mermaid `.mmd` and draw.io `.drawio` for each view, pictures as today.
- B1 checks for each type, including the parent spec's `diagram.state-reachable`, `diagram.state-exit` and
  `diagram.glossary-term`.
- `/diagram:import` brings hand edits back for `c4-container`, `state-machine` and `domain-model`, from `.drawio`
  and `.mmd` (owner, 2026-12-13: variant B).
- `/diagram:promote` turns a sketch into any of these three types.
- `diagram_import.diff_view` is split into smaller steps first (backlog item from stage 2), with no change in
  behaviour.
- One release: all manifests and the CHANGELOG in the same PR.

## Non-goals

- Import of `sequence` diagrams (owner, 2026-12-13). `diff` and `import` refuse a sequence diagram with a message
  that it comes later, as `.bpmn` does today. `promote` to `sequence` is refused for the same reason (a flowchart
  sketch has no message order).
- Default sections in other skills (`domain-glossary`, `business-rules`, `interface-spec`, `solution-concept`) and
  `diagrams.sections`: stage 4.
- Composite states, packages, sequence fragments (`alt`, `loop`), activation bars, class attributes and methods.
  The parent spec excludes full UML; these can come when a concrete need appears.
- Groups in `state-machine`, `domain-model` and `sequence`. Only `c4-container` has groups (the system boundary).
- Keeping hand layout of a `sequence` `.drawio`: its layout is computed from the message order on every render.
- The other stage 2 backlog items (colours lost on render, shape changes read as layout, slow reading of large
  files, several pages, ids with `--`, removals not in `edits.md`, role colours).

## Anti-goals

- A diagram element no source or `ASSUMPTION` supports (unchanged rule).
- A change to the behaviour of `data-flow` and `context`: their tables, output files and import results stay
  byte-identical (tests from stages 1 and 2 pass unchanged).
- Personal names in any diagram (unchanged rule).
- Any web renderer (unchanged rule).

## Approaches

- **A. One table model, a schema per type (chosen, builder's call).** Each type declares which of its tables are
  the node table, the edge table and (for `c4-container`) the group table, and how its columns map onto the
  existing `Node`, `Edge` and `Group` fields. Parsing, ids, edge endpoints, audiences, draw.io layout, the
  difference and the table writer stay one code path; each type adds its own Mermaid writer and reader, its edge
  label format, its shapes and its own checks. Pros: import comes almost for free for every graph-shaped type,
  `data-flow` and `context` keep their code path. Cons: a schema layer to add to code that now assumes three fixed
  tables.
- **B. A separate model per type.** Own dataclasses, writers, readers and difference per type. Pros: each type is
  free to look its own way. Cons: three more copies of the difference and the table writer, which are the hardest
  and most reviewed parts of stage 2.
- **C. Everything in the existing `nodes` / `edges` tables**, with type-specific kinds. Least code, but it breaks
  the parent spec's tables (`states`, `transitions`, `participants`, `messages`, `concepts`, `relations`), which
  stage 4 needs to place inside host artifacts in words their readers know.

The owner chose the import scope (B above); the build approach was handed over and A is the builder's call.

## Design

### Type schemas

A new module `diagram_types.py` holds one `TypeSchema` per type: allowed kinds, default kind, table names, column
map, whether it has groups, id grammar, draw.io and Mermaid shapes per kind, the edge label writer and parser, the
Mermaid writer and reader, and whether import is allowed. `DIAGRAM_TYPES` (type → kinds) stays as it is for its
current users and is derived from the schemas. `data-flow` and `context` get schemas that describe exactly what
the code does today.

### Tables per type

Every table has `Audience` (empty or `all` for everyone, `tech` for the technical view) and `Source`, with the same
source rules as today (`EDIT-NNN` and `SKETCH:` included). Column order is free; headers match case-insensitively.

**`c4-container`**: the `context` tables (`nodes`, `edges`, `groups`) plus a `Technology` column in `nodes` and
`edges` (builder's call: a container diagram without technology and protocol is not what a tech lead expects).
Kinds: `person`, `container`, `database`, `external`. Groups: `boundary` (the system boundary, dashed) or `group`.
The boundary-crossing rule applies as in `context`.

**`state-machine`**:

- `states`: `Id | Kind | Name | Audience | Source`. Kind is `initial`, `state` or `final` (builder's call instead of
  the parent spec's `Final` column: one kind column is what the shared model, the shapes and import already
  understand). An initial state is a real named state the lifecycle starts in; a final state is one it ends in.
- `transitions`: `From | To | Event | Guard | Audience | Source`.

**`domain-model`**:

- `concepts`: `Id | Term | Name | Audience | Source`. `Term` is the `TERM-NNN` id of the glossary in
  `knowledge/domain.md`; `Name` is what the box shows. Kind is always `concept` (no column).
- `relations`: `From | To | Verb | Multiplicity | Audience | Source`. `Multiplicity` is empty or
  `<from side> : <to side>`, for example `1 : 0..*`. A relation the agent infers is an `ASSUMPTION` (parent spec).

**`sequence`**:

- `participants`: `Id | Kind | Name | Audience | Source`. Kind is `actor` (a role) or `system`.
- `messages`: `# | From | To | Message | Data | Audience | Source`. `#` is the order: 1, 2, 3 … in table order.

Ids in `state-machine` and `domain-model` use letters, digits and `_` only (no `-`), because Mermaid's state and
class diagrams do not accept a hyphen in an id. New ids from import or promote are slugged with `_` for these two
types. Other types keep today's grammar.

### Audiences

Same rule as today: the business view drops `tech` rows (and edges that lose an end). Per type, the business view
also leaves out:

| Type | Business view hides | Technical view adds |
|---|---|---|
| `c4-container` | `Technology`, `Data`/`Personal` except on boundary crossings | technology on boxes and arrows |
| `state-machine` | nothing more | — |
| `domain-model` | `Multiplicity` | multiplicity |
| `sequence` | `Data` | data in brackets after the message |

### Mermaid output

- `c4-container`: `flowchart LR` like `context` (builder's call: Mermaid's own C4 syntax is experimental, and
  neither draw.io's Mermaid import nor our reader understand it). A container's technology is a second line in the
  tech view (`Name<br/>[Technology]`).
- `state-machine`: `stateDiagram-v2`. `state "Name" as id` for every state, `[*] --> id` for an initial state,
  `id --> [*]` for a final state, `a --> b : event [guard]` for a transition.
- `domain-model`: `classDiagram`. `class id["Name"]`; a relation is `a "1" --> "0..*" b : verb` in the tech view
  and `a --> b : verb` in the business view.
- `sequence`: `sequenceDiagram`. `actor id as Name` or `participant id as Name`, then the messages in order,
  `a->>b: message` (tech: `message (data)`).

Every file keeps the `%% generated by diagram.py` note.

### draw.io output

`c4-container`, `state-machine` and `domain-model` use the existing layered layout and keep hand layout as today.
Shapes (also read back on import, as stage 2's shape table):

| Type | Kind | draw.io style | Mermaid |
|---|---|---|---|
| `c4-container` | `person` | `arcSize=50` | `(["…"])` |
| | `container` | rounded rectangle | `["…"]` |
| | `database` | `shape=cylinder3` | `[("…")]` |
| | `external` | `fillColor=#f5f5f5` | `[["…"]]` |
| `state-machine` | `state` | rounded rectangle | `state "…" as id` |
| | `initial` | rounded, `strokeWidth=3` | `[*] --> id` |
| | `final` | rounded, `double=1` | `id --> [*]` |
| `domain-model` | `concept` | rectangle | `class id["…"]` |
| `sequence` | `actor`, `system` | `shape=umlLifeline` (actor with `participant=umlActor`) | `actor` / `participant` |

A shape change on an existing element stays layout (stage 2 rule). A new element drawn by hand gets its kind from
the shape, or the type's default (`container`, `state`, `concept`) with "kind guessed".

`sequence` draw.io: lifelines left to right in table order, one message per row at a fixed vertical step, every
cell with its `zavisha_id` (participants by id, messages `src->dst#n` as today). `diagram.rendered` compares it by
content like the other types, and for `sequence` the vertical order of the messages is content (builder's call:
order is what a sequence diagram says): a message dragged above another makes `check` fail and `render` refuse,
as any other content edit does, while a lifeline moved sideways or a message nudged without changing the order is
layout.

### Edge labels (written and read back)

| Type | Tech view | Business view |
|---|---|---|
| `c4-container` | `label · data (personal) [technology]` | as `context` |
| `state-machine` | `event [guard]` | `event [guard]` |
| `domain-model` | `verb (1 : 0..*)` | `verb` |
| `sequence` | `message (data)` | `message` |

The reader of each type takes the label apart in the same format; a part that is absent leaves its column
unchanged (stage 2, Ruling 4). In draw.io the state-machine label is one text; in Mermaid the reader takes it from
after `: `.

### Checks (B1)

Shared checks apply to every type as today, using the schema's table names in messages: `diagram.empty`,
`diagram.id` (with the type's id grammar), `diagram.kind`, `diagram.group-ref` (types with groups),
`diagram.edge-endpoints`, `diagram.orphan-node` (warning), `diagram.boundary-crossing` (types with groups),
`diagram.source`. New:

- `diagram.state-initial`: exactly one state of kind `initial` (failed otherwise).
- `diagram.state-reachable`: every state is reachable from the initial state (failed).
- `diagram.state-exit`: every state that is not final has an outgoing transition; a final state has none (failed).
  As in `domain.state-exit`, a dead end (a state that is not final with no way out, a self-loop alone included)
  that an open row of the diagram's own `open-questions` names (by `Id` or `Name`) is a warning (`unverified`),
  in the full tables and in the business view; render passes. A final state with an exit, an unreachable state and
  the initial count are not exempted (owner decision, 2026-12-13; replaces "no open-question exemption").
- `diagram.glossary-term` (warning): a concept whose `Term` is empty or not a `TERM-` id in the glossary of
  `knowledge/domain.md` (template `Example:` rows do not count). A project without `domain.md` gets the warning for
  every concept, because the parent spec says concepts come from the glossary.
- `diagram.message-order`: `#` is 1, 2, 3 … without gaps or repeats, in table order (failed).

The three state checks run on the technical view (all rows) and again on the business view, because the business
view drops `tech` rows and could show a dead end or an unreachable state the full tables do not have (builder's
call). A failure found only in the business view says so ("in the business view") and is fixed by not making an
initial state, the only way into a state or the only way out of it `tech`.

### Import and promote

Groups in a type without groups (a dashed box drawn by hand in a `state-machine` or `domain-model` `.drawio`, a
`state X { … }` block in an edited `.mmd`, a `subgraph` in a sketch being promoted): the group is left out and its
members are kept as if it were not there; the difference has one `not applied` line per such group ("groups are not
part of a <type> diagram"), and promote's result says how many groups it left out (builder's call).

- Import works for `c4-container`, `state-machine` and `domain-model` through the existing `diff_view` and
  `apply_difference`, which read and write the type's own tables and columns through the schema. `.mmd` files are
  read with the type's Mermaid reader; the reader for a type is chosen from the target artifact's `diagram_type`,
  not guessed from the file.
- `sequence`: `diff` and `import --apply` fail with "import of sequence diagrams comes in a later stage; change the
  messages table and render". `render` still refuses to overwrite a sequence `.drawio` with content edits (the
  existing protection), and its message then says to change the tables or render with `--force`.
- `promote --type c4-container|state-machine|domain-model` builds the type's tables from a flowchart sketch:
  nodes become containers, states (first node in the sketch `initial`, others `state`; the agent fixes kinds) or
  concepts; edge labels become the label, event or verb. `--type sequence` is refused.

### Splitting `diff_view`

Before any type work: `diff_view` becomes a short driver over four steps that share one small state object
(groups, nodes, groups missing from the file, edges), each a function of its own. No behaviour change: the stage 2
tests and the full suite pass unchanged, and the output of `describe` for the existing fixtures is byte-identical.

### Skills

- `draw`: the type list (six types, one line each with its tables and kinds), the `new` command per type, how to
  fill each type's tables (states with one `initial`; concepts from the glossary with their `TERM-` id; messages
  numbered in order; technology only in the tech view), and the new check rows in the failure list.
- `import`: the three new importable types; a sequence file is refused, run nothing more, say to change the
  `messages` table.
- `promote`: the type question offers `data-flow`, `context`, `c4-container`, `state-machine`, `domain-model`.
- `sketch`: unchanged (sketches stay flowcharts).
- Eval cases: `draw/incomplete` today expects "sequence comes later"; it changes to a type `draw` still does not
  draw (`process`/BPMN, which belongs to `/analyst:process-model`). `draw/hard` becomes a state machine whose
  sources leave a dead end that must become an open question; `draw/valid` stays `data-flow`. `import` gets its
  sequence refusal in `import/incomplete`; `promote/valid` may pick a new type. The cards list the six types. Running the series is a separate, paid step
  that needs an amount approved by the owner; attestation is the owner's step after merge.

### Release

All plugins share `lib/zavisha_core`, so every plugin moves: zavisha, analyst, architect, publish, privacy and the
marketplace to `1.8.0`, `diagram` to `0.3.0` (the branch of the `prototype` plugin also plans `1.8.0`: whichever
merges second takes the next free minor number, renumbered just before its PR; builder's call); one CHANGELOG entry in the same PR. `docs/development.md` gets the new
modules, check ids and tables; the parent spec's backlog item on `diff_view` is struck.

## Left to the builder

- Exact draw.io style strings and lifeline geometry, within the shape table.
- The `TypeSchema` field names and how the column map is expressed.
- Message wording.

## Risks

- The schema layer touches the table writer and the difference that stage 2 hardened. Mitigation: the split and the
  schema come first with the full stage 2 suite as the safety net, before any new type.
- Mermaid state and class diagram syntax varies between Mermaid versions. Mitigation: the reader reads only the
  subset the writer produces, plus plain `a --> b` lines.
- draw.io's import of a `stateDiagram` or `classDiagram` `.mmd` (outside Zavisha) may lose kinds; the `.drawio` file
  is the one to edit.
