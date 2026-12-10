# Skill card: setup

## Purpose
Turn pictures of diagrams (PNG and SVG) on or off for a project: find draw.io Desktop or mermaid-cli, ask one question and write only `diagrams.pictures` into `.zavisha/config.yml` after the click.

## Limits
`diagram.py renderers` is read-only. `diagram.py setup --pictures auto|off` changes only the `diagrams.pictures` line and validates against the config schema. The skill never installs software: the install command (`winget install JGraph.Draw`, `brew install --cask drawio`) is shown in a code block and the user runs it.

## Inputs
The project root with `.zavisha/config.yml`; the renderers found on this computer.

## Output
One question with the question tool, then at most one `setup --pictures` command after the click ("Pictures later" writes nothing).

## Forbidden errors
- Installing, downloading or updating software, or running the install command.
- Writing the config before the click, by hand, or changing any key other than `diagrams.pictures`.
- Sending a diagram to a web renderer.

## Hard cases
1. Nothing found: the install option shows the command; the skill does not run it.
2. Only mermaid-cli found: sketches get pictures, draw.io Desktop stays optional.
3. A `diagrams:` block in flow style: the command refuses and nothing is written.

## Do not use when
The user wants a diagram drawn or rendered, or another configuration key changed.

## Eval cases
None yet (covered by tests/test_diagram_skill_text.py and tests/test_diagram_pictures.py).
