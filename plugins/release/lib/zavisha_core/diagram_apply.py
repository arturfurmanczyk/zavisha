"""Applying a difference: `apply_difference` is the only writer of `/diagram:import`. It edits the table rows a
difference is about, keeps the `knowledge/diagrams/edits.md` register of every applied change, and turns an approved
artifact back into a draft with its version raised."""
from __future__ import annotations

import re
from datetime import date, timedelta
from pathlib import Path

from .analysis_spec import REVIEW_DAYS, _result, _set_meta
from .approval import bump_minor
from .artifact import Artifact, parse_artifact
from .chain import _atomic_write, _cell
from .config import project_language
from .diagram_diff import Difference
from .diagram_model import DIAGRAM_TYPES, Node, parse_diagram
from .diagram_table_write import _edit_tables, _ending, _NotApplied
from .diagram_types import schema_for
from .i18n import localize_template
from .knowledge_checks import _body_start
from .results import CheckResult, CheckStatus

EDITS_FILE = "knowledge/diagrams/edits.md"
_EDITS_REL = "diagrams/edits.md"  # as listed in knowledge/index.md
_EDIT_ID = re.compile(r"(?m)^[ \t]*\|[ \t]*EDIT-(\d+)[ \t]*\|")

def reopen_note(meta: dict, file: str | None = None) -> str | None:
    """The sentence shown before the consent question when the artifact is approved; None otherwise."""
    if meta.get("status") != "approved":
        return None
    name = file or "this diagram"
    new = bump_minor(meta.get("version"))
    if new is None:
        return f"{name} is approved, but its version {meta.get('version')!r} cannot be raised; fix the version first"
    return f"{name} is approved; applying makes a new draft version {new}"


def _reopen(text: str, version: str) -> str:
    """`text` with `status: draft` and the quoted `version` in its frontmatter (`_set_meta` on the frontmatter
    alone, so the line breaks of a CRLF file are kept); unchanged when there is no frontmatter."""
    lines = text.splitlines(keepends=True)
    end = _body_start(lines)
    head = "".join(_ending(line)[0] + "\n" for line in lines[:end])
    new_head = _set_meta(head, {"status": "draft", "version": f'"{version}"'})
    if not end or new_head == head:
        return text
    return "".join(new + _ending(old)[1] for new, old in zip(new_head.splitlines(), lines[:end])) + "".join(lines[end:])


def _decode(path: Path) -> str:
    return path.read_bytes().decode("utf-8")


def edits_register(root: Path, templates_dir: Path | None, today: date) -> tuple[str, str | None] | None:
    """(text to add entries to, what `knowledge/diagrams/edits.md` holds now or None when it is new) of the one
    register of diagram edits (standalone and host imports alike); a new one is made from `templates_dir`'s
    `edits.md`. None when there is no register and no template. Raises OSError / UnicodeDecodeError."""
    edits_path = Path(root) / EDITS_FILE
    if edits_path.is_file():
        text = _decode(edits_path)
        return text, text
    if templates_dir is not None and (Path(templates_dir) / "edits.md").is_file():
        return _set_meta(localize_template(_decode(Path(templates_dir) / "edits.md"), project_language(root)), {
            "date": today.isoformat(), "review_by": (today + timedelta(days=REVIEW_DAYS)).isoformat()}), None
    return None


def next_edit(register: str) -> int:
    """The number of the next `EDIT-NNN` of a register text."""
    return max((int(n) for n in _EDIT_ID.findall(register)), default=0) + 1


def write_with_register(root: Path, path: Path, new_text: str, register: tuple[str, str | None] | None,
                        entries: list[tuple[str, str]], source_file: str, by: str, today: date) -> str | None:
    """Write the register with one row per (EDIT id, change) of `entries` (and list it in `knowledge/index.md`),
    then `new_text` into `path`; with no entries only `path`. When a write fails, the files already written are put
    back and the error is returned (None on success)."""
    written: list[tuple[Path, str | None]] = []  # files written so far and what they held before
    root = Path(root)
    try:
        if entries and register is not None:
            base, old_edits = register
            nl = "\r\n" if "\r\n" in base else "\n"
            text = base if not base or base.endswith(("\n", "\r")) else base + nl
            text += "".join(f"| {edit} | {today.isoformat()} | {_cell(source_file)} | {_cell(detail)} | "
                            f"{_cell(by)} |{nl}" for edit, detail in entries)
            edits_path = root / EDITS_FILE
            edits_path.parent.mkdir(parents=True, exist_ok=True)
            written.append((edits_path, old_edits))
            _atomic_write(edits_path, text)
            index = root / "knowledge" / "index.md"
            if index.is_file():
                listed = _decode(index)
                if not re.search(rf"(?<![\w./\-]){re.escape(_EDITS_REL)}(?![\w.\-])", listed):
                    sep = "" if not listed or listed.endswith("\n") else "\n"
                    written.append((index, listed))
                    _atomic_write(index, listed + sep + f"| {_EDITS_REL} | domain | diagram edits register | TBD |\n")
        _atomic_write(path, new_text)
    except (OSError, UnicodeDecodeError) as exc:
        for target, before in reversed(written):
            try:
                if before is None:
                    target.unlink(missing_ok=True)
                else:
                    target.write_bytes(before.encode("utf-8"))
            except OSError:
                pass
        return str(exc)
    return None


def apply_difference(path: Path, root: Path, diff: Difference, source_file: str, by: str, today: date,
                     templates_dir: Path) -> list[CheckResult]:
    """Write `diff` into the tables of the diagram artifact `path` (see `_edit_tables`); every applied change gets a
    row `EDIT-NNN` in `knowledge/diagrams/edits.md` (created from the template, listed in the index): the `add` rows
    first, whose new table rows get `Source: EDIT-NNN`, then the others (rename, move, remove, ...), whose table rows
    keep their Source.
    `ambiguous` changes are skipped. An approved artifact becomes a draft with its version raised. `edits.md` is
    written first and the artifact last; when a write fails, the files already written are put back."""
    path, root = Path(path), Path(root)
    if diff.layout_only:
        return [_result("diagram.import", CheckStatus.PASSED,
                        "layout only: no change to the tables; nothing written", path)]

    def fail(message: str) -> list[CheckResult]:
        return [_result("diagram.import", CheckStatus.FAILED, f"{message}; nothing written", path)]

    art = parse_artifact(path) if path.is_file() else None
    if art is None:
        return fail("file not found")
    if not isinstance(art, Artifact):
        return [art, *fail("the artifact cannot be read")]
    kind = art.meta.get("artifact")
    if kind != "diagram":
        return fail(f"artifact '{kind}' is not a diagram")
    dtype = str(art.meta.get("diagram_type") or "")
    if dtype not in DIAGRAM_TYPES:
        return fail(f"diagram_type '{dtype}' not in {', '.join(DIAGRAM_TYPES)}")
    if diff.audience not in ("business", "tech"):
        return fail(f"view '{diff.audience}' is not business or tech")
    applied = [c for c in diff.changes if c.action != "ambiguous"]
    held = len(diff.changes) - len(applied)
    if not applied:
        return [_result("diagram.import", CheckStatus.PASSED, f"0 change(s) applied; {held} not applied", path)]
    s = schema_for(dtype)
    foreign = sorted({c.row.kind for c in applied if isinstance(c.row, Node)} - s.kinds)
    if foreign:
        return fail(f"the difference is not for a {dtype} diagram (kind {', '.join(foreign)})")
    if s.group_table is None and any(c.element == "group" or (isinstance(c.row, Node) and c.row.group)
                                     for c in applied):
        return fail(f"groups are not part of a {dtype} diagram; the difference is not for it")
    d, problems = parse_diagram(path, dtype)
    broken = [r for r in problems if r.status is CheckStatus.FAILED]
    if broken:
        return [*broken, *fail("the tables cannot be read: " + "; ".join(r.message for r in broken))]

    adds = [c for c in applied if c.action == "add"]
    recorded = adds + [c for c in applied if c.action != "add"]  # adds keep the numbers they had before
    try:
        text = _decode(path)
        register = edits_register(root, templates_dir, today) if recorded else None
    except (OSError, UnicodeDecodeError) as exc:
        return fail(f"cannot read: {exc}")
    if recorded and register is None:
        return fail("template edits.md not found")
    start = next_edit(register[0]) if register else 1
    numbers = {id(c): f"EDIT-{start + i:03d}" for i, c in enumerate(recorded)}
    sources = {id(c): numbers[id(c)] for c in adds}
    try:
        new_text = _edit_tables(text, d, diff.audience, applied, sources, diff.seen)
    except _NotApplied as exc:
        return fail(str(exc))
    reopened = None
    if art.meta.get("status") == "approved":
        reopened = bump_minor(art.meta.get("version"))
        if reopened is None:
            return fail(f"the artifact is approved and its version {art.meta.get('version')!r} cannot be raised")
        edited = _reopen(new_text, reopened)
        if edited == new_text:
            return fail("the artifact is approved and its status could not be set to draft")
        new_text = edited

    error = write_with_register(root, path, new_text, register,
                                [(numbers[id(c)], c.detail) for c in recorded], source_file, by, today)
    if error:
        return fail(f"cannot write: {error}")
    message = f"{len(applied)} change(s) applied" + (f"; {held} not applied" if held else "")
    if reopened:
        message += f"; new draft version {reopened}"
    return [_result("diagram.import", CheckStatus.PASSED, message, path)]
