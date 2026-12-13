"""Apply protocol: Python computes every tracker call, the agent executes it and feeds the raw result back.

Nothing here talks to a tracker. One write at a time:

1. `fetch_list` starts a fresh observation run (`runs/observations.json`) and lists the read/search calls;
   `observe` stores one observation per unit (last wins: the skill re-sends every page).
2. `plan` builds and saves a plan from this run's observations only.
3. `next_op` marks the first open create/update `in_flight` with the plan's `operation_id`, writes
   `runs/current-op.json` (what the guard hook checks) and `runs/op-<operation_id>.json` (the content sent),
   and returns the write call.
4. `record` reads the write result and a read-back and compares the read-back with the content sent (not the
   current unit). Equal: `published` with the plan's local sha. Different: `unverified` (R13). No or failed
   read-back: stays `in_flight` with the remote id when one was parsed.
5. An `in_flight` entry is never written again blindly. Recovery starts with `fetch-list` (or `plan`), which
   drops a leftover `current-op.json`: a known remote id is read, an unknown one is searched by identity;
   then `adopt` takes the hit. Absence is adopted only when no remote id is known (the next plan creates).

Adopt records the tracker item with local_sha = current canonical sha. Equal content: `published`, so the
next plan is `unchanged`. Different content: `unverified` (the plan shows a conflict) unless `accept` is set,
which a human chooses for a tracker that always converts the content. Exceptions: an in_flight update whose
recovery read still shows the content recorded before it did not land, so it returns to `published` with the
previous local sha (the next plan updates again); a remote id that differs from the ledger's is refused."""
from __future__ import annotations

import json
import uuid
from dataclasses import asdict, dataclass, field
from datetime import datetime, timedelta
from pathlib import Path
from typing import Sequence

from .canonical_json import arguments_sha  # noqa: F401  (re-exported: one implementation)
from .chain import _atomic_write
from .publish_config import Destination
from .publish_ledger import Ledger, LedgerEntry, iso_utc, parse_utc, save_ledger
from .publish_plan import RUNS_REL, Observation, build_plan, default_check, load_plan, save_plan
from .publish_units import Unit, canonical_sha
from .adapters.tracker import UNVERIFIED, ToolCall, TrackerAdapter, content_sha, error_obs, error_text
from .results import CheckResult, CheckStatus, exit_code

OBSERVATIONS_REL = RUNS_REL / "observations.json"
CURRENT_OP_REL = RUNS_REL / "current-op.json"
USED_REL = RUNS_REL / "current-op.used"  # R26: written by the guard hook when it lets the write through
OP_FILE = "op-{}.json"
WRITE_ACTIONS = ("create", "update")
PROBLEM_ACTIONS = ("conflict", "blocked", "undetermined")
IN_FLIGHT_MSG = "operation in flight; run fetch-list, observe and adopt"
# R21: absence of an in_flight create with no remote id is adopted only after two absent identity searches at
# least this far apart (search indexes lag).
ABSENT_RECHECK = timedelta(seconds=60)
# R25: `plan` counts an observation older than this (or any observation of a run started longer ago) as not
# observed. Separate from the plan's own 30-minute limit and from the R21 recheck.
OBSERVATION_MAX_AGE = timedelta(hours=1)
STALE_MSG = "observation stale; run fetch-list"
INCOMPLETE_CANDIDATES = "candidate reads incomplete"
# local_sha of an entry whose pre-update local sha is lost: never equal to a real sha, so the plan says update
UNKNOWN_PREVIOUS = "unknown-previous-local-sha"


@dataclass
class Outcome:
    results: list[CheckResult]
    payload: dict = field(default_factory=dict)
    code: int | None = None  # None: exit_code(results)

    @property
    def exit_code(self) -> int:
        return exit_code(self.results) if self.code is None else self.code


def _r(check_id: str, status: CheckStatus, message: str, location: object = None) -> CheckResult:
    return CheckResult(check_id, status, message, str(location) if location is not None else None)


def call_json(call: ToolCall) -> dict:
    return {"tool": call.tool, "arguments": call.arguments}


def _obs_json(o: Observation) -> dict:
    return {**asdict(o), "observed_at": iso_utc(o.observed_at)}


# --- observation run ---------------------------------------------------------------------------

def _obs_path(root: Path) -> Path:
    return Path(root) / OBSERVATIONS_REL


def start_run(root: Path, now: datetime) -> str:
    """A fresh, empty observation file: earlier observations never reach a new plan."""
    run_id = uuid.uuid4().hex
    path = _obs_path(root)
    path.parent.mkdir(parents=True, exist_ok=True)
    data = {"run_id": run_id, "started_at": iso_utc(now), "observations": []}
    _atomic_write(path, json.dumps(data, indent=2, ensure_ascii=False) + "\n")
    return run_id


def _read_run(root: Path) -> dict:
    path = _obs_path(root)
    if not path.is_file():
        raise FileNotFoundError("no observation run; run fetch-list first")
    data = json.loads(path.read_bytes().decode("utf-8"))
    if not isinstance(data, dict) or not isinstance(data.get("observations"), list):
        raise ValueError("observation file has an unexpected shape")
    return data


def load_run_observations(root: Path) -> list[Observation]:
    """This run's observations; [] when no run was started. Raises ValueError on a bad file."""
    try:
        data = _read_run(root)
    except FileNotFoundError:
        return []
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ValueError(f"observation file is not readable JSON: {exc}") from exc
    try:
        out = [Observation(**{**d, "observed_at": parse_utc(d["observed_at"])}) for d in data["observations"]]
    except (KeyError, TypeError) as exc:
        raise ValueError(f"observation file has an unexpected shape: {exc}") from exc
    for o in out:
        if o.status not in ("found", "absent", "error"):
            raise ValueError(f"unknown observation status {o.status!r}")
    return out


def run_started_at(root: Path) -> datetime | None:
    """When this run started; None when there is no run or the time is unreadable."""
    try:
        return parse_utc(_read_run(root)["started_at"])
    except (FileNotFoundError, OSError, UnicodeDecodeError, json.JSONDecodeError, KeyError, TypeError, ValueError):
        return None


def store_observation(root: Path, obs: Observation, *, replace_absent: bool = False) -> None:
    """Replace the unit's observation in the current run (last wins). Raises FileNotFoundError without a run.

    Exception (R21): an absent observation never replaces an earlier absent one for the same unit, so the time
    of the first absent search survives a repeated search; `replace_absent` overrides that for an earlier absent
    that no longer counts (observed before the create was issued)."""
    data = _read_run(root)
    if obs.status == "absent" and not replace_absent and any(isinstance(d, dict) and d.get("unit_id") == obs.unit_id
                                      and d.get("status") == "absent" for d in data["observations"]):
        return
    kept = [d for d in data["observations"] if not (isinstance(d, dict) and d.get("unit_id") == obs.unit_id)]
    data["observations"] = [*kept, _obs_json(obs)]
    _atomic_write(_obs_path(root), json.dumps(data, indent=2, ensure_ascii=False) + "\n")


# --- follow-up calls ---------------------------------------------------------------------------

def follow_up_calls(adapter: TrackerAdapter, dest: Destination, unit_id: str, obs: Observation,
                    result: object) -> list[ToolCall]:
    """Calls the skill runs before observing the unit again: the next page of an incomplete search, or the
    reads of unverified search candidates (observe them again with kind candidates)."""
    if obs.status != "error":
        return []
    if obs.detail == "incomplete search":
        call = adapter.next_page_call(dest, unit_id, result)
        if call is not None:
            return [call]
    if obs.detail.startswith("unverified candidates"):
        return adapter.candidate_calls(dest, result)
    return []


def _parse_stdin_observation(data: object) -> tuple[str, object, str | None] | CheckResult:
    if not isinstance(data, dict):
        return _r("publish.input", CheckStatus.ERROR, "stdin must be a JSON object with kind, result, error")
    kind, error = data.get("kind"), data.get("error")
    if not isinstance(kind, str) or not kind:
        return _r("publish.input", CheckStatus.ERROR, "stdin needs a string 'kind' (for example read or search)")
    if error is not None and not isinstance(error, str):
        return _r("publish.input", CheckStatus.ERROR, "stdin 'error' must be a string or null")
    return kind, data.get("result"), error


def _observe(adapter: TrackerAdapter, dest: Destination, unit_id: str, kind: str, result: object,
             error: str | None, now: datetime) -> Observation | CheckResult:
    try:
        return adapter.observe(unit_id, result, error, now, kind=kind, identity_field=dest.identity_field)
    except (ValueError, TypeError) as exc:
        return _r("publish.observe", CheckStatus.ERROR, f"cannot read the tracker result: {exc}", unit_id)


def _stored(root: Path, unit_id: str) -> Observation | None:
    try:
        observations = load_run_observations(root)
    except ValueError:
        return None
    return next((o for o in observations if o.unit_id == unit_id), None)


def _candidate_listing(root: Path, unit_id: str) -> str | None:
    """The "unverified candidates:" detail adopt stored for the unit in this run, or None."""
    try:
        listings = _read_run(root).get("candidate_listings")
    except (FileNotFoundError, OSError, UnicodeDecodeError, json.JSONDecodeError, ValueError):
        return None
    detail = listings.get(unit_id) if isinstance(listings, dict) else None
    return detail if isinstance(detail, str) and detail.startswith(UNVERIFIED) else None


def _candidates_gate(root: Path, adapter: TrackerAdapter, unit_id: str, result: object,
                     now: datetime, *, from_adopt: bool = False) -> Observation | None:
    """A `candidates` observation counts only against this run's search of the unit: the stored observation
    must be the "unverified candidates:" error (for adopt: the listing adopt stored) and the reads must cover
    every listed id. Else an error observation (undetermined); None when the reads may be decided."""
    stored = _stored(root, unit_id)
    detail = stored.detail if stored is not None and stored.status == "error" else ""
    if not detail.startswith(UNVERIFIED) and from_adopt:
        detail = _candidate_listing(root, unit_id) or ""
    if not detail.startswith(UNVERIFIED):
        return error_obs(unit_id, INCOMPLETE_CANDIDATES, now)
    listed = {i.strip() for i in detail[len(UNVERIFIED):].split(",") if i.strip()}
    reads = result if isinstance(result, list) else [result]
    read_ids = {adapter.read_id(r) for r in reads if isinstance(r, dict)}
    if not listed or not listed <= read_ids:
        return error_obs(unit_id, INCOMPLETE_CANDIDATES, now)
    return None


def _remember_candidates(root: Path, obs: Observation, now: datetime) -> None:
    """Store an "unverified candidates:" search seen by adopt, so the candidate reads can be checked against it.

    It goes to a separate `candidate_listings` map, never over the unit's observation: replacing a stored first
    absent would restart the R21 clock on every recovery round, so the entry could never be resolved (R29)."""
    try:
        try:
            data = _read_run(root)
        except FileNotFoundError:
            start_run(root, now)
            data = _read_run(root)
        listings = data.get("candidate_listings")
        data["candidate_listings"] = {**(listings if isinstance(listings, dict) else {}), obs.unit_id: obs.detail}
        _atomic_write(_obs_path(root), json.dumps(data, indent=2, ensure_ascii=False) + "\n")
    except (OSError, UnicodeDecodeError, json.JSONDecodeError, ValueError):
        pass  # the later candidates adopt is refused (fail closed)


# --- commands ----------------------------------------------------------------------------------

def _first_absent(root: Path, unit_id: str) -> Observation | None:
    """This run's absent observation of the unit, or None (no run, unreadable run, other status)."""
    try:
        observations = load_run_observations(root)
    except ValueError:
        return None
    return next((o for o in observations if o.unit_id == unit_id and o.status == "absent"), None)


def _remember_absent(root: Path, obs: Observation, now: datetime, *, replace: bool = False) -> None:
    """Store the first absent search of the unit; start a run when there is none (nothing to lose then)."""
    try:
        store_observation(root, obs, replace_absent=replace)
    except FileNotFoundError:
        start_run(root, now)
        store_observation(root, obs)
    except (OSError, UnicodeDecodeError, ValueError):
        pass  # the refusal stands either way; the next attempt is refused again until a run holds the time


def fetch_list(root: Path, units: Sequence[Unit], ledger: Ledger, dest: Destination, adapter: TrackerAdapter,
               now: datetime) -> Outcome:
    _remove_current_op(root)  # recovery starts here: the guard must not allow the old write again
    entries = ledger.for_target(dest.target)
    calls: list[dict] = []
    for unit_id, e in entries.items():
        if not e.remote_id:  # an in_flight create whose result never came back
            calls.append({"unit_id": unit_id, "kind": "search", "call": call_json(adapter.search_call(dest, unit_id))})
        else:
            calls.append({"unit_id": unit_id, "kind": "read",
                          "call": call_json(adapter.read_call(dest, e.remote_id))})
    for u in units:
        if u.id not in entries:
            calls.append({"unit_id": u.id, "kind": "search", "call": call_json(adapter.search_call(dest, u.id))})
    run_id = start_run(root, now)
    return Outcome([_r("publish.fetch-list", CheckStatus.PASSED,
                       f"{len(calls)} call(s) to run; observe each result (run {run_id})")],
                   {"run_id": run_id, "calls": calls})


def observe(root: Path, dest: Destination, adapter: TrackerAdapter, unit_id: str, data: object,
            now: datetime) -> Outcome:
    parsed = _parse_stdin_observation(data)
    if isinstance(parsed, CheckResult):
        return Outcome([parsed], {"observation": None, "next_calls": []})
    kind, result, error = parsed
    obs = _observe(adapter, dest, unit_id, kind, result, error, now)
    if isinstance(obs, CheckResult):
        return Outcome([obs], {"observation": None, "next_calls": []})
    if kind == "candidates" and not error:
        refused = _candidates_gate(root, adapter, unit_id, result, now)
        if refused is not None:  # not stored: the search's own observation stays (undetermined)
            return Outcome([_r("publish.observe", CheckStatus.UNVERIFIED,
                               f"not observed: {INCOMPLETE_CANDIDATES}; observe the search again, run every "
                               "candidate read it lists, then observe them with kind candidates", unit_id)],
                           {"observation": _obs_json(refused), "next_calls": []})
    try:
        store_observation(root, obs)
    except FileNotFoundError as exc:
        return Outcome([_r("publish.observe", CheckStatus.ERROR, str(exc), unit_id)],
                       {"observation": None, "next_calls": []})
    except (OSError, UnicodeDecodeError, ValueError) as exc:
        return Outcome([_r("publish.observe", CheckStatus.ERROR, f"cannot store the observation: {exc}", unit_id)],
                       {"observation": None, "next_calls": []})
    nxt = [call_json(c) for c in follow_up_calls(adapter, dest, unit_id, obs, result)]
    if obs.status == "error":
        hint = ("; run next_calls and observe again with kind candidates and the list of read results"
                if obs.detail.startswith("unverified candidates") else "; run next_calls and observe again with every page")
        msg = f"not observed: {obs.detail}" + (hint if nxt else "")
        row = _r("publish.observe", CheckStatus.UNVERIFIED, msg, unit_id)
    else:
        row = _r("publish.observe", CheckStatus.PASSED, f"observed: {obs.status}", unit_id)
    return Outcome([row], {"observation": _obs_json(obs), "next_calls": nxt})


def _plan_status(action: str) -> CheckStatus:
    if action in PROBLEM_ACTIONS:
        return CheckStatus.FAILED
    if action in ("orphan", "skipped"):
        return CheckStatus.SKIPPED
    return CheckStatus.PASSED


def plan(root: Path, units: Sequence[Unit], load_rows: Sequence[CheckResult], ledger: Ledger, dest: Destination,
         adapter: TrackerAdapter, now: datetime) -> Outcome:
    """Build and save a plan. Exit: 1 for conflict/blocked/undetermined items, 2 for errors, else 0.

    Unit load rows: drafts become `skipped` items, placeholder rows are already `blocked` items, the
    language note is printed but does not change the exit code."""
    try:
        observations = load_run_observations(root)
    except ValueError as exc:
        return Outcome([_r("publish.plan", CheckStatus.ERROR, str(exc), OBSERVATIONS_REL.as_posix())])
    started = run_started_at(root)
    run_stale = started is None or now - started > OBSERVATION_MAX_AGE
    observations = [o if not run_stale and now - o.observed_at <= OBSERVATION_MAX_AGE
                    else Observation(o.unit_id, "error", None, None, o.observed_at, STALE_MSG)
                    for o in observations]
    skipped = [r for r in load_rows if r.check_id == "publish.unit.draft"]
    info = [r for r in load_rows if r.check_id == "publish.language"]
    other = [r for r in load_rows if r.check_id not in ("publish.unit.draft", "publish.unit.placeholder",
                                                        "publish.language")
             and r.status is not CheckStatus.PASSED]

    def check(unit: Unit) -> list[str]:
        return [*default_check(unit), *adapter.limits_check(unit)]

    _remove_current_op(root)  # a new plan starts recovery as well

    p = build_plan(units, ledger, observations, dest, now, check, skipped=skipped)
    save_plan(root, p)
    rows = [_r(f"publish.plan.{i.action}", _plan_status(i.action), i.reason, i.unit_id) for i in p.items]
    counts = {a: sum(1 for i in p.items if i.action == a) for a in ("create", "update", "unchanged")}
    summary = _r("publish.plan", CheckStatus.PASSED,
                 f"plan {p.plan_id} saved: {counts['create']} create, {counts['update']} update, "
                 f"{counts['unchanged']} unchanged; nothing written to the tracker")
    results = [summary, *rows, *other, *info]
    code = exit_code([*rows, *other])
    return Outcome(results, {"plan_id": p.plan_id, "items": [asdict(i) for i in p.items]}, code)


def _current_op_path(root: Path) -> Path:
    return Path(root) / CURRENT_OP_REL


def read_current_op(root: Path) -> dict | None:
    path = _current_op_path(root)
    if not path.is_file():
        return None
    try:
        data = json.loads(path.read_bytes().decode("utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError):
        return {}
    return data if isinstance(data, dict) else {}


def _remove_used(root: Path) -> None:
    (Path(root) / USED_REL).unlink(missing_ok=True)


def _remove_current_op(root: Path, operation_id: str | None = None) -> None:
    """Remove current-op.json and the guard's used marker; with an operation id, only when current-op names that
    operation (without one, a leftover marker goes even when there is no current-op)."""
    path = _current_op_path(root)
    if not path.is_file():
        if operation_id is None:
            _remove_used(root)
        return
    if operation_id is not None and (read_current_op(root) or {}).get("operation_id") != operation_id:
        return
    path.unlink(missing_ok=True)
    _remove_used(root)


def _op_path(root: Path, operation_id: str) -> Path:
    return Path(root) / RUNS_REL / OP_FILE.format(operation_id)


def _save_sent(root: Path, operation_id: str, unit: Unit, local_sha: str, now: datetime,
               previous_local_sha: str | None = None) -> None:
    data = {"operation_id": operation_id, "unit_id": unit.id, "title": unit.title, "body": unit.body,
            "local_sha": local_sha, "content_sha": content_sha(unit.title, unit.body), "created_at": iso_utc(now),
            "previous_local_sha": previous_local_sha}
    path = _op_path(root, operation_id)
    path.parent.mkdir(parents=True, exist_ok=True)
    _atomic_write(path, json.dumps(data, indent=2, ensure_ascii=False) + "\n")


def _load_sent(root: Path, operation_id: str, unit_id: str) -> dict | None:
    try:
        data = json.loads(_op_path(root, operation_id).read_bytes().decode("utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError):
        return None
    ok = (isinstance(data, dict) and data.get("operation_id") == operation_id and data.get("unit_id") == unit_id
          and all(isinstance(data.get(k), str) and data.get(k) for k in ("title", "local_sha", "content_sha"))
          and isinstance(data.get("body"), str))
    return data if ok else None


def next_op(root: Path, plan_id: str, units: Sequence[Unit], ledger: Ledger, dest: Destination,
            adapter: TrackerAdapter, now: datetime) -> Outcome:
    empty = {"call": None, "current_op": None, "readback": None}
    p = load_plan(root, plan_id, units, now)
    if isinstance(p, CheckResult):
        return Outcome([p], empty)
    if p.target != dest.target:
        return Outcome([_r("publish.next", CheckStatus.FAILED,
                           f"plan is for {p.target}, config says {dest.target}; build a new plan")], empty)
    entries = ledger.for_target(dest.target)
    pending = read_current_op(root)
    if pending:
        e = next((x for x in entries.values() if x.operation_id == pending.get("operation_id")), None)
        if e is not None and e.state == "in_flight":
            return Outcome([_r("publish.next", CheckStatus.ERROR, IN_FLIGHT_MSG, e.unit_id)], empty)
    by_id = {u.id: u for u in units}
    for item in p.items:
        if item.action not in WRITE_ACTIONS:
            continue
        e = entries.get(item.unit_id)
        if e is not None and e.operation_id == item.operation_id:
            if e.state == "in_flight":
                return Outcome([_r("publish.next", CheckStatus.ERROR, IN_FLIGHT_MSG, item.unit_id)], empty)
            continue  # published or unverified: this operation has its result
        if e is not None and e.state == "in_flight":
            return Outcome([_r("publish.next", CheckStatus.ERROR, IN_FLIGHT_MSG, item.unit_id)], empty)
        unit = by_id[item.unit_id]  # load_plan guarantees every planned unit still exists
        try:
            if item.action == "create":
                if e is not None:
                    return Outcome([_r("publish.next", CheckStatus.FAILED,
                                       "ledger changed since the plan; build a new plan", item.unit_id)], empty)
                call = adapter.create_call(unit, dest)
                entry = LedgerEntry(dest.target, unit.id, None, None, p.local_shas[unit.id], None, now,
                                    item.operation_id, "in_flight")
            else:
                if e is None or e.state != "published" or not e.remote_id:
                    return Outcome([_r("publish.next", CheckStatus.FAILED,
                                       "ledger changed since the plan; build a new plan", item.unit_id)], empty)
                call = adapter.update_call(unit, dest, e.remote_id)
                entry = LedgerEntry(dest.target, unit.id, e.remote_id, e.remote_url, p.local_shas[unit.id],
                                    e.remote_sha, now, item.operation_id, "in_flight")
        except ValueError as exc:
            return Outcome([_r("publish.next", CheckStatus.ERROR, f"cannot build the call: {exc}", unit.id)], empty)
        _save_sent(root, item.operation_id, unit, p.local_shas[unit.id], now,
                   e.local_sha if item.action == "update" and e is not None else None)
        ledger.upsert(entry)
        save_ledger(root, ledger)
        op = {"operation_id": item.operation_id, "plan_id": p.plan_id, "unit_id": unit.id, "tool": call.tool,
              "arguments_sha": arguments_sha(call.arguments), "created_at": iso_utc(now)}
        path = _current_op_path(root)
        path.parent.mkdir(parents=True, exist_ok=True)
        _remove_used(root)  # a new operation: the guard lets its write through once
        _atomic_write(path, json.dumps(op, indent=2, ensure_ascii=False) + "\n")
        readback = call_json(adapter.read_call(dest, entry.remote_id)) if entry.remote_id else None
        how = "read it back with readback" if readback else "pipe the write result to readback --op " + item.operation_id
        return Outcome([_r("publish.next", CheckStatus.PASSED,
                           f"{item.action} {unit.id}: run the call, {how}, then record --op {item.operation_id}",
                           unit.id)], {"call": call_json(call), "current_op": op, "readback": readback})
    _remove_current_op(root)
    return Outcome([_r("publish.next", CheckStatus.PASSED, "nothing left")], empty)


def readback(root: Path, operation_id: str, data: object, ledger: Ledger, dest: Destination,
             adapter: TrackerAdapter) -> Outcome:
    """The read call for the item a write created: stdin is the raw write result. Changes nothing."""
    cid = "publish.readback"
    empty = {"readback": None}
    entry = next((e for e in ledger.for_target(dest.target).values()
                  if e.operation_id == operation_id and e.state == "in_flight"), None)
    if entry is None:
        return Outcome([_r(cid, CheckStatus.ERROR, f"no in_flight operation {operation_id} in the ledger")], empty)
    try:
        remote_id, _ = adapter.parse_write(data if isinstance(data, dict) else {})
    except (ValueError, TypeError, AttributeError) as exc:
        return Outcome([_r(cid, CheckStatus.ERROR, f"write result unreadable ({exc}); record it with the error, "
                           "then stop", entry.unit_id)], empty)
    return Outcome([_r(cid, CheckStatus.PASSED, f"read {remote_id} back, then record --op {operation_id}",
                       entry.unit_id)], {"readback": call_json(adapter.read_call(dest, remote_id))})


def record(root: Path, operation_id: str, data: object, units: Sequence[Unit], ledger: Ledger, dest: Destination,
           adapter: TrackerAdapter, now: datetime) -> Outcome:
    cid = "publish.record"
    if not isinstance(data, dict) or "write" not in data:
        return Outcome([_r(cid, CheckStatus.ERROR, "stdin must be a JSON object with write and readback")])
    entry = next((e for e in ledger.for_target(dest.target).values()
                  if e.operation_id == operation_id and e.state == "in_flight"), None)
    if entry is None:
        return Outcome([_r(cid, CheckStatus.ERROR, f"no in_flight operation {operation_id} in the ledger")])
    sent = _load_sent(root, operation_id, entry.unit_id)
    if sent is None:
        return Outcome([_r(cid, CheckStatus.ERROR, f"the sent content of operation {operation_id} is missing or "
                           f"unreadable ({OP_FILE.format(operation_id)}); run fetch-list, observe and adopt",
                           entry.unit_id)])
    uid = entry.unit_id
    write, readback = data.get("write"), data.get("readback")
    try:
        remote_id, remote_url = adapter.parse_write(write if isinstance(write, dict) else {})
    except (ValueError, TypeError, AttributeError) as exc:
        _remove_current_op(root, operation_id)
        return Outcome([_r(cid, CheckStatus.ERROR, f"write result unreadable ({exc}); the entry stays in_flight: "
                           "run fetch-list, observe and adopt", uid)])
    entry.remote_id, entry.remote_url = remote_id, remote_url or entry.remote_url or ""
    rb_error = "no read-back" if readback is None else (error_text(readback) if isinstance(readback, dict)
                                                         else "unexpected read-back shape")
    rb_sha = None if rb_error else adapter.remote_sha(readback)
    if rb_error or rb_sha is None:
        ledger.upsert(entry)
        save_ledger(root, ledger)
        _remove_current_op(root, operation_id)
        why = rb_error or "read-back has no comparable content"
        return Outcome([_r(cid, CheckStatus.UNVERIFIED, f"written as {remote_id}, not verified ({why}); the entry "
                           "stays in_flight: run fetch-list, observe and adopt", uid)],
                       {"remote_id": remote_id})
    obs = _observe(adapter, dest, uid, "read", readback, None, now)
    # identity + id via the read observation; name and body via content_sha, which hashes the normalized
    # name and description (equal to: normalize(name) == normalize(title) and roundtrip_ok(sent body, description))
    same = (isinstance(obs, Observation) and obs.status == "found" and obs.remote_id == remote_id
            and rb_sha == sent["content_sha"] == content_sha(sent["title"], sent["body"]))
    entry.remote_sha, entry.published_at, entry.local_sha = rb_sha, now, sent["local_sha"]
    entry.state = "published" if same else "unverified"
    ledger.upsert(entry)
    save_ledger(root, ledger)
    _remove_current_op(root, operation_id)
    _op_path(root, operation_id).unlink(missing_ok=True)
    if same:
        return Outcome([_r(cid, CheckStatus.PASSED, f"published as {remote_id}", uid)], {"remote_id": remote_id})
    detail = obs.detail if isinstance(obs, Observation) and obs.status == "error" else "read-back differs"
    return Outcome([_r(cid, CheckStatus.UNVERIFIED, f"tracker changed the content on conversion ({detail}); "
                       "check the item, then adopt", uid)], {"remote_id": remote_id})


def adopt(root: Path, unit_id: str, data: object, units: Sequence[Unit], ledger: Ledger, dest: Destination,
          adapter: TrackerAdapter, now: datetime, *, accept: bool = False) -> Outcome:
    cid = "publish.adopt"
    empty = {"next_calls": []}
    unit = next((u for u in units if u.id == unit_id), None)
    if unit is None:
        return Outcome([_r(cid, CheckStatus.ERROR, "not a local publish unit", unit_id)], empty)
    parsed = _parse_stdin_observation(data)
    if isinstance(parsed, CheckResult):
        return Outcome([parsed], empty)
    kind, result, error = parsed
    obs = _observe(adapter, dest, unit_id, kind, result, error, now)
    if isinstance(obs, CheckResult):
        return Outcome([obs], empty)
    if kind == "candidates" and not error and obs.status != "error":
        refused = _candidates_gate(root, adapter, unit_id, result, now, from_adopt=True)
        if refused is not None:
            obs = refused
    elif obs.status == "error" and obs.detail.startswith(UNVERIFIED):
        _remember_candidates(root, obs, now)
    old = ledger.for_target(dest.target).get(unit_id)
    if obs.status == "error":
        nxt = [call_json(c) for c in follow_up_calls(adapter, dest, unit_id, obs, result)]
        return Outcome([_r(cid, CheckStatus.ERROR, f"cannot adopt: {obs.detail}; nothing changed", unit_id)],
                       {"next_calls": nxt})
    if obs.status == "absent":
        if old is None:
            return Outcome([_r(cid, CheckStatus.PASSED, "not in the tracker and not in the ledger; nothing to "
                               "adopt, the next plan creates it", unit_id)], empty)
        if old.remote_id:
            return Outcome([_r(cid, CheckStatus.ERROR, f"write landed as {old.remote_id}; read it (a search miss "
                               "does not prove it is gone)", unit_id)],
                           {"next_calls": [call_json(adapter.read_call(dest, old.remote_id))]})
        first = _first_absent(root, unit_id)
        # Only a search made after the create was issued counts (`next` sets published_at to that moment); an
        # absent seen by the plan before the create proves nothing about where the write went.
        stale = first is not None and first.observed_at < old.published_at
        if first is None or stale or now - first.observed_at < ABSENT_RECHECK:
            if first is None or stale:
                _remember_absent(root, obs, now, replace=stale)
                first = obs
            after = iso_utc(first.observed_at + ABSENT_RECHECK)
            return Outcome([_r(cid, CheckStatus.UNVERIFIED, f"search again after {after}; index may lag (an "
                               "interrupted create is adopted as absent only after two absent searches at least "
                               "60 seconds apart); nothing changed", unit_id)], empty)
        ledger.entries = [e for e in ledger.entries if e is not old]
        save_ledger(root, ledger)
        _remove_current_op(root, old.operation_id)
        _op_path(root, old.operation_id).unlink(missing_ok=True)
        return Outcome([_r(cid, CheckStatus.PASSED, "not in the tracker; ledger entry removed, the next plan "
                           "creates it", unit_id)], empty)
    if obs.remote_sha is None:
        read = adapter.read_call(dest, obs.remote_id)
        return Outcome([_r(cid, CheckStatus.UNVERIFIED, f"found {obs.remote_id} without its content; run the read "
                           "call and adopt again with kind read", unit_id)], {"next_calls": [call_json(read)]})
    if old is not None and old.remote_id and obs.remote_id != old.remote_id:
        return Outcome([_r(cid, CheckStatus.FAILED, f"remote id differs from the ledger ({obs.remote_id} found, "
                           f"{old.remote_id} recorded); a human decides which item is the unit's; nothing changed",
                           unit_id)], empty)
    if (old is not None and old.state == "in_flight" and old.remote_id and old.remote_sha
            and obs.remote_sha == old.remote_sha):
        # The update never landed (tool error, timeout or a denied prompt): the tracker still shows the content
        # recorded before it. Back to published with the previous local sha, so the next plan says update.
        sent = _load_sent(root, old.operation_id, unit_id) or {}
        previous = sent.get("previous_local_sha")
        old.local_sha = previous if isinstance(previous, str) and previous else UNKNOWN_PREVIOUS
        old.state = "published"
        ledger.upsert(old)
        save_ledger(root, ledger)
        _remove_current_op(root, old.operation_id)
        _op_path(root, old.operation_id).unlink(missing_ok=True)
        return Outcome([_r(cid, CheckStatus.PASSED, f"{obs.remote_id} still shows the content recorded before the "
                           "update: the update did not land; the next plan updates it again", unit_id)], empty)
    url = old.remote_url if old is not None and old.remote_id == obs.remote_id and old.remote_url else ""
    op = old.operation_id if old is not None else uuid.uuid4().hex
    differs = obs.remote_sha != content_sha(unit.title, unit.body)
    state = "unverified" if differs and not accept else "published"
    ledger.upsert(LedgerEntry(dest.target, unit_id, obs.remote_id, url, canonical_sha(unit), obs.remote_sha, now,
                              op, state))
    save_ledger(root, ledger)
    _remove_current_op(root, op)
    _op_path(root, op).unlink(missing_ok=True)
    if state == "unverified":
        return Outcome([_r(cid, CheckStatus.UNVERIFIED,
                           f"{obs.remote_id} found, but its content differs from the local unit; recorded as "
                           "unverified (the plan shows a conflict): check the item, then adopt --accept to keep "
                           "the tracker's form", unit_id)], empty)
    if differs:
        return Outcome([_r(cid, CheckStatus.PASSED, f"adopted {obs.remote_id} as is (accepted although its "
                           "content differs from the local unit)", unit_id)], empty)
    return Outcome([_r(cid, CheckStatus.PASSED, f"adopted {obs.remote_id}", unit_id)], empty)


def status(root: Path, units: Sequence[Unit], ledger: Ledger, dest: Destination,
           adapter: TrackerAdapter | None = None) -> Outcome:
    known = {u.id for u in units}
    rows: list[CheckResult] = []
    entries = sorted(ledger.for_target(dest.target).values(), key=lambda e: e.unit_id)
    for e in entries:
        if e.unit_id not in known:
            rows.append(_r("publish.status.orphan", CheckStatus.SKIPPED,
                           f"in the ledger ({e.state}, {e.remote_id}) but no longer a local unit; never deleted",
                           e.unit_id))
        elif e.state == "in_flight":
            rows.append(_r("publish.status.in_flight", CheckStatus.UNVERIFIED,
                           f"operation {e.operation_id} did not finish; run fetch-list, observe and adopt", e.unit_id))
        elif e.state == "unverified":
            rows.append(_r("publish.status.unverified", CheckStatus.UNVERIFIED,
                           f"{e.remote_id}: tracker changed content on conversion; check it, then adopt", e.unit_id))
        else:
            rows.append(_r("publish.status.published", CheckStatus.PASSED, f"{e.remote_id} {e.remote_url or ''}".strip(),
                           e.unit_id))
    if not rows:
        rows.append(_r("publish.status", CheckStatus.PASSED, f"nothing published to {dest.target} yet"))
    data = [{**asdict(e), "published_at": iso_utc(e.published_at),
             "read_call": call_json(adapter.read_call(dest, e.remote_id)) if adapter and e.remote_id else None}
            for e in entries]
    return Outcome(rows, {"entries": data, "current_op": read_current_op(root)})
