"""Checks of the consequence flag register for the gate: the register itself, one change, unassigned flags and
the flags found in one artifact. Reading only; `flags.py` is the only writer.

Messages say what was seen or not looked at, never that something is fine: the allowed wording is `nothing seen`.
"""
from __future__ import annotations

import re
from pathlib import Path
from typing import TYPE_CHECKING, Iterable

from .results import CheckResult, CheckStatus

if TYPE_CHECKING:  # pragma: no cover
    from .flags import Flag

_STATUSES = ("open", "handed-over", "not-applicable", "addressed", "accepted")
_DECISION_STATUSES = _STATUSES + ("unlinked",)
_WAY_KEPT_RE = re.compile(r"^\s*(?:(?:[-*+]|\d+[.)])\s+)?Way kept:\s*([A-Za-z-]+)\s*\(([^)]*)\)\s*:(.*)$")
_PREFIX_RE = re.compile(r"^\d+-")


def _row(check_id: str, status: CheckStatus, message: str, location: Path | str | None = None) -> CheckResult:
    return CheckResult(check_id, status, message, str(location) if location is not None else None)


def _relative(root: Path, target: Path) -> Path | None:
    root, target = Path(root), Path(target)
    if not target.is_absolute():
        target = root / target
    try:
        return target.relative_to(root)
    except ValueError:
        pass
    try:
        return target.resolve().relative_to(root.resolve())
    except (ValueError, OSError):
        return None


def change_dir_of(root: Path, target: Path) -> Path | None:
    """The change folder a record or status file belongs to, else None."""
    root = Path(root)
    rel = _relative(root, Path(target))
    if rel is None:
        return None
    parts = rel.parts
    if len(parts) == 4 and parts[:2] == (".zavisha", "changes") and parts[3] == "change.md":
        folder = root / ".zavisha" / "changes" / parts[2]
        return folder if folder.is_dir() else None
    from . import trace
    if len(parts) == 4 and parts[:2] == ("openspec", "changes") and parts[3] == "proposal.md":
        return trace.find_change_dir(root, parts[2])
    if len(parts) == 3 and parts[0] == "specs" and parts[2] == "spec.md":
        found = trace.find_change_dir(root, parts[1])
        if found is None and _PREFIX_RE.match(parts[1]):
            found = trace.find_change_dir(root, _PREFIX_RE.sub("", parts[1], count=1))
        return found
    return None


def _blank(value: str) -> bool:
    return not value.strip() or value.strip() == "-"


def check_register(root: Path) -> list[CheckResult]:
    from . import flags
    try:
        reg = flags.load(root)
    except flags.RegisterError as exc:
        return [exc.result]
    if reg is None:
        return []
    path = flags.register_path(root)
    problems: list[str] = []
    for f in reg.flags:
        if f.area not in flags.AREAS:
            problems.append(f"{f.id}: unknown area '{f.area}'")
        if f.status not in _STATUSES:
            problems.append(f"{f.id}: unknown status '{f.status}'")
    for d in reg.decisions:
        if d.status not in _DECISION_STATUSES:
            problems.append(f"{d.flag}: decision with unknown status '{d.status}'")
        if _blank(d.reason):
            problems.append(f"{d.flag}: decision of {d.date} has no reason")
        if _blank(d.by):
            problems.append(f"{d.flag}: decision of {d.date} has no role")
    ids = [f.id for f in reg.flags]
    problems += [f"{i}: listed more than once" for i in dict.fromkeys(ids) if ids.count(i) > 1]
    problems += [f"{i}: a decision on a flag that is not in the register"
                 for i in dict.fromkeys(d.flag for d in reg.decisions) if i not in ids]
    named = [look.result.removeprefix("flags:").strip() for look in reg.looks if look.result.startswith("flags:")]
    problems += [f"{i}: a coverage row names a flag that is not in the register"
                 for i in dict.fromkeys(named) if i not in ids]
    for f in reg.flags:
        decided = [d for d in reg.decisions if d.flag == f.id and d.status != "unlinked"]
        expected = decided[-1].status if decided else "open"
        if f.status != expected:
            problems.append(f"{f.id}: status is '{f.status}' but the register's decisions give '{expected}'")
    if not problems:
        return [_row("flags.register", CheckStatus.PASSED,
                     f"{len(reg.flags)} flag(s), {len(reg.decisions)} decision(s) read", path)]
    return [_row("flags.register", CheckStatus.FAILED, p, path) for p in problems]


def required_way(flags: Iterable["Flag"]) -> str | None:
    return "full" if any(f.status != "not-applicable" for f in flags) else None


def _describe(items: Iterable["Flag"]) -> str:
    return ", ".join(f"{f.id} ({f.area}, {f.status})" for f in items)


def _kept_ids(text: str, way: str) -> set[str]:
    out: set[str] = set()
    for line in text.splitlines():
        m = _WAY_KEPT_RE.match(line)
        if not m or m.group(1) != way:
            continue
        if not line.rsplit(":", 1)[1].strip():
            continue
        out |= {t.strip() for t in m.group(2).split(",") if t.strip()}
    return out


def check_change(root: Path, target: Path) -> list[CheckResult]:
    from . import flags
    from .artifact import Artifact, parse_artifact
    folder = change_dir_of(root, target)
    if folder is None:
        return []
    record = folder / "change.md"
    art = parse_artifact(record)
    if not isinstance(art, Artifact):
        return [art]
    try:
        reg = flags.load(root)
    except flags.RegisterError as exc:
        return [exc.result]
    path = flags.register_path(root)
    name = folder.name
    mine = [f for f in (reg.flags if reg else []) if name in f.changes]
    if "flags" not in art.sections and not mine:  # with a linked flag the change is checked like any other
        return [_row("flags.open", CheckStatus.SKIPPED, "a change record made before consequence flags", record)]
    results: list[CheckResult] = []

    unresolved = [f for f in mine if f.status in flags.UNRESOLVED]
    if unresolved:
        results.append(_row("flags.open", CheckStatus.UNVERIFIED,
                            f"unresolved flags of {name}: {_describe(unresolved)}", path))
    else:
        results.append(_row("flags.open", CheckStatus.PASSED, f"no unresolved flag is linked to {name}", path))

    state = flags.coverage(reg, name) if reg else {a: "missing" for a in flags.AREAS}
    missing = [a for a in flags.AREAS if state[a] == "missing"]
    unclear = [a for a in flags.AREAS if state[a] == "cannot tell"]
    if missing or unclear:
        parts = []
        if missing:
            parts.append(f"not looked at: {', '.join(missing)}")
        if unclear:
            parts.append(f"cannot tell: {', '.join(unclear)}")
        results.append(_row("flags.coverage", CheckStatus.UNVERIFIED,
                            f"{name}: " + "; ".join(parts) + "; run /zavisha:flags", path))
    else:
        results.append(_row("flags.coverage", CheckStatus.PASSED, f"every area was looked at for {name}", path))

    way = str(art.meta.get("way") or "")
    if way in ("team", "explore") and required_way(mine) == "full":
        kept = _kept_ids(art.sections.get("way-changes", ""), way)
        uncovered = [f.id for f in mine if f.status != "not-applicable" and f.id not in kept]
        if uncovered:
            results.append(_row("flags.way", CheckStatus.UNVERIFIED,
                                f"way is {way} but flags need full; no 'Way kept' line in way-changes for "
                                f"{', '.join(uncovered)}", record))
        else:
            results.append(_row("flags.way", CheckStatus.PASSED,
                                f"the lighter way {way} is kept by a recorded decision", record))
    elif way != "full" and required_way(mine) == "full":
        results.append(_row("flags.way", CheckStatus.UNVERIFIED,
                            f"flags need the way full, but the record's way is '{way or 'missing'}'", record))
    else:
        results.append(_row("flags.way", CheckStatus.PASSED, "the way of this change needs no further decision",
                            record))
    return results + check_unassigned(root)


def check_unassigned(root: Path) -> list[CheckResult]:
    from . import flags
    try:
        reg = flags.load(root)
    except flags.RegisterError:
        return []
    if reg is None:
        return []
    count = sum(1 for f in reg.flags if f.status in flags.UNRESOLVED and not f.changes)
    if not count:
        return []
    return [_row("flags.unassigned", CheckStatus.UNVERIFIED,
                 f"{count} open or handed-over flag(s) belong to no change", flags.register_path(root))]


def check_artifact_flags(root: Path, target: Path) -> list[CheckResult]:
    from . import flags
    rel = _relative(Path(root), Path(target))
    if rel is None:
        return []
    names = {rel.as_posix()}
    if rel.parts and rel.parts[0] == "knowledge" and len(rel.parts) > 1:
        names.add(Path(*rel.parts[1:]).as_posix())
    try:
        reg = flags.load(root)
    except flags.RegisterError as exc:
        return [exc.result]
    if reg is None:
        return []
    found = [f for f in reg.flags if ":" in f.found_by and f.found_by.split(":", 1)[1].strip() in names]
    if not found:
        return []
    path = flags.register_path(root)
    unresolved = [f for f in found if f.status in flags.UNRESOLVED]
    if unresolved:
        return [_row("flags.open", CheckStatus.UNVERIFIED,
                     f"unresolved flags found in this file: {_describe(unresolved)}", path)]
    return [_row("flags.open", CheckStatus.PASSED, "no unresolved flag was found in this file", path)]
