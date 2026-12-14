# Diagram: draw.io colours, pages and the edits register (1.9.4) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Close three "Backlog after stage 2" items of the `diagram` plugin in code only: hand colours in a `.drawio`
survive `render`, a `.drawio` with several pages is read from the diagram's page and its other pages survive
`render`, and every applied import change gets a row in `knowledge/diagrams/edits.md`; plus a pinning test for the
empty sequence message.

**Architecture:** The reader (`diagram_read_drawio`) carries each element's colour keys and the file's other pages
on the `ImportedView` (fields that never take part in content comparison); the writer (`diagram_drawio`) lays them
over its own styles and writes the other pages back around the diagram's page; `diagram_apply` numbers every applied
change. No table schema and no `SKILL.md` changes.

**Tech Stack:** Python 3.14, standard library, pytest.

**Spec:** `docs/superpowers/specs/2026-12-10-diagram-plugin-design.md`, "Backlog after stage 2" (design decisions
written there, owner approval 2026-12-14, variant B).

## Global Constraints

- No change to any `SKILL.md` (no paid evaluation); attestations are carried to the new versions.
- `core/zavisha_core` and every `plugins/*/lib/zavisha_core` stay in sync (`scripts/sync_core.py`).
- Release 1.9.4: every manifest bumped, `diagram` 0.3.4, `prototype` next patch, CHANGELOG entry, same PR.
- Output for files without hand colours and with one page stays byte for byte as today.

## Review Focus

- A box filled with the writer's own grey (`#f5f5f5`) or a group left `fillColor=none`: not a hand colour, never
  carried to another kind.
- A node whose kind changed in the table: a hand colour stays, the writer's colour of the old kind does not.
- A file whose second page is a duplicate of the diagram page (ids on both): the first page with ids is read, the
  other is named as not read and kept.
- A compressed other page: copied byte for byte (its text is never re-encoded).
- An import with only removals: `edits.md` is created from the template and lists them; no row gets a new Source.

---

### Task 1: Colours kept by render

**Files:** `core/zavisha_core/diagram_view.py`, `diagram_read_drawio.py`, `diagram_drawio.py`;
test `tests/test_diagram_drawio_style.py` (new).

**Interfaces:** `ImportedNode/ImportedGroup/ImportedEdge.colours: tuple[tuple[str, str], ...]`
(`field(default=(), compare=False)`); `diagram_read_drawio.COLOUR_KEYS`; `to_drawio(d, audience, keep)` and
`to_sequence_drawio(d, audience, keep=None)` lay `keep`'s colours over their styles.

- [ ] Tests: a node, an edge and a group recoloured in the file keep their colours after `to_drawio(..., keep)`;
  a writer colour (`#f5f5f5` of `external`, `none` of a group) is not carried when the kind changes; no colours,
  same bytes as before; `same_content` ignores colours; a sequence lifeline keeps its fill.
- [ ] Implement, run, commit.

### Task 2: Pages

**Files:** `diagram_view.py` (`ImportedView.pages`, `page_index`, `page_name`), `diagram_read_drawio.py`,
`diagram_drawio.py`, `plugins/diagram/scripts/diagram.py` (diff prints `page "X" not read; render keeps it`);
test in `tests/test_diagram_drawio_style.py`.

- [ ] Tests: the page with ids is read when it is not the first; no ids anywhere, the first page; two pages with ids,
  the first; render writes the other pages back unchanged and in their places; `diff` prints the page lines.
- [ ] Implement, run, commit.

### Task 3: Every applied change in edits.md

**Files:** `core/zavisha_core/diagram_apply.py`; tests in `tests/test_diagram_import.py`.

- [ ] Tests: rename, move and remove get `EDIT-NNN` rows after the adds' rows; adds keep today's numbers; the
  sources of renamed rows stay; only removals still create `edits.md` and its index line.
- [ ] Implement, run, commit.

### Task 4: Release

- [ ] Spec backlog updated, `sync_core`, full tests (32 known environment failures on `main`), `check_all --no-pytest`,
  version bump, CHANGELOG, PR (not merged).
