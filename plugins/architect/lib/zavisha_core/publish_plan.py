"""Three-way publish plan: local unit vs ledger vs what the tracker shows now.

Fail closed: when the tracker could not be observed, the answer is `undetermined`, never `create`. Orphans
(ledger entries without a unit) are reported and never deleted. Nothing here talks to a tracker."""
from __future__ import annotations

import json
import re
import uuid
from dataclasses import asdict, dataclass, field
from datetime import datetime, timedelta
from pathlib import Path
from typing import Callable, Literal, Sequence

from .chain import _atomic_write
from .publish_config import Destination
from .publish_ledger import Ledger, LedgerEntry, iso_utc, parse_utc
from .publish_markdown import unsupported
from .publish_units import Unit, canonical_sha
from .results import CheckResult, CheckStatus

PLAN_MAX_AGE = timedelta(minutes=30)
RUNS_REL = Path(".zavisha") / "publish" / "runs"
ACTIONS = ("create", "update", "unchanged", "conflict", "blocked", "undetermined", "orphan", "skipped")
_ID_RE = re.compile(r"[0-9a-f]{32}")


@dataclass
class Observation:
    unit_id: str
    status: Literal["found", "absent", "error"]
    remote_id: str | None
    remote_sha: str | None
    observed_at: datetime
    detail: str = ""


@dataclass
class PlanItem:
    unit_id: str
    action: str
    reason: str
    operation_id: str | None = None


@dataclass
class Plan:
    plan_id: str
    created_at: datetime
    target: str
    items: list[PlanItem] = field(default_factory=list)
    local_shas: dict[str, str] = field(default_factory=dict)


def default_check(unit: Unit) -> list[str]:
    """Reasons the unit must not be published: its own problems, then unsupported Markdown in title and body."""
    return [*unit.problems, *("title: " + r for r in unsupported(unit.title)), *unsupported(unit.body)]


def _not_observed(obs: Observation | None) -> str:
    return f"tracker not observed: {obs.detail}" if obs is not None and obs.detail else "tracker not observed"


def _decide(sha: str, entry: LedgerEntry | None, obs: Observation | None) -> tuple[str, str]:
    if entry is None:
        if obs is None:
            return "undetermined", "not observed; run observe first"
        if obs.status == "absent":
            return "create", "not published yet"
        if obs.status == "error":
            return "undetermined", _not_observed(obs)
        return "conflict", "exists in tracker but not in ledger; adopt it"
    if entry.state == "unverified":
        return "conflict", "tracker changed content on conversion; check it, then adopt"
    if entry.state == "in_flight":
        return "undetermined", "a previous publish did not finish; search by identity first"
    if obs is None or obs.status == "error":
        return "undetermined", _not_observed(obs)
    if obs.status == "absent":
        return "conflict", "deleted in tracker"
    if obs.remote_sha is None:
        return "undetermined", "remote content not readable"
    if obs.remote_id != entry.remote_id:
        return "conflict", "remote id differs from ledger"
    if obs.remote_sha != entry.remote_sha:
        if sha == entry.local_sha:
            return "conflict", "changed in tracker"
        return "conflict", "changed in both"
    if sha != entry.local_sha:
        return "update", "changed locally"
    return "unchanged", "no change"


def build_plan(units: Sequence[Unit], ledger: Ledger, observations: Sequence[Observation], destination: Destination,
               now: datetime, check: Callable[[Unit], list[str]] = default_check, *,
               skipped: Sequence[CheckResult] = ()) -> Plan:
    entries = ledger.for_target(destination.target)
    if now.tzinfo is None:
        raise ValueError("now must be timezone-aware")
    seen: dict[str, Observation] = {}
    clash: set[str] = set()
    for o in observations:
        prev = seen.get(o.unit_id)
        if prev is not None and (o.status == "error" or prev.status == "error" or
                                 (prev.status, prev.remote_id, prev.remote_sha) != (o.status, o.remote_id, o.remote_sha)):
            clash.add(o.unit_id)
        seen[o.unit_id] = o
    plan = Plan(uuid.uuid4().hex, now, destination.target)
    for unit in units:
        sha = canonical_sha(unit)
        plan.local_shas[unit.id] = sha
        reasons = check(unit)
        if reasons:
            action, reason = "blocked", "; ".join(reasons)
        elif unit.id in clash:
            action, reason = "undetermined", "conflicting observations"
        else:
            action, reason = _decide(sha, entries.get(unit.id), seen.get(unit.id))
        op = uuid.uuid4().hex if action in ("create", "update") else None
        plan.items.append(PlanItem(unit.id, action, reason, op))
    known = {u.id for u in units}
    for unit_id in entries:
        if unit_id not in known:
            plan.items.append(PlanItem(unit_id, "orphan", "in the ledger but no longer a local unit; never deleted", None))
    for row in skipped:
        plan.items.append(PlanItem(row.location or row.check_id, "skipped", row.message, None))
    return plan


def _runs(root: Path) -> Path:
    return Path(root) / RUNS_REL


def _err(check_id: str, message: str, location: object = None) -> CheckResult:
    return CheckResult(check_id, CheckStatus.ERROR, message, str(location) if location is not None else None)


def plan_path(root: Path, plan_id: str) -> Path:
    return _runs(root) / f"plan-{plan_id}.json"


def save_plan(root: Path, plan: Plan) -> Path:
    path = plan_path(root, plan.plan_id)
    data = {"plan_id": plan.plan_id, "created_at": iso_utc(plan.created_at), "target": plan.target,
            "items": [asdict(i) for i in plan.items], "local_shas": plan.local_shas}
    path.parent.mkdir(parents=True, exist_ok=True)
    _atomic_write(path, json.dumps(data, indent=2, ensure_ascii=False) + "\n")
    return path


def _read_json(path: Path, check_id: str, what: str) -> object | CheckResult:
    if not path.is_file():
        return _err(check_id, f"{what} not found", path)
    try:
        return json.loads(path.read_bytes().decode("utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        return _err(check_id, f"{what} is not readable JSON: {exc}", path)


def load_plan(root: Path, plan_id: str, units: Sequence[Unit], now: datetime) -> Plan | CheckResult:
    """The saved plan, or a failed result when it is older than 30 minutes or the local content moved on."""
    cid = "publish.plan"
    if not _ID_RE.fullmatch(plan_id):
        return _err(cid, f"'{plan_id}' is not a plan id")
    path = plan_path(root, plan_id)
    data = _read_json(path, cid, "plan")
    if isinstance(data, CheckResult):
        return data
    if now.tzinfo is None:
        return _err(cid, "now must be timezone-aware")
    try:
        plan = Plan(data["plan_id"], parse_utc(data["created_at"]), data["target"],
                    [PlanItem(**i) for i in data["items"]], dict(data["local_shas"]))
        for i in plan.items:
            if i.action not in ACTIONS:
                raise ValueError(f"unknown action {i.action!r}")
            wants_op = i.action in ("create", "update")
            if wants_op != (isinstance(i.operation_id, str) and _ID_RE.fullmatch(i.operation_id) is not None) \
                    or (not wants_op and i.operation_id is not None):
                raise ValueError(f"bad operation_id on {i.unit_id} ({i.action})")
    except (KeyError, TypeError, ValueError, AttributeError) as exc:
        return _err(cid, f"plan file has an unexpected shape: {exc}", path)
    if plan.plan_id != plan_id:
        return _err(cid, "plan file does not match its id", path)
    age = now - plan.created_at
    if age < timedelta(0):
        return CheckResult(cid, CheckStatus.FAILED, "plan is dated in the future; build a new plan", str(path))
    if age > PLAN_MAX_AGE:
        return CheckResult(cid, CheckStatus.FAILED, "plan is older than 30 minutes; build a new plan", str(path))
    by_id = {u.id: u for u in units}
    for unit_id, sha in plan.local_shas.items():
        unit = by_id.get(unit_id)
        if unit is None:
            return CheckResult(cid, CheckStatus.FAILED,
                               f"unit {unit_id} in the plan no longer exists; build a new plan", str(path))
        if canonical_sha(unit) != sha:
            return CheckResult(cid, CheckStatus.FAILED,
                               f"unit {unit_id} changed since the plan; build a new plan", str(path))
    return plan


def save_observations(root: Path, run_id: str, observations: Sequence[Observation]) -> Path:
    path = _runs(root) / f"observations-{run_id}.json"
    data = [{**asdict(o), "observed_at": iso_utc(o.observed_at)} for o in observations]
    path.parent.mkdir(parents=True, exist_ok=True)
    _atomic_write(path, json.dumps(data, indent=2, ensure_ascii=False) + "\n")
    return path


def load_observations(root: Path, run_id: str) -> list[Observation] | CheckResult:
    cid = "publish.observations"
    if not _ID_RE.fullmatch(run_id):
        return _err(cid, f"'{run_id}' is not a run id")
    path = _runs(root) / f"observations-{run_id}.json"
    data = _read_json(path, cid, "observations file")
    if isinstance(data, CheckResult):
        return data
    try:
        loaded = [Observation(**{**d, "observed_at": parse_utc(d["observed_at"])}) for d in data]
        for o in loaded:
            if o.status not in ("found", "absent", "error"):
                raise ValueError(f"unknown status {o.status!r}")
        return loaded
    except (KeyError, TypeError, ValueError) as exc:
        return _err(cid, f"observations file has an unexpected shape: {exc}", path)
