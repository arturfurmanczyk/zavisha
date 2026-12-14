# diagram

Diagrams from the knowledge base and quick sketches: data-flow, context, C4 container, state-machine, domain-model and sequence diagrams, each in a business and a technical view, written as Mermaid and draw.io files.

Status: early preview (0.3.4).

Skills: `/diagram:draw` (a sourced diagram from the tables), `/diagram:sketch` (a quick draft sketch), `/diagram:import` (hand edits from a `.drawio` or `.mmd` file back into the tables: shows the difference, asks once, applies it as a draft), `/diagram:promote` (a sketch into a sourced diagram), `/diagram:setup` (pictures of diagrams: finds the renderer, asks one question, writes `diagrams.pictures`).

Script commands (`uv run --script plugins/diagram/scripts/diagram.py ...`, project root from `--root`, `$CLAUDE_PROJECT_DIR` or the current directory):

- `new --type {data-flow,context,c4-container,state-machine,domain-model,sequence} --slug NAME` creates `knowledge/diagrams/NAME.md` from the type's template: `nodes`, `edges`, `groups` (`c4-container` adds `Technology`), `states` and `transitions`, `concepts` and `relations` (each concept with its `TERM-` id from the glossary), or `participants` and `messages` (numbered 1, 2, 3 …). State machines are checked for one initial state, reachable states and no dead end (also in the business view), sequences for the message order, and concepts against the glossary (a warning).
- `sketch --slug NAME [--audience business|tech]` creates `knowledge/diagrams/sketches/NAME.md`.
- `render PATH` writes `NAME.business.mmd`, `NAME.tech.mmd`, `NAME.business.drawio`, `NAME.tech.drawio` next to the file and the Mermaid block in its `diagram` section, then `NAME.business.png`, `NAME.business.svg`, `NAME.tech.png` and `NAME.tech.svg` through draw.io Desktop (or mermaid-cli) unless `diagrams.pictures` is `off`. Positions moved in draw.io are kept (in a sequence diagram only sideways: the vertical order of the messages is content); other hand edits make `check` fail until they are imported or rendered over.
- `diff FILE [--into MD --view business|tech]` prints the difference between an edited `.drawio` or `.mmd` file and the tables (and, for an approved diagram, that applying makes a new draft version); writes nothing.
- `render PATH --force` overwrites a `.drawio` whose edits were never imported. Without it, render writes nothing and refuses with `diagram.render-unimported`; a file applied by `import --apply` is accepted, because import records its sha256 in `.zavisha/diagrams-imported.json`.
- `import FILE --apply [--by ROLE] [--expect N] [--into MD --view business|tech]` applies it (`--expect N`: nothing is written when the file no longer gives the N changes `diff` showed): new rows get `Source: EDIT-NNN` and a row in `knowledge/diagrams/edits.md` (`By` is a role, default `user`); an approved diagram becomes a new draft version. For a sketch, a `.mmd` file replaces its Mermaid block. A `.bpmn` file is refused (BPMN import comes in a later stage), and so is a `sequence` diagram: `import of sequence diagrams comes in a later stage; change the messages table and render`. In `state-machine` and `domain-model`, which have no groups, a box drawn around elements is one `not applied` line and its members are imported as if it were not there.
- `promote SKETCH --type {data-flow,context,c4-container,state-machine,domain-model} --slug NAME` creates `knowledge/diagrams/NAME.md` from a sketch, every row `Source: SKETCH:<sketch path>`; such rows block approval until replaced. `sequence` is refused (a flowchart sketch has no message order); a `subgraph` promoted into a type without groups is left out (`N group(s) left out`).
- `check PATH` verifies the sections, that the generated files match the tables (a `.drawio` by content), and lists `EDIT-` and `SKETCH:` sources.
- `renderers` lists draw.io Desktop and mermaid-cli as found on this computer and the current setting (read-only).
- `setup --pictures auto|off` writes only `diagrams.pictures` into `.zavisha/config.yml` (validated against the schema).

Files are written only under `knowledge/diagrams/` (and `setup` writes the one config line). Nothing leaves the computer: no network call is made, pictures are rendered locally, and nothing is installed.
