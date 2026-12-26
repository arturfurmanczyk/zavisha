"""Adding, changing, removing and promoting scenarios and naming the scenarios of a cost: all or nothing.

Only this module writes the table of the section `scenarios` and the column `Scenarios` of the other costs.
"""
from __future__ import annotations

import re
from collections.abc import Iterable
from dataclasses import dataclass, field, replace
from pathlib import Path

from .artifact import SECTION_RE
from .diagram_table_write import _ending, _is_placeholder, _locate, _row_text, _set_cells, _Table
from .estimate_calc import write_totals
from .estimate_digest import is_frozen
from .estimate_people import is_known, split_code, with_mode
from .estimate_scenarios import (CELL_OF_MODE, MAIN_NAME, MAX_SCENARIOS, MODE_OF_CELL, Scenario, missing_rows,
                                 scenarios, valid_name)
from .estimate_spec import Effort, Estimate, ScenarioRow, is_estimate_path, load_estimate
from .estimate_tables import write_text
from .knowledge_checks import _SEPARATOR_CELL_RE, _body_start, _split_row
from .markdown_scan import FenceTracker
from .results import CheckResult, CheckStatus

_CHECK_ID = "estimate.scenario"
_NO_SCENARIOS = "the estimate has no scenarios; add one with `scenario set`"
_BAD_NAME = "a scenario name has 1 to 30 characters without '|' and ','"
_COLUMNS = ["scenario", "specialisation", "mode"]


def _bare(cell: str) -> str:
    return cell.strip().strip("*`").strip()


def _result(status: CheckStatus, message: str, path: Path) -> CheckResult:
    return CheckResult(_CHECK_ID, status, message, str(path))


def _fail(message: str, path: Path) -> CheckResult:
    return _result(CheckStatus.FAILED, message, path)


@dataclass
class _File:
    """An estimate that may be changed, with the edits to make (all by line index)."""

    path: Path
    root: Path
    est: Estimate
    text: str
    lines: list[str]
    tables: dict[str, _Table]
    updates: dict[int, tuple[list[str], dict[str, str]]] = field(default_factory=dict)
    dropped: set[int] = field(default_factory=set)
    added: dict[int, list[str]] = field(default_factory=dict)  # new rows after a line
    block: tuple[int, list[str]] | None = None  # a new section before a line

    @property
    def newline(self) -> str:
        return (_ending(self.lines[0])[1] if self.lines else "") or "\n"

    def outside(self, section: str, numbers: Iterable[int]) -> list[CheckResult]:
        """One failure for every file line in `numbers` that is not a row of the first table of `section`."""
        table = self.tables.get(section)
        return [_fail(f"line {n}: the row is not in the first {section} table", self.path)
                for n in numbers if table is None or n - 1 not in table.body]

    def changed(self) -> str:
        out: list[str] = []

        def add(rows: list[str]) -> None:
            if out and not _ending(out[-1])[1]:
                out[-1] += self.newline
            out.extend(row + self.newline for row in rows)

        for index, line in enumerate(self.lines):
            if self.block and self.block[0] == index:
                add(self.block[1])
            if index not in self.dropped:
                out.append(_set_cells(line, *self.updates[index]) if index in self.updates else line)
            if index in self.added:
                add(self.added[index])
        if self.block and self.block[0] >= len(self.lines):
            add(self.block[1])
        return "".join(out)

    def save(self, message: str) -> list[CheckResult]:
        """Write the changed file, then the totals; without totals, put the old bytes back."""
        write_text(self.path, self.changed())
        failed = [r for r in write_totals(self.path) if r.status != CheckStatus.PASSED]
        if failed:  # all or nothing
            write_text(self.path, self.text)
            return [CheckResult(_CHECK_ID, CheckStatus.FAILED, r.message, r.location or str(self.path))
                    for r in failed]
        return [_result(CheckStatus.PASSED, message, self.path)]


def _open(path: Path) -> _File | list[CheckResult]:
    resolved = path.resolve()
    if not is_estimate_path(resolved):
        return [_fail("the file is not in knowledge/estimates/<slug>/", path)]
    est = load_estimate(path)
    if isinstance(est, CheckResult):
        return [CheckResult(_CHECK_ID, CheckStatus.FAILED, est.message, est.location or str(path))]
    if is_frozen(est.art):
        return [_fail("the estimate is approved or sent and is not changed", path)]
    try:
        text = path.read_bytes().decode("utf-8")
    except (OSError, UnicodeDecodeError):
        return [_fail("the file cannot be read", path)]
    lines = text.splitlines(keepends=True)
    tables = _locate(lines, ("effort", "other-costs", "scenarios"))
    return _File(path, resolved.parents[3], est, text, lines, tables)


def _find(found: list[Scenario], name: str) -> Scenario | None:
    """The scenario called `name`: the exact one, else one that differs in case only."""
    exact = [s for s in found if s.name == name]
    same = exact or [s for s in found if s.name.casefold() == name.casefold()]
    return same[0] if same else None


def _markers(lines: list[str]) -> list[tuple[int, str]]:
    """(line index, section) of every section marker outside the frontmatter and fenced blocks."""
    fence = FenceTracker()
    found = []
    for index in range(_body_start(lines), len(lines)):
        text = _ending(lines[index])[0]
        if fence.skip(text):
            continue
        marker = SECTION_RE.search(text)
        if marker:
            found.append((index, marker.group(1)))
    return found


def _scenario_table(file: _File) -> list[CheckResult]:
    """Why the scenarios table cannot be written, if it cannot."""
    markers = _markers(file.lines)
    table = file.tables.get("scenarios")
    if table is not None:
        if any(name not in table.header for name in _COLUMNS):
            return [_fail("the first scenarios table has not the columns Scenario, Specialisation, Mode", file.path)]
        return file.outside("scenarios", [row.line for row in file.est.scenario_rows])
    if any(name == "scenarios" for _, name in markers):
        return [_fail("there is no scenarios table", file.path)]
    if not any(name == "context" for _, name in markers):
        return [_fail("there is no context section", file.path)]
    return []


def _new_section(file: _File, rows: list[str]) -> None:
    markers = _markers(file.lines)
    context = next(i for i, (_, name) in enumerate(markers) if name == "context")
    block = ["<!-- section: scenarios -->", "## Scenarios", "", "| Scenario | Specialisation | Mode |",
             "|----------|----------------|------|", *rows]
    if context + 1 < len(markers):
        file.block = (markers[context + 1][0], [*block, ""])
    else:
        blank = bool(file.lines) and not _ending(file.lines[-1])[0].strip()
        file.block = (len(file.lines), block if blank else ["", *block])


def _row(table_header: list[str], name: str, base: str, mode: str) -> str:
    return _row_text(table_header, {"scenario": name, "specialisation": base, "mode": CELL_OF_MODE[mode]})


def _spec_rows(est: Estimate) -> list[Effort]:
    return [row for row in est.effort if _bare(row.role).startswith("SPEC-")]


def _used(row: Effort, found: list[Scenario]) -> bool:
    base, mode = split_code(_bare(row.role))
    return any(s.modes.get(base) == mode for s in found)


def _listed(rows: list[Effort]) -> str:
    return ", ".join(f"{_bare(r.role)} / {_bare(r.item)}" for r in rows)


def _pairs(pairs: list[tuple[str, str]]) -> str:
    return ", ".join(f"{code} / {item}" for item, code in pairs)


@dataclass
class _Removal:
    """The rows that become unused, what is left and what is missing afterwards."""

    rows: list[Effort]
    confirmed: list[Effort]
    lost: list[tuple[str, str, str]]  # (item, base, new code) of the pairs that would have no row
    after: Estimate  # the new scenarios with the rows that stay
    before_removal: Estimate  # the new scenarios with all rows


def _removal(est: Estimate, before: list[Scenario], after: list[Scenario], target: Scenario) -> _Removal:
    """`before` is empty for a file without scenarios: then every row is used."""
    rows = [r for r in _spec_rows(est) if (not before or _used(r, before)) and not _used(r, after)]
    gone = {r.line for r in rows}
    stay = {(_bare(r.item), split_code(_bare(r.role))[0]) for r in _spec_rows(est) if r.line not in gone}
    lost: list[tuple[str, str, str]] = []
    for row in rows:
        item, base = _bare(row.item), split_code(_bare(row.role))[0]
        if (item, base) in stay:
            continue
        mode = next((s.modes[base] for s in (target, *after) if base in s.modes), None)
        entry = (item, base, with_mode(base, mode or ""))
        if entry not in lost:
            lost.append(entry)
    new_rows = [ScenarioRow(s.name, base, CELL_OF_MODE[mode], 0) for s in after for base, mode in s.modes.items()]
    everything = replace(est, scenario_rows=new_rows)
    return _Removal(rows, [r for r in rows if _bare(r.status) == "confirmed"], lost,
                    replace(everything, effort=[r for r in est.effort if r.line not in gone]), everything)


def _preview(removal: _Removal) -> str:
    missing = set(missing_rows(removal.before_removal)) | {(item, code) for item, _, code in removal.lost}
    return (f"nothing is written; would remove: {_listed(removal.rows) or 'none'} "
            f"(confirmed: {_listed(removal.confirmed) or 'none'}); "
            f"would be missing: {_pairs(sorted(missing)) or 'none'}")


def _removal_problems(file: _File, removal: _Removal, remove_confirmed: bool) -> list[CheckResult]:
    found = [_fail(f"{item}: {base} would have no row; first propose it with `effort set` as {code}", file.path)
             for item, base, code in removal.lost]
    if removal.confirmed and not remove_confirmed:
        found.append(_fail(f"confirmed rows would be removed: {_listed(removal.confirmed)}; "
                           "ask the user and add --remove-confirmed", file.path))
    return found


def set_scenario(path, name: str, modes: dict[str, str], *, preview: bool = False,
                 remove_confirmed: bool = False) -> list[CheckResult]:
    """Change the modes of a scenario, or add it; rows that no scenario counts any more are removed.

    Adding a scenario removes nothing: rows in other modes stay for a scenario that is added next."""
    path = Path(path)
    file = _open(path)
    if not isinstance(file, _File):
        return file
    est = file.est

    found: list[CheckResult] = []
    # The last three would be read back as another name or as a template row.
    if not valid_name(name) or name != _bare(name) or name.startswith("<") or name.endswith("-NNN"):
        found.append(_fail(_BAD_NAME, path))
    for code, mode in modes.items():
        if not (code.startswith("SPEC-") and is_known(code, file.root)):
            found.append(_fail(f"'{code}' is not a SPEC- code of this project without an ending", path))
        elif mode not in MODE_OF_CELL:
            found.append(_fail(f"the mode of {code} must be one of without-ai | ai | native", path))
    if found:
        return found
    given = {code: MODE_OF_CELL[mode] for code, mode in modes.items()}

    before = scenarios(est)
    existing = _find(before, name)
    if before:
        if existing is None and len(before) >= MAX_SCENARIOS:
            return [_fail(f"at most {MAX_SCENARIOS} scenarios", path)]
        target = Scenario(existing.name if existing else name,
                          {**(existing or before[0]).modes, **given})
        after = [target if s is existing else s for s in before]
        if existing is None:
            after.append(target)
    else:
        is_main = name.casefold() == MAIN_NAME
        used: dict[str, set[str]] = {}
        for row in _spec_rows(est):
            base, mode = split_code(_bare(row.role))
            used.setdefault(base, set()).add(mode)
        found = [_fail(f"{base} has rows in more than one mode; make the scenario 'main' first and name its mode",
                       path)
                 for base, seen in used.items() if len(seen) > 1 and not (is_main and base in given)]
        if found:
            return found
        main_modes = {base: min(seen) for base, seen in used.items()}
        if is_main:
            target = Scenario(name, {**main_modes, **given})
            after = [target]
        else:
            target = Scenario(name, {**main_modes, **given})
            after = [Scenario(MAIN_NAME, main_modes), target]
    if any(not s.modes for s in after):
        return [_fail("a scenario needs the mode of at least one specialisation", path)]

    removal = _removal(est, before, after, target)
    waiting = [] if before else removal.rows
    if waiting:
        removal = replace(removal, rows=[], confirmed=[], after=removal.before_removal)
    found = _scenario_table(file) + file.outside("effort", [r.line for r in removal.rows])
    if found:
        return found
    if preview:
        return [_result(CheckStatus.PASSED, _preview(removal), path)]
    found = _removal_problems(file, removal, remove_confirmed)
    if found:
        return found

    file.dropped |= {r.line - 1 for r in removal.rows}
    table = file.tables.get("scenarios")
    if table is None:
        _new_section(file, [_row(_COLUMNS, s.name, base, mode) for s in after for base, mode in s.modes.items()])
    else:
        new_rows: list[str] = []
        anchor = table.last
        if existing is not None:
            own = [r for r in est.scenario_rows if r.scenario == existing.name]
            for row in own:
                if row.specialisation in given:
                    file.updates[row.line - 1] = (table.header, {"mode": CELL_OF_MODE[given[row.specialisation]]})
            listed = {r.specialisation for r in own}
            anchor = max(r.line - 1 for r in own)
            new_rows = [_row(table.header, existing.name, base, mode) for base, mode in given.items()
                        if base not in listed]
        else:
            added = after if not before else [target]
            new_rows = [_row(table.header, s.name, base, mode) for s in added for base, mode in s.modes.items()]
        if new_rows:
            file.added[anchor] = new_rows
            file.dropped |= {i for i in table.body if _is_placeholder(file.lines[i])}

    message = f"scenario '{target.name}' is {'changed' if existing else 'added'}"
    if removal.rows:
        message += f"; removed rows: {_listed(removal.rows)}"
    if waiting:
        message += f"; kept for another scenario: {_listed(waiting)}"
    missing = missing_rows(removal.after)
    if missing:
        message += f"; missing rows: {_pairs(missing)}"
    return file.save(message)


def _existing(path: Path, name: str) -> tuple[_File, list[Scenario], Scenario] | list[CheckResult]:
    """The opened file and its scenario `name`."""
    file = _open(path)
    if not isinstance(file, _File):
        return file
    found = scenarios(file.est)
    if not found:
        return [_fail(_NO_SCENARIOS, path)]
    scenario = _find(found, name)
    if scenario is None:
        return [_fail(f"there is no scenario '{name}'", path)]
    problems = _scenario_table(file)
    return problems or (file, found, scenario)


def remove_scenario(path, name: str, *, preview: bool = False,
                    remove_confirmed: bool = False) -> list[CheckResult]:
    """Remove a scenario with the rows and costs that only it counts."""
    path = Path(path)
    opened = _existing(path, name)
    if isinstance(opened, list):
        return opened
    file, before, scenario = opened
    if scenario is before[0]:
        return [_fail("the main scenario cannot be removed; make another one the main one first", path)]
    est = file.est
    after = [s for s in before if s is not scenario]
    removal = _removal(est, before, after, after[0])

    costs: list[str] = []
    cost_lines: list[int] = []
    for cost in est.costs:
        if scenario.name not in cost.scenarios:
            continue
        cost_lines.append(cost.line)
        left = [n for n in cost.scenarios if n != scenario.name]
        if left:
            table = file.tables.get("other-costs")
            if table is not None:
                file.updates[cost.line - 1] = (table.header, {"scenarios": ", ".join(left)})
        else:
            costs.append(_bare(cost.id))
            file.dropped.add(cost.line - 1)

    found = file.outside("effort", [r.line for r in removal.rows]) + file.outside("other-costs", cost_lines)
    if found:
        return found
    if preview:
        message = f"{_preview(removal)}; would remove costs: {', '.join(costs) or 'none'}"
        return [_result(CheckStatus.PASSED, message, path)]
    found = _removal_problems(file, removal, remove_confirmed)
    if found:
        return found

    file.dropped |= {r.line - 1 for r in removal.rows}
    file.dropped |= {r.line - 1 for r in est.scenario_rows if r.scenario == scenario.name}
    message = f"scenario '{scenario.name}' is removed"
    if removal.rows:
        message += f"; removed rows: {_listed(removal.rows)}"
    if costs:
        message += f"; removed costs: {', '.join(costs)}"
    return file.save(message)


def promote_scenario(path, name: str) -> list[CheckResult]:
    """Make a scenario the main one: move its rows to the top of the table."""
    path = Path(path)
    opened = _existing(path, name)
    if isinstance(opened, list):
        return opened
    file, _, scenario = opened
    body = file.tables["scenarios"].body
    own = [r.line - 1 for r in file.est.scenario_rows if r.scenario == scenario.name]
    order = own + [i for i in body if i not in own]
    original = list(file.lines)
    for place, source in zip(body, order):  # the line breaks stay where they are
        file.lines[place] = _ending(original[source])[0] + _ending(original[place])[1]
    return file.save(f"scenario '{scenario.name}' is now the main one")


def _add_column(file: _File, table: _Table) -> None:
    """Append the column `Scenarios`, empty in every body row."""
    width = len(table.header)
    separator = table.first + 1
    cells = {table.first: " Scenarios |"}
    if separator < len(file.lines):
        parts = _split_row(_ending(file.lines[separator])[0])
        if any(parts) and all(_SEPARATOR_CELL_RE.match(c) for c in parts if c):
            cells[separator] = "----|"
    cells.update({index: "  |" for index in table.body})
    for index, cell in cells.items():
        body, end = _ending(file.lines[index])
        body = body.rstrip()
        parts = re.split(r"(?<!\\)\|", body)[1:]
        if parts and not parts[-1].strip() and body.endswith("|"):
            parts.pop()
        else:
            body += " |"
        filler = "---|" if index == separator else "  |"
        file.lines[index] = body + filler * max(0, width - len(parts)) + cell + end
    table.header.append("scenarios")


def set_cost_scenarios(path, cost: str, names: list[str]) -> list[CheckResult]:
    """Name the scenarios a cost belongs to; none, or all of them, is an empty cell."""
    path = Path(path)
    file = _open(path)
    if not isinstance(file, _File):
        return file
    found = scenarios(file.est)
    if not found:
        return [_fail(_NO_SCENARIOS, path)]
    same = [c for c in file.est.costs if _bare(c.id) == cost]
    if not same:
        return [_fail(f"there is no cost {cost}", path)]
    problems = [_fail(f"there is no scenario '{n}'", path) for n in names if _find(found, n) is None]
    if len(same) > 1:
        problems.append(_fail(f"{cost}: is in more than one other-costs row", path))
    problems += file.outside("other-costs", [c.line for c in same])
    if problems:
        return problems

    written = list(dict.fromkeys(_find(found, n).name for n in names))  # type: ignore[union-attr]
    if len(written) == len(found):
        written = []
    table = file.tables["other-costs"]
    if "scenarios" not in table.header:
        _add_column(file, table)
    file.updates[same[0].line - 1] = (table.header, {"scenarios": ", ".join(written)})
    return file.save(f"{cost} belongs to: {', '.join(written)}" if written else f"{cost} belongs to all scenarios")
