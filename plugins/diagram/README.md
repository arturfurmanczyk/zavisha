# diagram

Diagrams from the knowledge base and quick sketches: data-flow and context diagrams, each in a business and a technical view, written as Mermaid and draw.io files.

Status: early preview (0.1.0).

Skills: `/diagram:setup` (pictures of diagrams: finds the renderer, asks one question, writes `diagrams.pictures`). Coming: `/diagram:draw` (a sourced diagram from the tables), `/diagram:sketch` (a quick draft sketch).

Script commands (`uv run --script plugins/diagram/scripts/diagram.py ...`, project root from `--root`, `$CLAUDE_PROJECT_DIR` or the current directory):

- `new --type {data-flow,context} --slug NAME` creates `knowledge/diagrams/NAME.md` from a template.
- `sketch --slug NAME [--audience business|tech]` creates `knowledge/diagrams/sketches/NAME.md`.
- `render PATH` writes `NAME.business.mmd`, `NAME.tech.mmd`, `NAME.business.drawio`, `NAME.tech.drawio` next to the file and the Mermaid block in its `diagram` section, then `NAME.business.png`, `NAME.business.svg`, `NAME.tech.png` and `NAME.tech.svg` through draw.io Desktop (or mermaid-cli) unless `diagrams.pictures` is `off`.
- `check PATH` verifies the sections and that the generated files match the tables.
- `renderers` lists draw.io Desktop and mermaid-cli as found on this computer and the current setting (read-only).
- `setup --pictures auto|off` writes only `diagrams.pictures` into `.zavisha/config.yml` (validated against the schema).

Files are written only under `knowledge/diagrams/` (and `setup` writes the one config line). Nothing leaves the computer: no network call is made, pictures are rendered locally, and nothing is installed.
