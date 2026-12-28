"""The plan file of one release (knowledge/releases/REL-NNN.md): create, refresh by section, read back.

A write replaces only the table rows of its own section and only the cells it has to; other text and the line endings
stay byte for byte, and the file is replaced atomically. Only a `draft` or `in-review` plan can change. In the file,
the hyphen of a knowledge id inside a value from outside is a non-breaking hyphen, so that the knowledge checks do not
read it as a reference; reading turns it back."""
from __future__ import annotations

import hashlib
import json
import re
from datetime import date, datetime
from pathlib import Path
from typing import Sequence

from .analysis_spec import create_artifact
from .artifact import parse_text
from .chain import RegisterError, _atomic_write, _table_span
from .knowledge_checks import ID_PREFIXES, _split_row
from .release_spec import (ACCEPTANCE_RESULTS, ARTIFACT, COLUMNS, FINDING_DECISIONS, PASSED, FAILED, RESULT_STATES,
                           SEVERITIES, TRACE_STATES, AcceptanceRow, FindingRow, Plan, Profile, ReleaseError,
                           RunResult, ScanResult, Scope, Step, ThreatRow, TraceRow, one_line)
from .results import CheckStatus

CHECK_ID = "release.plan"
_OPEN = ("draft", "in-review")
_HYPHEN = "\u2011"  # non-breaking hyphen
_PREFIX = "|".join(ID_PREFIXES)
_ID_HYPHEN_RE = re.compile(rf"\b({_PREFIX})-(?=\d)")
_ID_SAFE_RE = re.compile(rf"\b({_PREFIX}){_HYPHEN}(?=\d)")
_UNKNOWN_RE = re.compile(r"(REQ|NFR) (\d+)")
_PIPE_RE = re.compile(r"(?<!\\)\|")
_ITEM_RE = re.compile(r"(?<!`)(`+)(?!`)(.*?)(?<!`)\1(?!`)")
_SECRET_KEY_RE = re.compile(r":\d+:(?:[0-9a-f]{12}|files)$")
_PACKAGE_KEY_RE = re.compile(r"^[^:]+:[^/]+/")
# (section, column) -> the values a cell may hold
_ALLOWED = {("trace", 3): TRACE_STATES, ("checks", 1): RESULT_STATES, ("findings", 3): SEVERITIES,
            ("findings", 4): FINDING_DECISIONS, ("acceptance", 4): ACCEPTANCE_RESULTS}


def finding_key(key: str) -> str:
    """A scan finding's key as the first word of the `Finding` cell: without whitespace and comment brackets."""
    return re.sub(r"[%<>\s]", lambda m: f"%{ord(m.group()):02X}", key)


# --- cells ------------------------------------------------------------------------------------------------------

def _cell(value: object) -> str:
    return _ID_HYPHEN_RE.sub(lambda m: m.group(1) + _HYPHEN, one_line(value))


def _value(cell: str) -> str:
    return _ID_SAFE_RE.sub(r"\1-", cell)


def _line(cells: Sequence[str]) -> str:
    return "| " + " | ".join(cells) + " |"


def _list_cell(items: Sequence[str]) -> str:
    out = []
    for item in items:
        text = _cell(item)
        fence = "`" * (max((len(run) for run in re.findall("`+", text)), default=0) + 1)
        if text.startswith("`") or text.endswith("`"):
            text = f" {text} "
        out.append(f"{fence}{text}{fence}")
    return ", ".join(out) or "none"


def _items(cell: str) -> tuple[str, ...]:
    found = (m.group(2) for m in _ITEM_RE.finditer(cell))
    return tuple(_value(t[1:-1] if t.startswith(" ") and t.endswith(" ") else t) for t in found)


def _requirement_cell(row_id: str, state: str) -> str:
    """An unknown id is written without its hyphen, so that it is not a dead reference."""
    text = one_line(row_id)
    return text.replace("-", " ", 1) if state == "unknown-id" else text


def _requirement(cell: str) -> str:
    match = _UNKNOWN_RE.fullmatch(cell)
    return f"{match.group(1)}-{match.group(2)}" if match else _value(cell)


# --- the document -----------------------------------------------------------------------------------------------

class _Doc:
    """The file as lines split at `\\n`; a `\\r` stays at the end of its line."""

    def __init__(self, path: Path, text: str):
        self.path = path
        self.lines = text.split("\n")

    @classmethod
    def read(cls, path: Path) -> "_Doc":
        path = Path(path)
        try:
            return cls(path, path.read_bytes().decode("utf-8"))
        except (OSError, UnicodeDecodeError):
            raise ReleaseError(CHECK_ID, f"cannot read the plan {path.name}") from None

    @property
    def text(self) -> str:
        return "\n".join(self.lines)

    def refuse(self, why: str) -> ReleaseError:
        return ReleaseError(CHECK_ID, f"{self.path.name}: {why}")

    def meta(self) -> dict:
        art = parse_text(self.text, self.path)
        meta = getattr(art, "meta", None)
        if meta is None:
            raise self.refuse("the frontmatter cannot be read")
        return meta

    def _closing(self) -> int:
        for n, line in enumerate(self.lines[1:], 1):
            if line.strip() == "---":
                return n
        raise self.refuse("the frontmatter cannot be read")

    def set_meta(self, key: str, value: object) -> None:
        if self.meta().get(key) == value:
            return
        end = self._closing()
        eol = "\r" if self.lines[0].endswith("\r") else ""
        line = f"{key}: {json.dumps(value, ensure_ascii=False)}{eol}"
        for n in range(1, end):
            if self.lines[n].startswith(f"{key}:"):
                self.lines[n] = line
                return
        self.lines.insert(end, line)

    def span(self, section: str) -> tuple[int, int]:
        """Line range of the rows of the section's table."""
        marker = f"<!-- section: {section} -->"
        if sum(line.strip() == marker for line in self.lines) > 1:
            raise self.refuse(f"section '{section}' is there twice")
        try:
            start, end = _table_span(self.lines, section, self.path)
        except RegisterError:
            raise self.refuse(f"section '{section}' or its table is missing or damaged") from None
        following = next((line for line in self.lines[end:] if line.strip()), "")
        if following.lstrip().startswith("|"):
            raise self.refuse(f"the table of section '{section}' is split by an empty line")
        return start + 2, end

    def rows(self, section: str) -> list[tuple[str, list[str]]]:
        """(line, cells) of every row; a wrong column count, value or a repeated first cell is refused."""
        start, end = self.span(section)
        out, seen = [], set()
        for n in range(start, end):
            cells = _split_row(self.lines[n])
            if len(cells) != len(COLUMNS[section]):
                raise self.refuse(f"wrong number of columns in section '{section}' at line {n + 1}")
            for column, value in enumerate(cells):
                if value not in _ALLOWED.get((section, column), (value,)):
                    name = COLUMNS[section][column]
                    raise self.refuse(f"unknown value in column '{name}' at line {n + 1}")
            if cells[0] in seen:
                raise self.refuse(f"a repeated row in section '{section}' at line {n + 1}")
            seen.add(cells[0])
            out.append((self.lines[n], cells))
        return out

    def write_rows(self, section: str, lines: Sequence[str]) -> None:
        start, end = self.span(section)
        eol = "\r" if self.lines[start - 1].endswith("\r") else ""
        self.lines[start:end] = [line.rstrip("\r") + eol for line in lines]


def _with_cells(line: str, values: dict[int, str]) -> str:
    """The row with some cells replaced (values already escaped); a cell that reads the same is not touched."""
    old = _split_row(line)
    parts = _PIPE_RE.split(line.rstrip("\r"))
    for column, value in values.items():
        if old[column] != value.replace("\\|", "|"):
            parts[column + 1] = f" {value} "
    return "|".join(parts)


def _open(path: Path) -> tuple[_Doc, str]:
    doc = _Doc.read(path)
    if str(doc.meta().get("status")) not in _OPEN:
        raise doc.refuse("only a draft or in-review plan can change; new code is a new release")
    return doc, doc.text


def _save(doc: _Doc, before: str) -> None:
    if doc.text == before:
        return
    _plan(doc)  # never write a file that cannot be read back
    try:
        _atomic_write(doc.path, doc.text)
    except OSError:
        raise doc.refuse("the file could not be written") from None


# --- reading ----------------------------------------------------------------------------------------------------

def _plan(doc: _Doc) -> Plan:
    meta = doc.meta()

    def read(section: str) -> list[list[str]]:
        return [cells for _, cells in doc.rows(section)]

    def text(key: str) -> str:
        return str(meta.get(key) or "")

    scope = {c[0]: c[1] for c in read("scope")}
    for section in ("deployment", "rollback"):
        read(section)
    trace = tuple(TraceRow(_requirement(c[0]) if c[3] == "unknown-id" else _value(c[0]), _value(c[1]),
                           _items(c[2]), c[3]) for c in read("trace"))
    checks = tuple(RunResult(_value(c[0]), c[1], c[2], c[3], _value(c[4])) for c in read("checks"))
    findings = tuple(FindingRow(*map(_value, c)) for c in read("findings"))
    threats = tuple(ThreatRow(*map(_value, c)) for c in read("threats"))
    acceptance = tuple(AcceptanceRow(_value(c[0]), _value(c[1]), _requirement(c[2]), *map(_value, c[3:]))
                       for c in read("acceptance"))
    return Plan(doc.path.stem, doc.path, text("status"), text("target"), text("base"), text("release_version"),
                text("profile_hash"), text("approved_body"), checks, findings, threats, acceptance, trace,
                _items(scope.get("Migrations", "")), tuple(scope.items()), text("replaces"))


def parse(path: Path) -> Plan:
    return _plan(_Doc.read(path))


def body_hash(path: Path) -> str:
    doc = _Doc.read(path)
    body = "\n".join(doc.lines[doc._closing() + 1:]).replace("\r\n", "\n")
    return hashlib.sha256(body.encode("utf-8")).hexdigest()


# --- writing ----------------------------------------------------------------------------------------------------

def create(root: Path, templates_dir: Path, scope: Scope, profile: Profile, profile_hash: str, release_version: str,
           now: datetime, knowledge_templates: Path | None = None, replaces: str = "") -> Path:
    path, results = create_artifact(Path(root), ARTIFACT, Path(templates_dir), now.date(),
                                    knowledge_templates=knowledge_templates)
    bad = [r.message for r in results if r.status in (CheckStatus.FAILED, CheckStatus.ERROR)]
    if bad:
        raise ReleaseError(CHECK_ID, "; ".join(bad))
    doc, before = _open(path)
    doc.set_meta("release_version", release_version)
    if replaces:
        doc.set_meta("replaces", replaces)
    _write_scope(doc, scope)
    _write_steps(doc, profile)
    doc.set_meta("profile_hash", profile_hash)
    _save(doc, before)
    return path


def refresh(path: Path, *, scope: Scope | None = None, trace: Sequence[TraceRow] | None = None,
            runs: Sequence[RunResult] | None = None, scans: Sequence[ScanResult] | None = None,
            profile: Profile | None = None, profile_hash: str | None = None) -> None:
    doc, before = _open(path)
    if scope is not None:  # first: a new target clears old results, then this call's results are written
        # the table, not the frontmatter: that one is easy to edit by hand, and the results belong to the table
        old = {cells[0]: cells[1] for _, cells in doc.rows("scope")}
        if any(old.get(name) and old[name] != value for name, value in scope_table(scope)[:2]):
            _clear_results(doc)
        _write_scope(doc, scope)
    if trace is not None:
        _write_trace(doc, trace)
        _write_acceptance(doc, trace)
    if runs or scans:
        _write_checks(doc, [*(runs or ()), *(s.run for s in scans or ())])
    for scan in scans or ():
        _write_findings(doc, scan)
    if profile is not None:
        _write_steps(doc, profile)
    if profile_hash is not None:
        doc.set_meta("profile_hash", profile_hash)
    _save(doc, before)


def _scope_cells(scope: Scope) -> list[tuple[str, str]]:
    values = (_cell(scope.base), _cell(scope.target), str(scope.commits), str(len(scope.files)),
              _list_cell(scope.migrations), _list_cell(scope.changes), _list_cell(scope.cards))
    names = ("Base", "Target", "Commits", "Files", "Migrations", "Changes", "Cards")
    return list(zip(names, values))


def scope_table(scope: Scope) -> tuple[tuple[str, str], ...]:
    """The rows of the scope table as `Plan.scope` reads them back."""
    return tuple((name, value.replace("\\|", "|")) for name, value in _scope_cells(scope))


def _write_scope(doc: _Doc, scope: Scope) -> None:
    doc.set_meta("target", scope.target)
    doc.set_meta("base", scope.base)
    doc.write_rows("scope", [_line(row) for row in _scope_cells(scope)])


def _clear_results(doc: _Doc) -> None:
    doc.write_rows("checks", [])
    doc.write_rows("acceptance", [_with_cells(line, {4: "", 5: "", 6: "", 7: ""})
                                  for line, _ in doc.rows("acceptance")])


def _write_steps(doc: _Doc, profile: Profile) -> None:
    def rows(steps: Sequence[Step]) -> list[str]:
        return [_line((_cell(s.id), _cell(s.title), _cell(s.how), "yes" if s.reversible else "no")) for s in steps]

    doc.write_rows("deployment", rows(profile.steps))
    doc.write_rows("rollback", rows(profile.rollback))


def _write_trace(doc: _Doc, trace: Sequence[TraceRow]) -> None:
    merged: dict[str, TraceRow] = {}
    for row in trace:  # two scenarios can share a slug; the table holds an id once
        first = merged.setdefault(row.id, row)
        if first is not row:
            tests = tuple(dict.fromkeys((*first.tests, *row.tests)))
            state = "tested" if tests and first.state != "unknown-id" else first.state
            merged[row.id] = TraceRow(first.id, first.source, tests, state)
    doc.write_rows("trace", [_line((_requirement_cell(r.id, r.state), _cell(r.source), _list_cell(r.tests),
                                    r.state)) for r in merged.values()])


def _write_acceptance(doc: _Doc, trace: Sequence[TraceRow]) -> None:
    """A row for every id that has none. No row is removed and the text of people stays."""
    states = {r.id: r.state for r in trace}
    lines, covered, highest = [], set(), 0
    for line, cells in doc.rows("acceptance"):
        row_id = _requirement(cells[2])
        covered.add(row_id)
        if row_id in states:
            line = _with_cells(line, {2: _requirement_cell(row_id, states[row_id])})
        match = re.fullmatch(r"ACC-(\d+)", _value(cells[0]))
        highest = max(highest, int(match.group(1)) if match else 0)
        lines.append(line)
    for row_id, state in states.items():
        if row_id not in covered:
            highest += 1
            lines.append(_line((f"ACC-{highest:03d}", "", _requirement_cell(row_id, state), "", "", "", "", "")))
    doc.write_rows("acceptance", lines)


def _write_checks(doc: _Doc, results: Sequence[RunResult]) -> None:
    rows = {_value(cells[0]): line for line, cells in doc.rows("checks")}
    for r in results:
        rows[one_line(r.id)] = _line([_cell(v) for v in (r.id, r.state, r.commit, r.at, r.note)])
    doc.write_rows("checks", list(rows.values()))


def scan_of(key: str) -> str | None:
    """The scan a finding row came from; None for a row no scan made."""
    if key.startswith("scan:"):
        return key.removeprefix("scan:")
    if _SECRET_KEY_RE.search(key):
        return "secrets"
    return "dependencies" if _PACKAGE_KEY_RE.match(key) else None


def _write_findings(doc: _Doc, scan: ScanResult) -> None:
    """Keep the number and the decision of a finding that is still there. Only a scan that finished removes rows."""
    found = {finding_key(f.key): [_cell(f"{finding_key(f.key)} {f.what}"), _cell(f.place), _cell(f.severity)]
             for f in scan.findings}
    finished = scan.run.state in (PASSED, FAILED)
    try:
        highest = int(doc.meta().get("last_finding") or 0)
    except (TypeError, ValueError):
        raise doc.refuse("'last_finding' in the frontmatter is not a number") from None
    lines = []
    for line, cells in doc.rows("findings"):
        match = re.fullmatch(r"SEC-(\d+)", _value(cells[0]))
        highest = max(highest, int(match.group(1)) if match else 0)
        key = next(iter(_value(cells[1]).split()), "")
        if key in found:
            line = _with_cells(line, dict(enumerate(found.pop(key), 1)))
        elif finished and scan_of(key) == scan.run.id:
            continue
        lines.append(line)
    for cells in found.values():
        highest += 1
        lines.append(_line([f"SEC-{highest:03d}", *cells, "", "", ""]))
    doc.write_rows("findings", lines)
    if highest:
        doc.set_meta("last_finding", highest)


def _set_row(path: Path, section: str, row_id: str, values: dict[int, str]) -> None:
    doc, before = _open(path)
    rows = doc.rows(section)
    if row_id not in (_value(cells[0]) for _, cells in rows):
        raise doc.refuse(f"there is no row '{one_line(row_id)}' in section '{section}'")
    doc.write_rows(section, [_with_cells(line, values) if _value(cells[0]) == row_id else line
                             for line, cells in rows])
    _save(doc, before)


def _signed(by: str, value: str, allowed: Sequence[str], reason: str, needs_reason: Sequence[str]) -> None:
    if not value or value not in allowed:
        raise ReleaseError(CHECK_ID, f"unknown value '{one_line(value)}'")
    if not _cell(by):
        raise ReleaseError(CHECK_ID, "say who decided")
    if value in needs_reason and not _cell(reason):
        raise ReleaseError(CHECK_ID, f"'{value}' needs a reason")


def set_acceptance(path: Path, acceptance_id: str, result: str, note: str, by: str, day: date) -> None:
    _signed(by, result, ACCEPTANCE_RESULTS, note, ("fail", "not-checked"))
    _set_row(path, "acceptance", acceptance_id,
             {4: result, 5: _cell(note), 6: _cell(by), 7: day.isoformat()})


def set_finding(path: Path, finding_id: str, decision: str, reason: str, by: str) -> None:
    _signed(by, decision, FINDING_DECISIONS, reason, ("fix", "accept"))
    _set_row(path, "findings", finding_id, {4: decision, 5: _cell(reason), 6: _cell(by)})
