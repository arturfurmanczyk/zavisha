"""Deterministic B1 checks of architect artifacts (see architecture_spec for the six types).

`check_arch_artifact` runs the required sections, the source check, the reference check, forbidden terms
and the checks of the artifact's type. Table cells are read by header name. Rows whose name cell starts
with `Example:` are placeholders and are ignored. A freshly created template reports failures where its
placeholders break a rule (for example a bare `ASSUMPTION`); it never raises.
"""
from __future__ import annotations

import re
from pathlib import Path
from typing import Callable

import yaml

from .analysis_checks import _cell, _loc, _plain, _r, _terms, _verdict
from .architecture_spec import architecture_type, checked_sections
from .artifact import Artifact, required_sections
from .diagram_host import generated_current, section_current
from .diagram_pictures import sections_mode
from .i18n import languages
from .i18n import text as i18n_text
from .knowledge_checks import collect_ids, file_defined_ids, is_placeholder, table_rows
from .results import CheckResult, CheckStatus
from .tech_profiles import is_secret_path

ADR_STATUSES = ("proposed", "accepted", "superseded", "deprecated")
RAW_DIR_NAME = "raw"            # the folder of unprocessed sources: a code reference never reads from it
MAX_CODE_REF_BYTES = 2 * 1024 * 1024   # a line range is verified only in files up to 2 MB
SIZES = ("S", "M", "L")
PRIORITIES = ("must", "should", "could", "won't")
# Applied per line. Known limits: a Bearer header (`Authorization: Bearer abc...`) and a value on the
# line after its key are not seen.
SECRET_VALUE_RE = re.compile(r"""(?i)(api[_-]?key|secret|password|token)["']?\s*[:=]\s*["']?(?P<value>\S{8,})""")
_VARIABLE_REF_RE = re.compile(r"\$\{[^}]+\}|\$[A-Z_][A-Z0-9_]*|<[^<>]*>|\{\{[^}]*\}\}")
HTTP_METHODS = ("get", "put", "post", "delete", "options", "head", "patch", "trace")
_SOURCE_ID_RE = re.compile(r"\b(?:S|INT|ADR)-\d+\b")
_EDIT_ID_RE = re.compile(r"\bEDIT-\d+\b")  # a row written by a diagram import (`diagram/edits.md`)
_ASSUMPTION_RE = re.compile(r"\bASSUMPTION\b")
_ASSUMPTION_ID_RE = re.compile(r"\bA-\d+\b")
_FILE_REF_RE = re.compile(r'^(?P<path>[^<>|*?"]*?[./\\][^<>|*?"]*?):(?P<start>\d+)(?:-(?P<end>\d+))?$')
_REF_PREFIXES = ("SYS", "CNT", "IF", "ADR")
_YAML_BLOCK_RE = re.compile(r"```ya?ml[ \t]*\n(.*?)```", re.DOTALL)
_MERMAID_RE = re.compile(r"```mermaid[ \t]*\n(.*?)```", re.DOTALL)
_ASYNC_RE = re.compile(r"^[23]\.\d+(?:\.\d+)?$")
_OPENAPI_RE = re.compile(r"^3\.[01](?:\.\d+)?$")
_PLACEHOLDER_CELL_RE = re.compile(r"^<[^<>]*>$")


# the not-drawn text of a generated diagram section in every language Zavisha writes it in
NOT_DRAWN_TEXTS = frozenset(i18n_text("diagram.not_drawn", lang) for lang in languages())


def _not_drawn(body: str) -> bool:
    return any(t in body for t in NOT_DRAWN_TEXTS)


def _unfilled(cell: str) -> bool:
    """A name cell that is an `Example:` marker or still the template's `<...>` or `XXX-NNN` placeholder."""
    text = re.sub(r"[*`]", "", cell).strip()
    return (text.startswith("Example:") or bool(_PLACEHOLDER_CELL_RE.match(text))
            or bool(re.fullmatch(r"[A-Z]+-NNN", text)))


def _rows(art: Artifact, atype) -> list:
    """Table rows of every section of the type (its optional ones too), `Example:` and unfilled `<...>` template rows
    left out."""
    rows = []
    for section in checked_sections(atype):
        for row in table_rows(art.path, section):
            if is_placeholder(row) or any(_unfilled(c) for c in row.cells[:2]):
                continue
            rows.append(row)
    return rows


def _source_cell(row) -> tuple[str, str] | None:
    """(column name, text) of the row's Source or Evidence column; None when the table has neither."""
    for name in ("Source", "Evidence"):
        if name.lower() in [h.strip().lower() for h in (row.header or [])]:
            return name, _cell(row, name)
    return None


# --- code references ---------------------------------------------------------------------------------

_SPLIT_RE = re.compile(r"[\s,;()\[\]`]+")


def code_refs(text: str) -> list[tuple[str, int | None, int | None]]:
    """References in `text`: (path, first line, last line) for `path:LINE[-LINE]`, (path, None, None) for `dir/`."""
    refs = []
    for token in _SPLIT_RE.split(_plain(text)):
        token = token.strip().rstrip(".")
        if not token or "://" in token or "<" in token or ">" in token:
            continue
        m = _FILE_REF_RE.match(token)
        if m:
            start = int(m["start"])
            refs.append((m["path"], start, int(m["end"]) if m["end"] else start))
        elif token.endswith(("/", "\\")) and len(token) > 1:
            refs.append((token, None, None))
    return refs


def _is_absolute(path: str) -> bool:
    return path.startswith(("/", "\\")) or bool(re.match(r"^[A-Za-z]:", path))


def _check_code_ref(root: Path, ref: tuple[str, int | None, int | None], where: str) -> CheckResult | None:
    path, start, end = ref
    shown = path if start is None else f"{path}:{start}" + (f"-{end}" if end != start else "")
    rel = path.replace("\\", "/")
    if _is_absolute(rel) or ".." in rel.split("/"):
        return _r("arch.code-ref", CheckStatus.FAILED, f"{shown} is outside the project root", where)
    if is_secret_path(rel):
        return _r("arch.code-ref", CheckStatus.FAILED,
                  f"{shown} points to a secret file; it is not read, cite another source", where)
    try:
        target = (root / rel).resolve()
        target.relative_to(root.resolve())
    except (OSError, ValueError):
        return _r("arch.code-ref", CheckStatus.FAILED, f"{shown} is outside the project root", where)
    resolved_rel = target.relative_to(root.resolve()).as_posix()
    if is_secret_path(resolved_rel):
        return _r("arch.code-ref", CheckStatus.FAILED,
                  f"{shown} resolves to a secret file (link); it is not read, cite another source", where)
    if RAW_DIR_NAME in (rel.split("/")[0].lower(), resolved_rel.split("/")[0].lower()):
        return _r("arch.code-ref", CheckStatus.FAILED,
                  f"{shown} is in the raw folder of unprocessed sources; it is not read, cite the imported "
                  "source in sources/ instead", where)
    if start is None:
        return None if target.is_dir() else _r("arch.code-ref", CheckStatus.FAILED,
                                               f"directory {shown} does not exist", where)
    if not target.is_file():
        return _r("arch.code-ref", CheckStatus.FAILED, f"file {path} does not exist", where)
    try:
        size = target.stat().st_size
        if size > MAX_CODE_REF_BYTES:
            return _r("arch.code-ref", CheckStatus.UNVERIFIED,
                      f"{path} is larger than {MAX_CODE_REF_BYTES // (1024 * 1024)} MB; the line range "
                      f"{shown} was not verified", where)
        with target.open("rb") as fh:
            data = fh.read(MAX_CODE_REF_BYTES + 1)
        if len(data) > MAX_CODE_REF_BYTES:   # grew while reading
            return _r("arch.code-ref", CheckStatus.UNVERIFIED,
                      f"{path} is larger than {MAX_CODE_REF_BYTES // (1024 * 1024)} MB; the line range "
                      f"{shown} was not verified", where)
        count = len(data.splitlines())
    except OSError as exc:
        return _r("arch.code-ref", CheckStatus.ERROR, f"cannot read {path}: {exc}", where)
    if start < 1 or end < start or end > count:
        return _r("arch.code-ref", CheckStatus.FAILED,
                  f"line {start}" + (f"-{end}" if end != start else "") + f" is outside {path} ({count} lines)", where)
    return None


def _code_refs(rows: list, root: Path, path: Path) -> list[CheckResult]:
    bad, seen = [], 0
    for row in rows:
        cell = _source_cell(row)
        if cell is None:
            continue
        for ref in code_refs(cell[1]):
            seen += 1
            found = _check_code_ref(root, ref, _loc(row))
            if found:
                bad.append(found)
    return bad or [_r("arch.code-ref", CheckStatus.PASSED, f"{seen} code reference(s) resolve", path)]


# --- generic checks ----------------------------------------------------------------------------------

def _change_file(text: str, root: Path) -> bool:
    """True when `text` names an existing Markdown file under `openspec/changes/`, without a line number."""
    for token in _SPLIT_RE.split(_plain(text)):
        token = token.strip().rstrip(".").replace("\\", "/")
        if (token.startswith("openspec/changes/") and token.endswith(".md")
                and ".." not in token.split("/") and (root / token).is_file()):
            return True
    return False


def _valid_source(text: str, root: Path) -> bool:
    if _ASSUMPTION_RE.search(text):
        return bool(_ASSUMPTION_ID_RE.search(text))
    return bool(_SOURCE_ID_RE.search(text) or code_refs(text)) or _change_file(text, root)


def _sources(rows: list, path: Path, root: Path) -> list[CheckResult]:
    """`arch.source`: every row names a source. A row a diagram import wrote (`EDIT-NNN`) is a warning
    (UNVERIFIED), not FAILED: the check scripts keep drawing, and the warning holds back approval until the
    source is replaced."""
    bad = []
    for row in rows:
        cell = _source_cell(row)
        if cell is None or _valid_source(cell[1], root):
            continue
        edit = _EDIT_ID_RE.search(cell[1])
        if edit and not _ASSUMPTION_RE.search(cell[1]):
            bad.append(_r("arch.source", CheckStatus.UNVERIFIED,
                          f"row from a diagram edit {edit.group(0)}; replace with a source (S-NNN, INT-NNN, "
                          "ADR-NNN) or ASSUMPTION with A-NNN", _loc(row)))
        else:
            bad.append(_r("arch.source", CheckStatus.FAILED,
                          f"{cell[0]} '{cell[1]}' is not S-NNN, INT-NNN, ADR-NNN, a code reference, "
                          "an existing openspec/changes file or ASSUMPTION with A-NNN", _loc(row)))
    return _verdict("arch.source", bad, "every row has a valid source", path)


def _own_text(art: Artifact, atype) -> str:
    """Section text (optional sections too) without fenced code and without placeholder rows."""
    kept = []
    for section in checked_sections(atype):
        in_fence = False
        for line in art.sections.get(section, "").splitlines():
            if line.lstrip().startswith("```"):
                in_fence = not in_fence
                continue
            if not in_fence and "Example:" not in line:
                kept.append(line)
    return "\n".join(kept)


def _ref_defined(art: Artifact, atype, root: Path) -> list[CheckResult]:
    knowledge = root / "knowledge"
    defined = set(collect_ids(knowledge)) | file_defined_ids(knowledge) | {str(art.meta.get("id", ""))}
    used = sorted(set(re.findall(rf"\b(?:{'|'.join(_REF_PREFIXES)})-\d+\b", _own_text(art, atype))))
    bad = [_r("arch.ref-defined", CheckStatus.FAILED, f"{ref} is not defined in knowledge/", art.path)
           for ref in used if ref not in defined]
    return _verdict("arch.ref-defined", bad, "every cited SYS-, CNT-, IF- and ADR- is defined", art.path)


# --- per type ----------------------------------------------------------------------------------------

def _solution_concept(art: Artifact, root: Path, rows: list) -> list[CheckResult]:
    """`arch.diagram`. A section generated from the tables (`diagram_host.is_generated`) passes when it is current
    and draws the containers; a warning when containers are listed with no relations (nothing drawn yet). A stale
    or not-drawn generated section is a warning only under `required` (`diagram.section-current` fails it there);
    under `suggested` it passes, the advisory `diagram.section-current` warning carries it alone, so approval is
    not held back. A hand-written section on a concept with relations is a warning (the check script replaces it,
    unless `diagrams.sections: off`); otherwise it keeps the old rule: exactly one Mermaid block, every container in
    it. Under `off` a generated section passes with no warning (nothing diagram-related is reported)."""
    containers = [r for r in rows if r.section == "containers" and re.fullmatch(r"CNT-\d+", r.cells[0].strip())]
    relations = [r for r in rows if r.section == "relations"]
    current = generated_current(art, root, "diagram")
    if current is not None:
        mode = sections_mode(root)
        if mode == "off":  # nothing diagram-related is reported
            return [_r("arch.diagram", CheckStatus.PASSED, "the diagram section is generated from the tables",
                       art.path)]
        if mode != "required" and (not current or _not_drawn(art.sections.get("diagram", ""))):
            # stale or not drawn: the advisory diagram.section-current carries the warning alone
            return [_r("arch.diagram", CheckStatus.PASSED, "the diagram section is generated from the tables; "
                       "diagram.section-current says whether it is current", art.path)]
        if not current:
            return [_r("arch.diagram", CheckStatus.UNVERIFIED, "the generated diagram section differs from the "
                       "tables; run the check script to draw it again", art.path)]
        if _not_drawn(art.sections.get("diagram", "")):
            return [_r("arch.diagram", CheckStatus.UNVERIFIED, "the diagram is not drawn: the tables do not make a "
                       "valid diagram yet; see the diagram check results", art.path)]
        if containers and not relations:
            return [_r("arch.diagram", CheckStatus.UNVERIFIED, "containers are listed but there are no relations: "
                       "the diagram is not drawn yet; add relations rows", art.path)]
        return [_r("arch.diagram", CheckStatus.PASSED, "the diagram section is generated from the tables", art.path)]
    if relations and sections_mode(root) != "off":
        return [_r("arch.diagram", CheckStatus.UNVERIFIED, "the hand-written diagram section will be generated from "
                   "the relations; run the check script", art.path)]
    blocks = _MERMAID_RE.findall(art.sections.get("diagram", ""))
    if len(blocks) != 1:
        return [_r("arch.diagram", CheckStatus.FAILED,
                   f"the diagram section needs exactly one mermaid block, found {len(blocks)}", art.path)]
    missing = [_r("arch.diagram", CheckStatus.FAILED, f"container {r.cells[0].strip()} is not in the diagram", _loc(r))
               for r in containers if not re.search(rf"\b{re.escape(r.cells[0].strip())}\b", blocks[0])]
    return _verdict("arch.diagram", missing, "every container appears in the diagram", art.path)


def _adr(art: Artifact, root: Path, rows: list) -> list[CheckResult]:
    path = art.path
    options = [r for r in rows if r.section == "options"]
    bad: list[CheckResult] = []
    if len(options) < 2:
        bad.append(_r("arch.adr-options", CheckStatus.FAILED,
                      ("no options drafted yet; an ADR needs at least 2" if not options
                       else f"an ADR needs at least 2 options, found {len(options)}"), path))
    for row in options:
        for name in ("Pros", "Cons"):
            value = _cell(row, name)
            if not value or _PLACEHOLDER_CELL_RE.match(value):
                bad.append(_r("arch.adr-options", CheckStatus.FAILED,
                              f"option '{_plain(row.cells[0])}': {name} is empty", _loc(row)))
    status = str(art.meta.get("decision_status", "")).strip().lower()
    if status not in ADR_STATUSES:
        bad.append(_r("arch.adr-options", CheckStatus.FAILED,
                      f"decision_status '{status}' must be one of {', '.join(ADR_STATUSES)}", path))
    decision = art.sections.get("decision", "").lower()
    named = [n for n in (_plain(r.cells[0]) for r in options)
             if n and not _PLACEHOLDER_CELL_RE.match(n) and re.search(rf"(?<!\w){re.escape(n.lower())}(?!\w)", decision)]
    if len(set(named)) > 1:
        bad.append(_r("arch.adr-options", CheckStatus.FAILED,
                      f"the decision names more than one option ({', '.join(sorted(set(named)))})", path))
    elif status == "accepted" and not named:
        bad.append(_r("arch.adr-options", CheckStatus.FAILED,
                      "decision_status is accepted but the decision section names no option", path))
    return _verdict("arch.adr-options", bad, "options, decision and decision_status are consistent", path)


def _secret_lines(text: str) -> list[int]:
    return [i for i, line in enumerate(text.splitlines(), start=1)
            if any(not _VARIABLE_REF_RE.fullmatch(m["value"].rstrip("\"',"))
                   for m in SECRET_VALUE_RE.finditer(line))]


def _interface_spec(art: Artifact, root: Path, rows: list) -> list[CheckResult]:
    path = art.path
    blocks = _YAML_BLOCK_RE.findall(art.sections.get("contract", ""))
    if len(blocks) != 1:
        return [_r("arch.contract", CheckStatus.FAILED,
                   f"the contract section needs exactly one YAML block, found {len(blocks)}", path)]
    try:
        doc = yaml.safe_load(blocks[0])
    except yaml.YAMLError as exc:
        return [_r("arch.contract", CheckStatus.FAILED, f"the contract does not parse as YAML: {exc}", path)]
    if not isinstance(doc, dict):
        return [_r("arch.contract", CheckStatus.FAILED, "the contract is not a YAML mapping", path)]
    bad: list[CheckResult] = []
    openapi, asyncapi = doc.get("openapi"), doc.get("asyncapi")
    if openapi is not None:
        if not _OPENAPI_RE.match(str(openapi)):
            bad.append(_r("arch.contract", CheckStatus.FAILED, f"openapi '{openapi}' must be 3.0.x or 3.1.x", path))
        paths = doc.get("paths") or {}
        for route, item in (paths.items() if isinstance(paths, dict) else []):
            for method, op in (item.items() if isinstance(item, dict) else []):
                if method.lower() in HTTP_METHODS and not (isinstance(op, dict) and op.get("responses")):
                    bad.append(_r("arch.contract", CheckStatus.FAILED,
                                  f"operation {method.upper()} {route} has no responses", path))
    elif asyncapi is not None:
        if not _ASYNC_RE.match(str(asyncapi)):
            bad.append(_r("arch.contract", CheckStatus.FAILED, f"asyncapi '{asyncapi}' must be 2.x or 3.x", path))
    else:
        bad.append(_r("arch.contract", CheckStatus.FAILED, "the contract has neither `openapi` nor `asyncapi`", path))
    for number in _secret_lines(blocks[0]):
        bad.append(_r("arch.contract", CheckStatus.FAILED,
                      f"line {number} of the contract block looks like a secret value; name the variable instead", path))
    return _verdict("arch.contract", bad, "the contract is valid", path)


def _tech_debt(art: Artifact, root: Path, rows: list) -> list[CheckResult]:
    bad = []
    for row in (r for r in rows if r.section == "register"):
        impact, effort = _cell(row, "Impact"), _cell(row, "Effort")
        priority, evidence = _cell(row, "Priority"), _cell(row, "Evidence")
        for name, value, allowed in (("Impact", impact, SIZES), ("Effort", effort, SIZES)):
            if value not in allowed:
                bad.append(_r("arch.categorical", CheckStatus.FAILED,
                              f"{name} '{value}' must be one of {' | '.join(allowed)}", _loc(row)))
        if priority.lower() not in PRIORITIES:
            bad.append(_r("arch.categorical", CheckStatus.FAILED,
                          f"Priority '{priority}' must be one of Must | Should | Could | Won't", _loc(row)))
        if not evidence:
            bad.append(_r("arch.categorical", CheckStatus.FAILED, "Evidence is empty", _loc(row)))
    return _verdict("arch.categorical", bad, "Impact, Effort, Priority and Evidence are valid", art.path)


_TYPE_CHECKS: dict[str, Callable[[Artifact, Path, list], list[CheckResult]]] = {
    "solution-concept": _solution_concept,
    "adr": _adr,
    "interface-spec": _interface_spec,
    "tech-debt": _tech_debt,
}


def check_arch_artifact(art: Artifact, root: Path, lang: str, diagram_section: bool = True) -> list[CheckResult]:
    """All architect checks of one parsed artifact. Unknown types yield no results. A host of a generated diagram
    also gets `diagram.section-current` (read-only, so B1 sees it); `diagram_section` False leaves it out for the
    check script, which reports it after drawing (`diagram_host.checked_and_drawn`)."""
    atype = architecture_type(art)
    if atype is None:
        return []
    root = Path(root)
    rows = _rows(art, atype)
    results = [CheckResult("arch.sections", r.status, r.message, r.location)
               for r in required_sections(art, list(atype.sections))]
    results += _sources(rows, art.path, root)
    results += _ref_defined(art, atype, root)
    results += _code_refs(rows, root, art.path)
    extra = _TYPE_CHECKS.get(atype.name)
    if extra:
        results += extra(art, root, rows)
    results += _terms([(r, c) for r in rows for c in r.cells], lang, art.path)
    return results + (section_current(art, root) if diagram_section else [])
