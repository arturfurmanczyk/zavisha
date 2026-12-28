"""Create an offer to a client from the newest approved round of an estimate, with its private file.

Stages and scope are only proposed, costs and people stand without a treatment, and no term is written: every answer
comes from a person. No path here approves anything.
"""
from __future__ import annotations

from datetime import date
from pathlib import Path
from typing import Callable

from .analysis_spec import _add_to_index, _set_meta, _write
from .config import project_language
from .diagram_table_write import _locate
from .estimate_digest import check_frozen, set_meta
from .estimate_paths import round_files
from .estimate_people import split_code
from .estimate_rounds import _restore
from .estimate_scenarios import MAIN_NAME, scenarios, view
from .estimate_spec import PRIVATE_CALCULATION, Estimate, load_estimate
from .estimate_tables import edit_row, replace_rows
from .estimate_new import _INDEX, _prepare
from .i18n import localize_template, text as fixed_text
from .knowledge_checks import _split_row
from .offer_paths import offer_files
from .offer_private import new_private, private_path, save_private, seal
from .offer_spec import OFFERS_REL, OFFER_TYPE
from .results import CheckResult, CheckStatus
from .spec_engine import run_bounded, slugify

CREATE_ID = "offer.create"
NOT_USED = "not used in this scenario"
_ROLE_PREFIXES = ("ROLE-", "STK-")
_BUSINESS = "business-time"
_MAINTENANCE = "maintenance"


def _bare(cell: str) -> str:
    return cell.strip().strip("*`").strip()


def _result(check_id: str, status: CheckStatus, message: str, path: Path) -> list[CheckResult]:
    return [CheckResult(check_id, status, message, str(path))]


# --- what the estimate asks of an offer ---------------------------------------------------------------

def stage_kind(item_kind: str) -> str:
    """Maintenance is paid by the year; all other work once."""
    return "yearly" if _bare(item_kind) == _MAINTENANCE else "once"


def cost_stage_kind(cost_kind: str) -> str:
    return "yearly" if _bare(cost_kind) == "yearly" else "once"


def roles_of(est: Estimate) -> dict[str, set[str]]:
    """Every role of the estimate that is no specialisation, with the kinds of its work items."""
    kinds = {_bare(item.id): _bare(item.kind) for item in est.items}
    found: dict[str, set[str]] = {}
    for row in est.effort:
        code = _bare(row.role)
        if code.startswith(_ROLE_PREFIXES):
            found.setdefault(code, set()).add(kinds.get(_bare(row.item), ""))
    return dict(sorted(found.items()))


def uses_ai(est: Estimate, left_out: frozenset[str] | set[str] = frozenset()) -> bool:
    """True when a priced code of the scenario works with AI."""
    return any(_bare(row.role).startswith("SPEC-") and split_code(_bare(row.role))[1]
               and _bare(row.item) not in left_out for row in est.effort)


def ai_cell(est: Estimate, current: str, left_out: frozenset[str] | set[str] = frozenset()) -> str:
    """The `AI` cell: the program writes that AI is not used, and only a person says `yes` or `no`."""
    if not uses_ai(est, left_out):
        return NOT_USED
    return "" if _bare(current) == NOT_USED else current


def set_context(text: str, values: dict[str, str]) -> str:
    """`text` with the values of these rows of the `context` table. ValueError when a row is missing."""
    lines = text.splitlines(keepends=True)
    table = _locate(lines, ("context",)).get("context")
    rows = {_bare(_split_row(lines[i].rstrip("\r\n"))[0]).lower(): i + 1 for i in (table.body if table else [])}
    for field, value in values.items():
        if field.lower() not in rows:
            raise ValueError(f"the context table has no row {field}")
        text = edit_row(text, "context", rows[field.lower()], {"Value": value})
    return text


def propose_stages(est: Estimate, lang: str) -> list[tuple[str, str, str]]:
    """(number, name, kind): the first release, the later one when there is one, then the yearly maintenance."""
    once = [item for item in est.items if stage_kind(item.kind) == "once"]
    yearly = (any(stage_kind(item.kind) == "yearly" for item in est.items)
              or any(cost_stage_kind(cost.kind) == "yearly" for cost in est.costs))
    names = [(fixed_text("offer.stage.first", lang), "once")]
    if any(_bare(item.release) == "later" for item in once):
        names.append((fixed_text("offer.stage.later", lang), "once"))
    if yearly:
        names.append((fixed_text("offer.stage.yearly", lang), "yearly"))
    return [(str(number), name, kind) for number, (name, kind) in enumerate(names, 1)]


def _proposed_scope(est: Estimate, stages: list[tuple[str, str, str]]) -> list[dict[str, str]]:
    once = [number for number, _name, kind in stages if kind == "once"]
    yearly = next((number for number, _name, kind in stages if kind == "yearly"), "")
    rows = []
    for item in est.items:
        if stage_kind(item.kind) == "yearly":
            number = yearly
        else:
            number = once[-1] if _bare(item.release) == "later" else once[0]
        rows.append({"Stage": number, "Result": item.name, "Covers": _bare(item.id)})
    return rows


def _proposed_treatments(est: Estimate, lang: str) -> list[dict[str, str]]:
    rows = [{"Item": _bare(cost.id), "Treatment": "", "Stage": "", "Reason": ""} for cost in est.costs]
    for role, kinds in roles_of(est).items():
        reason = fixed_text("offer.reason.proposed_client", lang) if kinds == {_BUSINESS} else ""
        rows.append({"Item": role, "Treatment": "", "Stage": "", "Reason": reason})
    return rows


# --- create -------------------------------------------------------------------------------------------

def _newest_approved(folder: Path) -> tuple[Path, Estimate] | str:
    """The newest round when it may be offered, else why not."""
    rounds = round_files(folder)
    if not rounds:
        return "there is no estimate with this name"
    path = rounds[max(rounds)]
    est = load_estimate(path)
    if isinstance(est, CheckResult):
        return f"{path.name} cannot be read: {est.message}"
    if est.past_work:
        return PRIVATE_CALCULATION
    if str(est.art.meta.get("status", "")).strip() != "approved":
        return f"{path.name} is not approved; approve the newest round of the estimate first"
    failed = [r for r in check_frozen(est.art) if r.status is not CheckStatus.PASSED]
    if failed:
        return f"{path.name}: {failed[0].message}"
    return path, est


def create_offer(root: Path, estimate_slug: str, slug: str, templates_dir: Path, now: date, *, title: str,
                 scenario: str | None = None, run: Callable = run_bounded) -> tuple[Path, list[CheckResult]]:
    """Create version 1 of an offer and its private file: both or neither."""
    root, templates_dir = Path(root), Path(templates_dir)
    name, source_name = slugify(slug), slugify(estimate_slug)
    path = root / OFFERS_REL / name / "offer-r1.md"

    def refused(message: str, where: Path = path) -> tuple[Path, list[CheckResult]]:
        return where, _result(CREATE_ID, CheckStatus.FAILED, message, where)

    if not name:
        return refused("this gives an empty name of an offer", root)
    title = " ".join(title.split())
    if not title:
        return refused("the title is empty")
    folder = root / "knowledge" / "estimates" / source_name
    found = _newest_approved(folder) if source_name else "there is no estimate with this name"
    if isinstance(found, str):
        return refused(found, folder)
    source, est = found
    names = [s.name for s in scenarios(est)]
    if len(names) > 1 and not scenario:
        return refused(f"the estimate has several scenarios; name one of: {', '.join(names)}")
    chosen = scenario or (names[0] if names else MAIN_NAME)
    if chosen not in (names or [MAIN_NAME]):
        return refused(f"there is no such scenario; the estimate has: {', '.join(names or [MAIN_NAME])}")
    private_file = private_path(root, name, 1)
    if offer_files(path.parent) or path.exists():
        return refused(f"an offer '{name}' already exists; refusing to overwrite")
    if private_file.exists():
        return refused(f"a private file of an offer '{name}' already exists; remove it or choose another name")

    text = _prepare(root, OFFER_TYPE.name, templates_dir, now, ("changes",))
    if text is None:
        return refused("template offer.md not found")
    seen = view(est, chosen)
    lang = project_language(root)
    stages = propose_stages(seen, lang)
    private = new_private()
    try:
        text = set_meta(text, "estimate", f'"{source.relative_to(root).as_posix()}"')
        text = set_meta(text, "estimate_digest", f'"{est.art.meta["digest"]}"')
        text = set_meta(text, "pricing_seal", f'"{seal(private)}"')
        text = set_context(text, {"Title": title, "Scenario": chosen, "Currency": est.currency,
                                  "Amounts": est.context.get("Amounts", ""), "AI": ai_cell(seen, "")})
        text = replace_rows(text, "stages", [{"Stage": n, "Name": label, "Kind": kind} for n, label, kind in stages])
        text = replace_rows(text, "scope", _proposed_scope(seen, stages))
        text = replace_rows(text, "treatments", _proposed_treatments(seen, lang))
    except ValueError as exc:
        return refused(str(exc))

    saved = save_private(root, name, 1, private, run)
    if any(r.status is not CheckStatus.PASSED for r in saved):
        return path, saved
    index = root / "knowledge" / "index.md"
    snapshot: dict[Path, bytes | None] = {}
    try:
        for target in (path, index):
            snapshot[target] = target.read_bytes() if target.is_file() else None
        results: list[CheckResult] = []
        if not index.is_file():
            _write(index, _set_meta(localize_template(_INDEX, lang), {"date": now.isoformat()}))
            results += _result("analysis.knowledge", CheckStatus.PASSED, "created knowledge/index.md", index)
        rel = path.relative_to(root / "knowledge").as_posix()
        _write(path, text)
        results += _result(CREATE_ID, CheckStatus.PASSED, f"created knowledge/{rel}", path)
        results.append(_add_to_index(index, rel, OFFER_TYPE.layer, OFFER_TYPE.name))
    except Exception:  # whatever went wrong: both files or neither
        _restore(snapshot)
        private_file.unlink(missing_ok=True)
        return refused("the offer cannot be written")
    return path, results + saved
