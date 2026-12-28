"""Adding, replacing and removing a specialisation on named work items: all items or none, then the totals.

For an estimate of past work also: dropping a work item and writing the last commit covered.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path

from .diagram_table_write import _ending, _locate, _row_text, _set_cells, _Table
from .estimate_calc import write_totals
from .estimate_digest import is_frozen
from .estimate_people import is_hour_code, split_code
from .estimate_spec import Effort, Estimate, is_estimate_path, load_estimate, parse_range
from .estimate_tables import edit_row, write_text
from .knowledge_checks import _split_row, table_rows
from .results import CheckResult, CheckStatus

_CHECK_ID = "estimate.effort"
_COMMIT_RE = re.compile(r"none|[0-9a-f]{4,40}")
# What every affected row gets: the hours are to be confirmed again.
_PROPOSED = {"Confirmed": "", "Status": "proposed", "Confirmed by": ""}


def _bare(cell: str) -> str:
    return cell.strip().strip("*`").strip()


def _fail(message: str, location: str) -> CheckResult:
    return CheckResult(_CHECK_ID, CheckStatus.FAILED, message, location)


@dataclass
class _File:
    """An estimate that may be changed: its text, its effort table and its effort rows by (role, item)."""

    path: Path
    root: Path
    est: Estimate
    text: str
    lines: list[str]
    table: _Table
    rows: dict[tuple[str, str], list[Effort]]

    def row(self, role: str, item: str, found: list[CheckResult]) -> Effort | None:
        """The one row of (role, item), or None. More than one, or one that cannot be edited, is added to `found`."""
        same = self.rows.get((role, item), [])
        if len(same) > 1:
            found.append(_fail(f"{role} / {item}: is in more than one effort row", str(self.path)))
        elif same and same[0].line - 1 not in self.table.body:
            found.append(_fail(f"{role} / {item}: the row is not in the first effort table",
                               f"{self.path}:{same[0].line}"))
        return same[0] if same else None


def _open(path: Path, items: list[str], roles: tuple[str, ...]) -> _File | list[CheckResult]:
    """The file with the common rules checked; else one failed result per problem."""
    where = str(path)
    resolved = path.resolve()
    if not is_estimate_path(resolved):
        return [_fail("the file is not in knowledge/estimates/<slug>/", where)]
    est = load_estimate(path)
    if isinstance(est, CheckResult):
        return [_fail(est.message, est.location or where)]
    if is_frozen(est.art):
        return [_fail("the estimate is approved or sent and is not changed", where)]
    try:
        text = path.read_bytes().decode("utf-8")
    except (OSError, UnicodeDecodeError):
        return [_fail("the file cannot be read", where)]
    lines = text.splitlines(keepends=True)
    table = _locate(lines, ("effort",)).get("effort")
    if table is None:
        return [_fail("there is no effort table", where)]

    root = resolved.parents[3]
    found: list[CheckResult] = []
    if not items:
        found.append(_fail("no work items are named", where))
    if len(set(items)) != len(items):
        found.append(_fail("a work item is named more than once", where))
    known = {_bare(i.id) for i in est.items}
    found += [_fail(f"{item}: is not a work item of this file", where)
              for item in dict.fromkeys(items) if item not in known]
    if not all(is_hour_code(role, root) for role in roles):
        found.append(_fail("the role is not a ROLE- or STK- id or a known specialisation code", where))
    if found:
        return found

    rows: dict[tuple[str, str], list[Effort]] = {}
    for row in est.effort:
        rows.setdefault((_bare(row.role), _bare(row.item)), []).append(row)
    return _File(path, root, est, text, lines, table, rows)


def _save(file: _File, updates: dict[int, dict[str, str]], dropped: set[int],
          appended: list[dict[str, str]]) -> list[CheckResult]:
    """Write the changed rows (`updates` and `dropped` by line index), then the totals; without totals, take back."""
    header = file.table.header
    newline = _ending(file.lines[file.table.first])[1] or "\n"
    out: list[str] = []
    for index, line in enumerate(file.lines):
        if index not in dropped:
            out.append(_set_cells(line, header, updates[index]) if index in updates else line)
        if index == file.table.last and appended:
            if out and not _ending(out[-1])[1]:
                out[-1] += newline
            out += [_row_text(header, values) + newline for values in appended]

    write_text(file.path, "".join(out))
    failed = [r for r in write_totals(file.path) if r.status != CheckStatus.PASSED]
    if failed:  # all or nothing
        write_text(file.path, file.text)
        return [_fail(r.message, r.location or str(file.path)) for r in failed]
    return [CheckResult(_CHECK_ID, CheckStatus.PASSED,
                        f"{len(updates) + len(appended)} rows are now proposed, {len(dropped - _templates(file))} "
                        "removed", str(file.path))]


def _templates(file: _File) -> set[int]:
    """The line indexes of the template rows of the effort table."""
    found = set()
    for index in file.table.body:
        cells = _split_row(_ending(file.lines[index])[0])
        if cells and _bare(cells[0]).startswith("<"):
            found.add(index)
    return found


def set_hours(path, item: str, role: str, proposed: str, reason: str) -> list[CheckResult]:
    """Propose hours of `role` on `item`: change its row, or add one."""
    path = Path(path)
    file = _open(path, [item], (role,))
    if not isinstance(file, _File):
        return file
    found: list[CheckResult] = []
    try:
        ordered = parse_range(proposed).ordered
    except ValueError:
        ordered = False
    if not ordered:
        found.append(_fail("the hours must be 'low / likely / high' with 0 <= low <= likely <= high", str(path)))
    if len(reason.split()) < 3:
        found.append(_fail("the reason must have at least 3 words", str(path)))
    row = file.row(role, item, found)
    if found:
        return found

    values = {"Proposed": proposed.strip(), "Reason": " ".join(reason.splitlines()), **_PROPOSED}
    updates = {} if row is None else {row.line - 1: values}
    appended = [{"Role": role, "Work item": item, **values}] if row is None else []
    return _save(file, updates, _templates(file), appended)


def replace_role(path, items: list[str], source: str, target: str) -> list[CheckResult]:
    """Give the work of `source` on every named item to `target`; rows of both on one item are merged."""
    path = Path(path)
    file = _open(path, items, (source, target))
    if not isinstance(file, _File):
        return file
    if source == target:
        return [_fail("the two roles are the same", str(path))]
    base = split_code(source)[0]
    if base.startswith("SPEC-") and base == split_code(target)[0]:
        return [_fail("hours are not moved between modes of one specialisation; propose new rows with `effort set` "
                      "and change the scenario with `scenario set`", str(path))]

    found: list[CheckResult] = []
    updates: dict[int, dict[str, str]] = {}
    dropped: set[int] = set()
    for item in items:
        before = len(found)
        old = file.row(source, item, found)
        new = file.row(target, item, found)
        if old is None:
            found.append(_fail(f"{item}: there is no effort row of {source}", str(path)))
            continue
        if len(found) > before:  # a problem of another item does not hide the ones of this item
            continue
        if new is None:
            updates[old.line - 1] = {"Role": target, **_PROPOSED}
            continue
        first, second = new.hours(), old.hours()
        if first is None or second is None:
            found.append(_fail(f"{item}: the hours of the two rows cannot be read", f"{path}:{new.line}"))
            continue
        updates[new.line - 1] = {"Proposed": (first + second).text(), "Reason": f"{new.reason}; {old.reason}",
                                 **_PROPOSED}
        dropped.add(old.line - 1)
    if found:
        return found
    return _save(file, updates, dropped, [])


def _write_with_totals(path: Path, before: str, after: str, message: str) -> list[CheckResult]:
    """Write `after`, then the totals; without totals, put `before` back."""
    write_text(path, after)
    failed = [r for r in write_totals(path) if r.status != CheckStatus.PASSED]
    if failed:  # all or nothing
        write_text(path, before)
        return [_fail(r.message, r.location or str(path)) for r in failed]
    return [CheckResult(_CHECK_ID, CheckStatus.PASSED, message, str(path))]


def drop_item(path, item: str, reason: str) -> list[CheckResult]:
    """Take a work item out of an estimate of past work and list it, by name, as not estimated."""
    path = Path(path)
    file = _open(path, [item], ())
    if not isinstance(file, _File):
        return file
    where = str(path)
    if not file.est.past_work:
        return [_fail("only an estimate of past work drops a work item", where)]

    tables = _locate(file.lines, ("work-items", "effort", "coverage", "not-estimated"))
    missing = [name for name in ("work-items", "coverage", "not-estimated") if name not in tables]
    if missing:
        return [_fail(f"there is no {name} table", where) for name in missing]

    found: list[CheckResult] = []
    same = [i for i in file.est.items if _bare(i.id) == item]
    if len(same) > 1:
        found.append(_fail(f"{item}: is in more than one work-items row", where))
    name = same[0].name
    own_id = re.compile(rf"(?<![A-Za-z0-9]){re.escape(item)}(?![0-9])", re.IGNORECASE)
    if not reason.strip():
        found.append(_fail("the reason must not be empty", where))
    if own_id.search(reason) or own_id.search(name):
        found.append(_fail(f"{item}: neither the name nor the reason may hold the id of the removed item", where))

    effort = [row for row in file.est.effort if _bare(row.item) == item]
    for section, rows in (("work-items", same), ("effort", effort)):
        found += [_fail(f"{item}: the row is not in the first {section} table", f"{path}:{row.line}")
                  for row in rows if row.line - 1 not in tables[section].body]

    kind = _bare(same[0].kind)
    updates: dict[int, tuple[list[str], dict[str, str]]] = {}
    for row in file.est.coverage:
        ids = [_bare(i) for i in row.items]
        if _bare(row.kind) != kind and item not in ids:
            continue
        if row.line - 1 not in tables["coverage"].body:
            found.append(_fail(f"{item}: the row is not in the first coverage table", f"{path}:{row.line}"))
            continue
        left = [i for i in ids if i != item]
        values = {"Items": ", ".join(left) or "none"}
        if not left and not row.reason.strip():
            values["Reason"] = "not done"
        updates[row.line - 1] = (tables["coverage"].header, values)
    if found:
        return found

    target = tables["not-estimated"]
    dropped = {row.line - 1 for row in (*same, *effort)}
    for index in target.body:
        cells = _split_row(_ending(file.lines[index])[0])
        if cells and (_bare(cells[0]).startswith("<") or _bare(cells[0]).endswith("-NNN")):
            dropped.add(index)
    newline = _ending(file.lines[target.first])[1] or "\n"
    added = _row_text(target.header, {"Requirement": name, "Reason": " ".join(reason.split())})

    out: list[str] = []
    for index, line in enumerate(file.lines):
        if index not in dropped:
            out.append(_set_cells(line, *updates[index]) if index in updates else line)
        if index == target.last:
            if out and not _ending(out[-1])[1]:
                out[-1] += newline
            out.append(added + newline)
    return _write_with_totals(path, file.text, "".join(out), f"{item} is removed and listed as not estimated")


def set_last_commit(path, commit: str) -> list[CheckResult]:
    """Write `commit` into the `Last commit` row of the context of an estimate of past work."""
    path = Path(path)
    where = str(path)
    if not is_estimate_path(path.resolve()):
        return [_fail("the file is not in knowledge/estimates/<slug>/", where)]
    est = load_estimate(path)
    if isinstance(est, CheckResult):
        return [_fail(est.message, est.location or where)]
    if is_frozen(est.art):
        return [_fail("the estimate is approved or sent and is not changed", where)]
    if not est.past_work:
        return [_fail("only an estimate of past work has a last commit", where)]
    if not _COMMIT_RE.fullmatch(commit):
        return [_fail("the last commit must be 'none' or 4 to 40 of 0-9 and a-f", where)]
    row = next((r for r in table_rows(path, "context") if _bare(r.cells[0]).lower() == "last commit"), None)
    if row is None:
        return [_fail("the context table has no 'Last commit' row", where)]
    try:
        before = path.read_bytes().decode("utf-8")
        after = edit_row(before, "context", row.line, {"Value": commit})
    except (OSError, ValueError) as exc:
        return [_fail(str(exc), where)]
    return _write_with_totals(path, before, after, "the last commit is written")


def remove_role(path, items: list[str], role: str) -> list[CheckResult]:
    """Delete the rows of `role` on the named items; every item keeps at least one effort row."""
    path = Path(path)
    file = _open(path, items, (role,))
    if not isinstance(file, _File):
        return file

    found: list[CheckResult] = []
    dropped: set[int] = set()
    for item in items:
        row = file.row(role, item, found)
        if row is None:
            found.append(_fail(f"{item}: there is no effort row of {role}", str(path)))
            continue
        if not any(_bare(r.item) == item and _bare(r.role) != role for r in file.est.effort):
            found.append(_fail(f"{item}: no effort row would be left", str(path)))
            continue
        dropped.add(row.line - 1)
    if found:
        return found
    return _save(file, {}, dropped, [])
