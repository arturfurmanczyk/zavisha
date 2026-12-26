"""Writing a person's answer about proposed hours into an estimate: unchanged or corrected, all rows or none."""
from __future__ import annotations

from pathlib import Path

from .estimate_calc import write_totals
from .estimate_digest import is_frozen
from .estimate_people import PERSON_ID_RE, is_hour_code, is_known
from .estimate_scenarios import unused_rows
from .estimate_spec import Effort, Estimate, load_estimate, parse_range
from .estimate_tables import edit_row, write_text
from .knowledge_checks import collect_ids, is_estimate_path
from .results import CheckResult, CheckStatus

MAX_ITEMS = 12
_CHECK_ID = "estimate.confirm"


def _bare(cell: str) -> str:
    return cell.strip().strip("*`").strip()


def _fail(message: str, location: str) -> CheckResult:
    return CheckResult(_CHECK_ID, CheckStatus.FAILED, message, location)


def _range_problem(text: str) -> str | None:
    try:
        value = parse_range(text)
    except ValueError:
        return f"'{text}' is not a range 'low / likely / high' of hours"
    return None if value.ordered else f"'{text}' must satisfy 0 <= low <= likely <= high"


def _counts(est: Estimate) -> tuple[int, int, int]:
    """(accepted as proposed, corrected, still proposed) over all effort rows of the file."""
    unchanged = corrected = proposed = 0
    for row in est.effort:
        status = _bare(row.status)
        if status == "proposed":
            proposed += 1
        elif status == "confirmed":
            try:
                same = parse_range(row.confirmed) == parse_range(row.proposed)
            except ValueError:  # `estimate.range` reports it
                continue
            unchanged += same
            corrected += not same
    return unchanged, corrected, proposed


def waiting_rows(est: Estimate, items: list[str]) -> list[tuple[str, str]]:
    """`(role id, work item id)` of every row of `items` that waits for an answer and that a scenario counts."""
    unused = {row.line for row in unused_rows(est)}
    return [(_bare(row.role), _bare(row.item)) for row in est.effort
            if _bare(row.item) in items and _bare(row.status) == "proposed" and row.line not in unused]


def confirm(path: Path, rows: list[tuple[str, str]], by: str, hours: str | None = None) -> list[CheckResult]:
    """Confirm the effort rows `(role id, work item id)` as proposed, or one row with the person's own `hours`.

    Any problem writes nothing and gives one failed result per problem."""
    path = Path(path)
    where = str(path)
    est = load_estimate(path)
    if isinstance(est, CheckResult):
        return [_fail(est.message, est.location or where)]

    found: list[CheckResult] = []
    if is_frozen(est.art):
        # An approved file keeps the id `estimate.confirm` (AC-8); a sent draft is `estimate.frozen`.
        approved = str(est.art.meta.get("status", "")).strip() == "approved"
        found.append(_fail("the estimate is approved and is not changed", where) if approved else
                     CheckResult("estimate.frozen", CheckStatus.FAILED, "the estimate is sent and is not changed",
                                 where))

    resolved = path.resolve()
    root: Path | None = None
    if not is_estimate_path(resolved):
        found.append(_fail("the file is not in knowledge/estimates/<slug>/", where))
    else:
        root = resolved.parents[3]
        valid = bool(PERSON_ID_RE.fullmatch(by)) and (
            is_known(by, root) if by.startswith("SPEC-") else by in collect_ids(resolved.parents[2]))
        if not valid:
            found.append(_fail(f"'{by}' is not a specialisation code, or a ROLE- or STK- id defined in knowledge/",
                               where))

    if not rows:
        found.append(_fail("no rows are named", where))
    if len({_bare(item) for _, item in rows}) > MAX_ITEMS:
        found.append(_fail(f"at most {MAX_ITEMS} work items at once: confirm in groups the person has seen", where))
    if hours is not None:
        if len(rows) != 1:
            found.append(_fail("with own hours exactly one row must be given", where))
        problem = _range_problem(hours)
        if problem:
            found.append(_fail(problem, where))

    effort: dict[tuple[str, str], list[Effort]] = {}
    for row in est.effort:
        effort.setdefault((_bare(row.role), _bare(row.item)), []).append(row)

    chosen: list[Effort] = []
    named: set[tuple[str, str]] = set()
    for role, item in rows:
        key = (_bare(role), _bare(item))
        name = f"{key[0]} / {key[1]}"
        if key in named:
            found.append(_fail(f"{name}: named more than once", where))
            continue
        named.add(key)
        if root is not None and not is_hour_code(key[0], root):
            found.append(_fail(f"{name}: the role is not a ROLE- or STK- id or a known specialisation code", where))
            continue
        same = effort.get(key, [])
        if len(same) != 1:
            message = "is in more than one effort row" if same else "is not an effort row of this file"
            found.append(_fail(f"{name}: {message}", where))
            continue
        row = same[0]
        if hours is None:
            problem = _range_problem(row.proposed)
            if problem:
                found.append(_fail(f"{name}: Proposed {problem}", f"{path}:{row.line}"))
        chosen.append(row)
    if found:
        return found

    original = path.read_bytes().decode("utf-8")
    text = original
    for row in chosen:
        values = {"Confirmed": row.proposed if hours is None else hours.strip(), "Status": "confirmed",
                  "Confirmed by": by}
        try:
            text = edit_row(text, "effort", row.line, values)
        except ValueError as exc:
            found.append(_fail(str(exc), f"{path}:{row.line}"))
    if found:
        return found

    write_text(path, text)
    failed = [r for r in write_totals(path) if r.status != CheckStatus.PASSED]
    if failed:  # all or nothing: without the totals the confirmation is taken back
        write_text(path, original)
        return [_fail(r.message, r.location or where) for r in failed]

    written = load_estimate(path)
    if isinstance(written, CheckResult):
        write_text(path, original)
        return [_fail(written.message, written.location or where)]
    unchanged, corrected, proposed = _counts(written)
    return [CheckResult(_CHECK_ID, CheckStatus.PASSED,
                        f"{unchanged} accepted as proposed, {corrected} corrected, {proposed} still proposed", where)]
