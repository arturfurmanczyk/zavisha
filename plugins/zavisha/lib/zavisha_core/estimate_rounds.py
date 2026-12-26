"""Rounds of an estimate: fingerprints of the covered requirements, the next round and the feedback rows."""
from __future__ import annotations

import hashlib
import json
import re
from datetime import date, datetime, timedelta
from pathlib import Path

from .analysis_spec import REVIEW_DAYS
from .artifact import SECTION_RE, parse_artifact, parse_text
from .config import project_language
from .diagram_table_write import _ending, _locate, _row_text
from .estimate_digest import is_frozen, mark_sent, set_meta
from .estimate_new import _prepare, _save
from .estimate_people import is_known
from .estimate_spec import (ESTIMATE_ARTIFACTS, OUTCOMES, PRIVATE_CALCULATION, WHOLE_SCOPE, Estimate, load_estimate,
                            round_files)
from .estimate_tables import edit_row, replace_rows, write_text
from .i18n import section_title
from .knowledge_checks import is_placeholder, table_rows
from .results import CheckResult, CheckStatus
from .spec_engine import slugify

_REVISE_ID = "estimate.revise"
_FEEDBACK_ID = "estimate.feedback"
_FB_RE = re.compile(r"FB-(\d+)")
# (file below knowledge/, section, id prefix, text columns)
_SOURCES = (("analysis/requirements.md", "functional", "REQ", ("requirement",)),
            ("analysis/requirements.md", "non-functional", "NFR", ("requirement", "measure")),
            ("product.md", "first-version", "MVP", ("capability",)))
_NOT_COPIED = ("digest", "sent", "verified_by", "estimate_digest")
_NEW_SECTIONS = ("feedback", "changes")


def _bare(cell: str) -> str:
    return cell.strip().strip("*`").strip()


def _result(check_id: str, status: CheckStatus, message: str, path: Path) -> list[CheckResult]:
    return [CheckResult(check_id, status, message, str(path))]


def _read(path: Path) -> str:
    return path.read_bytes().decode("utf-8")


# --- fingerprints ------------------------------------------------------------------------------------

def covered(root: Path) -> dict[str, dict]:
    """id -> {name, sha} of every requirement and first-version capability as it reads today."""
    found: dict[str, dict] = {}
    for file, section, prefix, columns in _SOURCES:
        for row in table_rows(Path(root) / "knowledge" / file, section):
            ref = _bare(row.cells[0]) if row.cells else ""
            if not re.fullmatch(rf"{prefix}-\d+", ref) or is_placeholder(row):
                continue
            header = [_bare(h).lower() for h in (row.header or [])]
            texts = []
            for column in columns:
                index = header.index(column) if column in header else -1
                texts.append(row.cells[index] if 0 <= index < len(row.cells) else "")
            full = " ".join(" ".join(texts).split())
            found.setdefault(ref, {"name": " ".join(texts[0].split())[:80],
                                   "sha": hashlib.sha256(full.encode("utf-8")).hexdigest()[:16]})
    return found


def _referenced(est: Estimate) -> list[str]:
    """The ids the items cover or that are listed in not-estimated, sorted."""
    refs = {_bare(c) for item in est.items for c in item.covers}
    refs |= {_bare(row.requirement) for row in est.not_estimated}
    return sorted(r for r in refs if r and r != WHOLE_SCOPE)


def _stored(est: Estimate) -> dict | None:
    value = est.art.meta.get("covered")
    return value if isinstance(value, dict) else None


def changed_requirements(est: Estimate, root: Path) -> dict[str, str]:
    """id -> `changed` or `removed` since the fingerprints of the file were stored."""
    stored = _stored(est)
    if stored is None:
        return {ref: "changed" for ref in _referenced(est)}
    today = covered(root)
    found: dict[str, str] = {}
    for ref, entry in stored.items():
        if ref not in today:
            found[str(ref)] = "removed"
        elif not isinstance(entry, dict) or entry.get("sha") != today[ref]["sha"]:
            found[str(ref)] = "changed"
    return found


def _with_covered(text: str, entries: dict, path: Path) -> str:
    try:
        line = json.dumps(dict(sorted(entries.items())), ensure_ascii=False)
    except TypeError:  # a hand-edited entry, for example a YAML date
        raise ValueError("the `covered` line holds a value that is not JSON") from None
    # YAML refuses some characters that JSON leaves as they are.
    line = "".join(c if c.isprintable() or ord(c) > 0xFFFF else f"\\u{ord(c):04x}" for c in line)
    edited = set_meta(text, "covered", line)
    check = parse_text(edited, path)
    if isinstance(check, CheckResult) or check.meta.get("covered") != entries:
        raise ValueError("the frontmatter cannot be edited safely")
    return edited


def _load(path: Path) -> Estimate:
    est = load_estimate(path)
    if isinstance(est, CheckResult):
        raise ValueError(est.message)
    return est


def store_covered(path: Path, root: Path) -> list[CheckResult]:
    """Write the `covered:` line: new ids are added and unused ones dropped; a stored entry is never changed."""
    path = Path(path)
    check_id = "estimate.covered"
    est = load_estimate(path)
    if isinstance(est, CheckResult):
        return [est]
    if is_frozen(est.art):
        return _result("estimate.frozen", CheckStatus.FAILED, "the estimate is approved or sent and is not changed",
                       path)
    stored, today = _stored(est) or {}, covered(root)
    entries = {ref: stored.get(ref) or today.get(ref) for ref in _referenced(est)}
    try:
        text = _with_covered(_read(path), {k: v for k, v in entries.items() if v}, path)
    except ValueError as exc:
        return _result(check_id, CheckStatus.FAILED, str(exc), path)
    write_text(path, text)
    return _result(check_id, CheckStatus.PASSED, "the covered requirements are stored", path)


def reset_changed(path: Path, root: Path) -> int:
    """Send the hours of items with a changed or removed requirement back to `proposed` and store today's
    fingerprints of those ids. Returns how many confirmed rows went back. Raises ValueError, writing nothing."""
    path = Path(path)
    est = _load(path)
    if is_frozen(est.art):
        raise ValueError("the estimate is approved or sent and is not changed")
    changed = changed_requirements(est, root)
    if not changed:
        return 0
    affected: dict[str, list[str]] = {}
    for item in est.items:
        covers = [_bare(c) for c in item.covers]
        hit = [c for c in covers if c in changed]
        if hit and WHOLE_SCOPE not in covers:
            affected[_bare(item.id)] = hit
    text = _read(path)
    count = 0
    for row in est.effort:
        refs = affected.get(_bare(row.item))
        if not refs:
            continue
        confirmed = _bare(row.status) == "confirmed"
        prefix = f"{', '.join(refs)} changed, confirm again: "
        values = {"Status": "proposed", "Confirmed": "", "Confirmed by": "",
                  "Reason": row.reason if row.reason.startswith(prefix) else prefix + row.reason}
        if confirmed and row.confirmed.strip():
            values["Proposed"] = row.confirmed
        text = edit_row(text, "effort", row.line, values)
        count += confirmed
    stored, today = _stored(est), covered(root)
    if stored is None:
        entries = {ref: today[ref] for ref in changed if ref in today}
    else:
        entries = {str(k): v for k, v in stored.items() if k not in changed}
        entries.update({ref: today[ref] for ref in changed if ref in today})
    write_text(path, _with_covered(text, entries, path))
    return count


# --- next round --------------------------------------------------------------------------------------

def _without_meta(text: str, keys: tuple[str, ...]) -> str:
    """`text` without the top-level frontmatter entries `keys`, their continuation lines included."""
    kept: list[str] = []
    fences = 0
    skipping = False
    for line in text.splitlines(keepends=True):
        if fences < 2 and line.lstrip("\ufeff").strip() == "---":
            fences += 1
            skipping = False
        elif fences == 1:
            if not (skipping and (not line.strip() or line.startswith((" ", "\t", "-")))):
                name, colon, _ = line.partition(":")
                skipping = bool(colon) and name.rstrip() in keys
        if not skipping:
            kept.append(line)
    return "".join(kept)


def _section_span(lines: list[str], section: str) -> tuple[int, int] | None:
    """(marker line, line of the next marker or the end) of one section."""
    marks = [(i, m.group(1)) for i, line in enumerate(lines) if (m := SECTION_RE.search(line))]
    for n, (index, name) in enumerate(marks):
        if name == section:
            return index, marks[n + 1][0] if n + 1 < len(marks) else len(lines)
    return None


def _insert_section(text: str, block: str) -> str:
    """`text` with `block` put before the open questions, or at the end."""
    newline = "\r\n" if "\r\n" in text else "\n"
    lines = text.splitlines(keepends=True)
    span = _section_span(lines, "open-questions")
    at = span[0] if span else len(lines)
    head = "".join(lines[:at]).rstrip("\r\n") + newline * 2
    body = newline.join(block.strip("\r\n").splitlines()) + newline
    tail = "".join(lines[at:])
    return head + body + (newline + tail if tail else "")


def _empty_sections(text: str, template: str) -> str:
    """Feedback and changes tables without rows; a missing section or table is taken from the template."""
    for section in _NEW_SECTIONS:
        try:
            text = replace_rows(text, section, [])
            continue
        except ValueError:
            pass
        lines = template.splitlines(keepends=True)
        span = _section_span(lines, section)
        if span is None:
            raise ValueError(f"the template has no section '{section}'")
        block = replace_rows("".join(lines[span[0]:span[1]]), section, [])
        old = text.splitlines(keepends=True)
        present = _section_span(old, section)
        if present:
            text = "".join(old[:present[0]] + old[present[1]:])
        text = _insert_section(text, block)
    return text


def _restore(snapshot: dict[Path, bytes | None]) -> None:
    for path, data in snapshot.items():
        if data is None:
            path.unlink(missing_ok=True)
        elif not path.is_file() or path.read_bytes() != data:
            path.write_bytes(data)


def _requirements_approved(root: Path) -> bool:
    art = parse_artifact(root / "knowledge" / "analysis" / "requirements.md")
    return not isinstance(art, CheckResult) and art.meta.get("status") == "approved"


def next_round(root: Path, slug: str, now: datetime | date, templates_dir: Path,
               sent: bool) -> tuple[Path, list[CheckResult]]:
    """Open the round after the newest one, or correct that one when it is a draft nobody received.

    Any failure leaves all files as they were."""
    root, templates_dir = Path(root), Path(templates_dir)
    moment = now if isinstance(now, datetime) else datetime.combine(now, datetime.min.time())
    name = slugify(slug)
    folder = root / "knowledge" / "estimates" / name
    rounds = round_files(folder) if name else {}
    if not rounds:
        return folder, _result(_REVISE_ID, CheckStatus.FAILED, f"there is no estimate '{slug}'", folder)
    number = max(rounds)
    source = rounds[number]

    def failed(message: str) -> tuple[Path, list[CheckResult]]:
        return source, _result(_REVISE_ID, CheckStatus.FAILED, message, source)

    est = load_estimate(source)
    if isinstance(est, CheckResult):
        return failed(est.message)
    if est.past_work:
        return failed(PRIVATE_CALCULATION)
    changed = changed_requirements(est, root)
    if any(ref.startswith(("REQ-", "NFR-")) for ref in changed) and not _requirements_approved(root):
        return failed("approve the changed requirements first")

    frozen = is_frozen(est.art)
    path = folder / Path(ESTIMATE_ARTIFACTS["estimate"].path_pattern.format(slug=name, round=number + 1)).name
    in_place = not sent and not frozen
    snapshot: dict[Path, bytes | None] = {}
    try:
        for target in (source, path, root / "knowledge" / "index.md"):
            snapshot[target] = target.read_bytes() if target.is_file() else None
        if in_place:
            count = reset_changed(source, root)
            return source, _result(_REVISE_ID, CheckStatus.PASSED,
                                   f"correct this round in place; {count} rows went back to proposed", source)
        results: list[CheckResult] = []
        if not frozen:
            results = mark_sent(source, moment)
            if any(r.status is not CheckStatus.PASSED for r in results):
                _restore(snapshot)
                return failed(results[0].message)
        today = moment.date()
        template = _prepare(root, "estimate", templates_dir, today, ())
        if template is None:
            raise ValueError("template estimate.md not found")
        text = _without_meta(_read(source), _NOT_COPIED)
        for key, value in (("status", "draft"), ("version", '"0.1"'), ("date", today.isoformat()),
                           ("review_by", (today + timedelta(days=REVIEW_DAYS)).isoformat())):
            text = set_meta(text, key, value)
        text = _empty_sections(text, template)
        lines = text.splitlines(keepends=True)
        table = _locate(lines, ("context",)).get("context")
        index = next((i for i in (table.body if table else [])
                      if _bare(lines[i].strip().strip("|").split("|")[0]).lower() == "round"), None)
        if index is None:
            raise ValueError("the context table has no Round row")
        text = edit_row(text, "context", index + 1, {"Value": str(number + 1)})
        _, saved = _save(root, path, text, "estimate", _REVISE_ID, templates_dir, today, None)
        results += saved
        if any(r.status is CheckStatus.FAILED for r in saved):
            _restore(snapshot)
            return source, results
        reset_changed(path, root)
        return path, results
    except Exception as exc:  # whatever went wrong, no half-made round stays behind
        _restore(snapshot)
        return failed(str(exc) or "the next round cannot be written")


# --- feedback ----------------------------------------------------------------------------------------

def _outcome_problem(outcome: str, reason: str) -> str | None:
    if outcome not in OUTCOMES:
        return f"outcome '{outcome}' must be one of {' | '.join(OUTCOMES)}"
    if outcome == "rejected" and not reason.strip():
        return "a rejected remark needs a reason"
    return None


def _editable(path: Path, check_id: str) -> Estimate | list[CheckResult]:
    est = load_estimate(path)
    if isinstance(est, CheckResult):
        return [est]
    if is_frozen(est.art):
        return _result(check_id, CheckStatus.FAILED, "the estimate is approved or sent and is not changed", path)
    return est


def add_feedback(path: Path, text: str, role: str, outcome: str, reason: str = "") -> list[CheckResult]:
    """Add one `FB-NNN` row, numbered after the highest one of all rounds in the folder."""
    path = Path(path)
    problem = _outcome_problem(outcome, reason)
    if not text.strip():
        problem = "the feedback is empty"
    elif not is_known(role, path.resolve().parents[3]):
        problem = "the role must be a ROLE- or STK- id or a specialisation code"
    if problem:
        return _result(_FEEDBACK_ID, CheckStatus.FAILED, problem, path)
    est = _editable(path, _FEEDBACK_ID)
    if isinstance(est, list):
        return est
    numbers = [int(m.group(1)) for file in round_files(path.parent).values() for row in table_rows(file, "feedback")
               if row.cells and (m := _FB_RE.fullmatch(_bare(row.cells[0])))]
    new_id = f"FB-{max(numbers, default=0) + 1:03d}"
    try:
        content = _read(path)
        if "feedback" not in _locate(content.splitlines(keepends=True), ("feedback",)):
            # A round 1 file has no feedback section yet; one without a table is replaced only when it holds no text.
            old = content.splitlines(keepends=True)
            span = _section_span(old, "feedback")
            if span:
                if any(line.strip() and not line.startswith("#") for line in old[span[0] + 1:span[1]]):
                    raise ValueError("the feedback section has no table; add the table or remove the section")
                content = "".join(old[:span[0]] + old[span[1]:])
            root = path.parents[3]
            title = section_title("feedback", project_language(root), "Feedback")
            content = _insert_section(content, f"<!-- section: feedback -->\n## {title}\n\n"
                                               "| ID | Feedback | Role | Outcome | Reason |\n"
                                               "|----|----------|------|---------|--------|\n")
        lines = content.splitlines(keepends=True)
        table = _locate(lines, ("feedback",))["feedback"]
        missing = [c for c in ("id", "feedback", "role", "outcome", "reason") if c not in table.header]
        if missing:
            raise ValueError(f"the feedback table has no column {', '.join(missing)}")
        values = {"id": new_id, "feedback": " ".join(text.split()), "role": role, "outcome": outcome,
                  "reason": " ".join(reason.split())}
        newline = _ending(lines[table.first])[1] or "\n"
        if not _ending(lines[table.last])[1]:
            lines[table.last] += newline
        lines.insert(table.last + 1, _row_text(table.header, values) + newline)
        template_rows = {i for i in table.body if lines[i].strip().lstrip("|").strip().startswith("FB-NNN")}
        write_text(path, "".join(line for i, line in enumerate(lines) if i not in template_rows))
    except ValueError as exc:
        return _result(_FEEDBACK_ID, CheckStatus.FAILED, str(exc), path)
    return _result(_FEEDBACK_ID, CheckStatus.PASSED, f"added {new_id}", path)


def set_outcome(path: Path, feedback_id: str, outcome: str, reason: str = "") -> list[CheckResult]:
    """Change the outcome and the reason of one feedback row."""
    path = Path(path)
    problem = _outcome_problem(outcome, reason)
    if problem:
        return _result(_FEEDBACK_ID, CheckStatus.FAILED, problem, path)
    est = _editable(path, _FEEDBACK_ID)
    if isinstance(est, list):
        return est
    row = next((f for f in est.feedback if _bare(f.id) == feedback_id), None)
    if row is None:
        return _result(_FEEDBACK_ID, CheckStatus.FAILED, f"there is no row {feedback_id}", path)
    try:
        text = edit_row(_read(path), "feedback", row.line,
                        {"Outcome": outcome, "Reason": " ".join(reason.split())})
    except ValueError as exc:
        return _result(_FEEDBACK_ID, CheckStatus.FAILED, str(exc), path)
    write_text(path, text)
    return _result(_FEEDBACK_ID, CheckStatus.PASSED, f"changed {feedback_id}", path)
