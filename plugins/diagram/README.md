# diagram

Diagrams from the knowledge base and quick sketches: data-flow and context diagrams, each in a business and a technical view, written as Mermaid and draw.io files.

Status: early preview (0.1.0).

Skills (coming): `/diagram:draw` (a sourced diagram from the tables), `/diagram:sketch` (a quick draft sketch), `/diagram:setup` (picture renderer settings).

Script commands (`uv run --script plugins/diagram/scripts/diagram.py ...`, project root from `--root`, `$CLAUDE_PROJECT_DIR` or the current directory):

- `new --type {data-flow,context} --slug NAME` creates `knowledge/diagrams/NAME.md` from a template.
- `sketch --slug NAME [--audience business|tech]` creates `knowledge/diagrams/sketches/NAME.md`.
- `render PATH` writes `NAME.business.mmd`, `NAME.tech.mmd`, `NAME.business.drawio`, `NAME.tech.drawio` next to the file and the Mermaid block in its `diagram` section.
- `check PATH` verifies the sections and that the generated files match the tables.

Files are written only under `knowledge/diagrams/`. Nothing leaves the computer: no network call is made.
