"""Scenarios of an estimate: each names the mode of every specialisation; a view holds the rows of one of them."""
from __future__ import annotations

import re
from dataclasses import dataclass, replace
from pathlib import Path

from .estimate_people import is_known, split_code, with_mode
from .estimate_spec import Effort, Estimate

MAIN_NAME = "main"
MAX_SCENARIOS = 3
SCENARIO_ITEM = "scenario:"  # prefix of the `Item` of a row of the changes table
MODE_OF_CELL = {"without-ai": "", "ai": "ai", "native": "native"}
CELL_OF_MODE = {"": "without-ai", "ai": "ai", "native": "native"}
_NAME_RE = re.compile(r"[^|,\x00-\x1f]{1,30}")


@dataclass(frozen=True)
class Scenario:
    name: str
    modes: dict[str, str]  # base specialisation code -> "" | "ai" | "native"


def _bare(cell: str) -> str:
    return cell.strip().strip("*`").strip()


def valid_name(name: str) -> bool:
    return _NAME_RE.fullmatch(name) is not None and name == name.strip()


def scenarios(est: Estimate) -> list[Scenario]:
    """In the order of first appearance; of two rows of one specialisation in a scenario the first counts."""
    found: dict[str, dict[str, str]] = {}
    seen: set[tuple[str, str]] = set()
    for row in est.scenario_rows:
        modes = found.setdefault(row.scenario, {})
        key = (row.scenario, row.specialisation)
        if key in seen:
            continue
        seen.add(key)
        if row.mode in MODE_OF_CELL:
            modes[row.specialisation] = MODE_OF_CELL[row.mode]
    return [Scenario(name, modes) for name, modes in found.items()]


def _selected(est: Estimate, name: str | None) -> list[Scenario]:
    """All scenarios, or the named one; ValueError for a name the estimate does not have."""
    found = scenarios(est)
    if name is None:
        return found
    named = [s for s in found if s.name == name]
    if not named:
        raise ValueError(f"there is no scenario '{name}'")
    return named


def _in_scenario(row: Effort, scenario: Scenario) -> bool:
    code = _bare(row.role)
    if not code.startswith("SPEC-"):
        return True
    base, mode = split_code(code)
    return scenario.modes.get(base) == mode


def view(est: Estimate, name: str | None = None) -> Estimate:
    """The estimate with the rows and costs of one scenario (the main one by default)."""
    if not est.scenario_rows:
        if name not in (None, MAIN_NAME):
            raise ValueError(f"there is no scenario '{name}'")
        return est
    scenario = _selected(est, name)[0]
    return replace(
        est,
        effort=[row for row in est.effort if _in_scenario(row, scenario)],
        costs=[cost for cost in est.costs if not cost.scenarios or scenario.name in cost.scenarios],
        scenario_rows=[row for row in est.scenario_rows if row.scenario == scenario.name],
    )


def _spec_rows(est: Estimate) -> list[Effort]:
    return [row for row in est.effort if _bare(row.role).startswith("SPEC-")]


def missing_rows(est: Estimate, name: str | None = None) -> list[tuple[str, str]]:
    """(item id, code) of every hour row that a scenario needs and the estimate does not have."""
    if not est.scenario_rows:
        return []
    have = {(_bare(row.item), _bare(row.role)) for row in _spec_rows(est)}
    pairs = {(item, split_code(code)[0]) for item, code in have}
    needed = {(item, with_mode(base, scenario.modes[base]))
              for scenario in _selected(est, name) for item, base in pairs if base in scenario.modes}
    return sorted(needed - have)


def unused_rows(est: Estimate) -> list[Effort]:
    """`SPEC-` rows that no scenario counts."""
    found = scenarios(est)
    if not found:
        return []
    return [row for row in _spec_rows(est) if not any(_in_scenario(row, s) for s in found)]


def structure_problems(est: Estimate, root: Path | None) -> list[tuple[int | None, str]]:
    """What is wrong with the scenarios of the estimate, as (line or None, message)."""
    problems: list[tuple[int | None, str]] = []
    first_lines: dict[str, int] = {}
    listed: set[tuple[str, str]] = set()
    for row in est.scenario_rows:
        name, spec = row.scenario, row.specialisation
        if name not in first_lines:
            first_lines[name] = row.line
            if not valid_name(name):
                problems.append((row.line, f"'{name}': a scenario name has 1 to 30 characters without '|' and ','"))
        if not (spec.startswith("SPEC-") and is_known(spec, root)):
            problems.append((row.line, f"{name} / {spec}: Specialisation must be a known SPEC- code without an ending"))
        if row.mode not in MODE_OF_CELL:
            problems.append((row.line, f"{name} / {spec}: Mode must be one of without-ai | ai | native"))
        if (name, spec) in listed:
            problems.append((row.line, f"{name} / {spec}: listed more than once"))
        listed.add((name, spec))
    if len(first_lines) > MAX_SCENARIOS:
        problems.append((None, f"at most {MAX_SCENARIOS} scenarios, this file has {len(first_lines)}"))
    bases = sorted({split_code(_bare(row.role))[0] for row in _spec_rows(est)})
    for scenario in scenarios(est):
        problems += [(first_lines[scenario.name], f"scenario '{scenario.name}': {base} has no mode")
                     for base in bases if base not in scenario.modes]
    for cost in est.costs:
        problems += [(cost.line, f"{_bare(cost.id)}: unknown scenario '{name}'")
                     for name in cost.scenarios if name not in first_lines]
    return problems
