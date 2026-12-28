"""The computed parts of a cost case, and the check that they still match the estimate of the same round.

The texts hold hours and placeholders only; no rate is read and no amount computed from rates is written.
"""
from __future__ import annotations

import re
from pathlib import Path

from .artifact import SECTION_RE, Artifact, parse_artifact
from .config import project_language
from .estimate_calc import hour_totals, widest
from .estimate_changes import TOTAL, previous_round
from .estimate_digest import content_digest, is_frozen, set_meta
from .estimate_paths import is_estimate_path, round_of
from .estimate_people import display_name
from .estimate_scenarios import SCENARIO_ITEM, view
from .estimate_spec import PRIVATE_CALCULATION, Estimate, load_estimate
from .estimate_tables import write_text
from .i18n import languages, text
from .markdown_scan import FenceTracker
from .results import CheckResult, CheckStatus

SOURCE_ID = "cost-case.source"
_REFRESH_ID = "estimate.cost-case"
_COMMAND = "run `estimate.py cost-case`"
_OPEN = "<!-- computed -->"
_CLOSE = "<!-- /computed -->"
_KINDS = ("one-off", "yearly", "total")

PLACEHOLDERS: frozenset[str] = frozenset(
    [f"money.{scope}.{kind}" for scope in ("first", "all") for kind in _KINDS]
    + [f"money.change.{part}" for part in ("scope", "rates", "total")])

_PLACEHOLDER_RE = re.compile(r"\{\{([^{}\n]*)\}\}")
_FEEDBACK_RE = re.compile(r"\bFB-\d+\b")
_REQUIREMENT_RE = re.compile(r"\b(?:REQ|NFR|MVP)-\d+\b")
_QUESTION_RE = re.compile(r"\bQ-\d+\b")
# The note that `reset_changed` puts before a reason; it is for the person who confirms, not for the decision maker.
_CONFIRM_NOTE_RE = re.compile(r"^(?:(?:REQ|NFR|MVP)-\d+(?:, )?)+ changed, confirm again: ")


def _bare(cell: str) -> str:
    return cell.strip().strip("*`").strip()


def _word(key: str, lang: str) -> str:
    return text(f"estimate.{key}", lang)


def _row(cells: list[str]) -> str:
    safe = (" ".join(cell.split()).replace("\\|", "|").replace("|", "\\|") for cell in cells)
    return f"| {' | '.join(safe)} |"


def _markdown_table(header: list[str], rows: list[list[str]]) -> str:
    return "\n".join([_row(header), "|" + "---|" * len(header), *(_row(r) for r in rows)])


def estimate_root(est: Estimate) -> Path | None:
    """The project folder of an estimate in `knowledge/estimates/<slug>/`; None for any other file."""
    return est.path.resolve().parents[3] if is_estimate_path(est.path) else None


def _options(est: Estimate, lang: str) -> str:
    main = view(est)
    later = any(_bare(row.release) == "later" for row in [*main.items, *main.costs])
    scopes = ("first", "all") if later else ("first",)
    hours = {(scope, column): value.text() for scope, column, value in hour_totals(est)}
    header = ["", _word("first_release", lang), *([_word("whole_scope", lang)] if later else []),
              _word("do_nothing", lang)]
    labels = {"one-off": _word("one_off_cost", lang), "yearly": _word("yearly_cost", lang),
              "total": _word("total_years", lang).format(years=est.running_years)}
    rows = [[labels[kind], *(f"{{{{money.{scope}.{kind}}}}}" for scope in scopes), _word("see_problem", lang)]
            for kind in _KINDS]
    rows += [[_word(label, lang), *(hours[scope, column] for scope in scopes), "0"]
             for label, column in (("own_hours", "own"), ("business_hours", "business"), ("yearly_hours", "yearly"))]
    body = f"{_markdown_table(header, rows)}\n\n{_word('unlikely', lang)}"
    if not est.scenario_rows:
        return body
    codes = sorted({_bare(row.role) for row in main.effort if _bare(row.role).startswith("SPEC-")})
    root = estimate_root(est)
    names = ", ".join(display_name(code, root, lang, scenarios=True) for code in codes)
    return f"{body}\n\n{_word('modes', lang)}: {names}."


def _drivers(est: Estimate, lang: str) -> str:
    items = {_bare(i.id): i for i in est.items}
    costs = {_bare(c.id): c for c in est.costs}
    effort = view(est).effort
    rows = []
    for key, reason in widest(est):
        if key in costs:
            cost = costs[key]
            name = cost.name
            why = _word("no_data" if cost.amount() is None else "price_range", lang)
            asked = _QUESTION_RE.findall(" ".join((cost.low, cost.likely, cost.high, cost.name, cost.source)))
            who = ", ".join(dict.fromkeys(asked)) or cost.source
        else:
            name = items[key].name
            why = reason
            while note := _CONFIRM_NOTE_RE.match(why):
                why = why[note.end():]
            who = ", ".join(sorted({_bare(r.role) for r in effort if _bare(r.item) == key}))
        rows.append([f"{key} {name}", why, who])
    header = [_word(k, lang) for k in ("item_or_cost", "why_uncertain", "who_settles")]
    return _markdown_table(header, rows)


def _names(est: Estimate) -> dict[str, str]:
    """id -> name of items and costs; a removed one is named as the previous round named it."""
    found = {_bare(row.id): row.name for row in [*est.items, *est.costs]}
    source = previous_round(est.path)
    old = load_estimate(source) if source is not None else None
    if isinstance(old, Estimate):
        for row in [*old.items, *old.costs]:
            found.setdefault(_bare(row.id), row.name)
    return found


def _cause(cause: str, feedback: dict[str, str], lang: str) -> str:
    refs = _REQUIREMENT_RE.findall(cause)
    if refs and not any(c.isalnum() for c in _REQUIREMENT_RE.sub(" ", cause)):
        return f"{_word('changed_requirement', lang)}: {', '.join(refs)}"
    return _FEEDBACK_RE.sub(
        lambda m: f"{m.group()} ({feedback[m.group()]})" if m.group() in feedback else m.group(), cause)


def _round_changes(est: Estimate, lang: str) -> str:
    names = _names(est)
    feedback = {_bare(f.id): f.text for f in est.feedback}
    kinds = {key: _word(key, lang) for key in ("added", "removed", "changed", "total")}
    units = {"h": _word("unit_hours", lang), "price": _word("unit_price", lang)}
    scopes = {"first": _word("first_release", lang), "all": _word("whole_scope", lang)}
    rows = []
    for row in est.changes:
        change, key = _bare(row.change), _bare(row.item)
        if change == TOTAL:
            item = scopes.get(key, key)
        elif key.startswith(SCENARIO_ITEM):
            item = f"{_word('scenario', lang)} {key.removeprefix(SCENARIO_ITEM)}"
        else:
            item = f"{key} {names.get(key, '')}"
        rows.append([kinds.get(change, change), item, row.difference, units.get(_bare(row.unit), row.unit),
                     _cause(row.cause, feedback, lang)])
    header = [_word(k, lang) for k in ("change", "item_or_cost", "difference", "unit", "cause")]
    money = "\n".join(f"- {_word(f'change_{part}', lang)}: {{{{money.change.{part}}}}}"
                      for part in ("scope", "rates", "total"))
    return f"{_markdown_table(header, rows)}\n\n{money}"


def computed_sections(est: Estimate, lang: str) -> dict[str, str]:
    """section id -> the computed text under its heading. Raises ValueError when hours cannot be read."""
    found = {"cost-options": _options(est, lang), "range-drivers": _drivers(est, lang)}
    if est.round >= 2:
        found["round-changes"] = _round_changes(est, lang)
    return found


# --- the lines of a section ---------------------------------------------------------------------------

def _section_span(lines: list[str], section: str) -> tuple[int, int] | None:
    """(marker line, line of the next marker or the end) of one section; markers in code blocks do not count."""
    fence = FenceTracker()
    start: int | None = None
    for i, line in enumerate(lines):
        if fence.skip(line.rstrip("\r\n")):
            continue
        marker = SECTION_RE.search(line)
        if marker:
            if start is not None:
                return start, i
            if marker.group(1) == section:
                start = i
    return None if start is None else (start, len(lines))


def _block(lines: list[str], span: tuple[int, int]) -> tuple[int, int] | None:
    """The lines of the two computed markers, or None when there is neither. Raises ValueError otherwise."""
    fence = FenceTracker()  # an example of the markers in a code block does not count
    plain = [i for i in range(*span) if not fence.skip(lines[i].rstrip("\r\n"))]
    opened = [i for i in plain if lines[i].strip() == _OPEN]
    closed = [i for i in plain if lines[i].strip() == _CLOSE]
    if not opened and not closed:
        return None
    if len(opened) != 1 or len(closed) != 1 or closed[0] < opened[0]:
        raise ValueError(f"a section needs one '{_OPEN}' line followed by one '{_CLOSE}' line")
    return opened[0], closed[0]


def _with_block(content: str, section: str, body: str) -> str:
    lines = content.splitlines(keepends=True)
    span = _section_span(lines, section)
    if span is None:
        raise ValueError(f"the cost case has no section '{section}'")
    newline = "\r\n" if "\r\n" in content else "\n"
    new = [line + newline for line in body.split("\n")]
    block = _block(lines, span)
    if block:
        lines[block[0] + 1:block[1]] = new
    else:
        at = next((i for i in range(*span) if lines[i].startswith("## ")), span[0]) + 1
        if not lines[at - 1].endswith(("\n", "\r")):
            lines[at - 1] += newline
        lines[at:at] = [newline, _OPEN + newline, *new, _CLOSE + newline]
    return "".join(lines)


# --- writing and checking -----------------------------------------------------------------------------

def _estimate_path(path: Path) -> Path:
    return path.parent / f"estimate-r{round_of(path)}.md"


def refresh(path: Path) -> list[CheckResult]:
    """Write the computed parts and the reference to the estimate. With any problem the file stays as it was."""
    path = Path(path).resolve()

    def result(status: CheckStatus, message: str, check_id: str = _REFRESH_ID) -> list[CheckResult]:
        return [CheckResult(check_id, status, message, str(path))]

    art = parse_artifact(path)
    if isinstance(art, CheckResult):
        return [art]
    if art.meta.get("artifact") != "cost-case" or round_of(path) is None or not is_estimate_path(path):
        return result(CheckStatus.FAILED, "not a cost case file in knowledge/estimates/<slug>/")
    if is_frozen(art):
        return result(CheckStatus.FAILED, "the cost case is approved or sent and is not changed", "estimate.frozen")
    source = _estimate_path(path)
    if not source.is_file():
        return result(CheckStatus.FAILED, f"there is no {source.name}")
    est = load_estimate(source)
    if isinstance(est, CheckResult):
        return [est]
    if est.past_work:
        return result(CheckStatus.FAILED, PRIVATE_CALCULATION)
    try:
        content = path.read_bytes().decode("utf-8")
        for section, body in computed_sections(est, project_language(path.parents[3])).items():
            content = _with_block(content, section, body)
        content = set_meta(content, "estimate", source.name)
        content = set_meta(content, "estimate_digest", f'"{content_digest(est.art)}"')
    except ValueError as exc:
        return result(CheckStatus.FAILED, str(exc))
    write_text(path, content)
    return result(CheckStatus.PASSED, "the computed parts of the cost case are written")


def _differing(lines: list[str], expected: dict[str, str]) -> list[str]:
    """The sections whose computed block is not the expected text."""
    found = []
    for section, body in expected.items():
        span = _section_span(lines, section)
        try:
            block = _block(lines, span) if span else None
        except ValueError:
            block = None
        written = None if block is None else "\n".join(line.rstrip("\r\n") for line in lines[block[0] + 1:block[1]])
        if written is None or written.strip() != body.strip():
            found.append(section)
    return found


def check_source(art: Artifact) -> list[CheckResult]:
    """`cost-case.source`: the cost case still says what the estimate of its round says."""
    path = Path(art.path)
    found: list[CheckResult] = []

    def result(status: CheckStatus, message: str, line: int | None = None) -> CheckResult:
        return CheckResult(SOURCE_ID, status, message, f"{path}:{line}" if line else str(path))

    def fail(message: str, line: int | None = None) -> None:
        found.append(result(CheckStatus.FAILED, f"{message}; {_COMMAND}", line))

    try:
        content = path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        return [result(CheckStatus.ERROR, f"the file cannot be read; {_COMMAND}")]
    lines = content.splitlines()
    for number, line in enumerate(lines, start=1):
        for match in _PLACEHOLDER_RE.finditer(line):
            if match.group(1).strip() not in PLACEHOLDERS:
                fail(f"unknown placeholder '{match.group()}'", number)

    source = _estimate_path(path)
    if round_of(path) is None or not source.is_file():
        fail("the estimate of this round does not exist")
        return found
    est = load_estimate(source)
    if isinstance(est, CheckResult):
        fail(f"{source.name} cannot be read: {est.message}")
        return found
    if str(art.meta.get("estimate_digest", "")) != content_digest(est.art):
        fail(f"the stored digest differs from the one of {source.name}")
    try:
        differences = [_differing(lines, computed_sections(est, lang)) for lang in languages()]
    except ValueError as exc:
        fail(str(exc))
        return found
    for section in min(differences, key=len):
        fail(f"the computed part of section '{section}' differs from a fresh calculation")
    if found:
        return found
    if str(est.art.meta.get("status", "")).strip() != "approved":
        return [result(CheckStatus.UNVERIFIED, "approve the estimate first")]
    return [result(CheckStatus.PASSED, f"the cost case matches {source.name}")]
