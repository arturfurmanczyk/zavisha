# /// script
# requires-python = ">=3.11"
# dependencies = ["pyyaml>=6", "jsonschema>=4", "tzdata>=2025.2; sys_platform == 'win32'"]
# ///
"""One release from finished code to production: uv run --script release.py [--root PATH] <command>

profile check
new --target REF [--base REF] [--release-version X]
refresh REL-NNN | test REL-NNN | scan REL-NNN | check REL-NNN
finding REL-NNN SEC-NNN --decision fix|accept --reason TEXT --by WHO
accept REL-NNN ACC-NNN --result pass|fail|not-checked --note TEXT --by WHO
ship REL-NNN start [--outside-window REASON] | next [--rollback] | health | status
ship REL-NNN step STEP --result done|failed|skipped [--note TEXT] [--rollback]
ship REL-NNN finish --outcome released|rolled-back|stopped [--note TEXT]

It never runs a deployment step: `next` prints the step for a person. Only `health` contacts the application, with
GET requests to the addresses of the profile; `scan` may ask the OSV database about names and versions of libraries.
Project root: --root, else $CLAUDE_PROJECT_DIR, else the current directory.
Exit codes: 0 ok, 1 failed or refused, 2 unverified or error.
"""
from __future__ import annotations

import argparse
import os
import sys
from datetime import datetime
from pathlib import Path

PLUGIN = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PLUGIN / "lib"))

from zavisha_core import (release_checks, release_health, release_log, release_plan, release_profile,  # noqa: E402
                          release_scan, release_scope)
from zavisha_core import release_spec as spec  # noqa: E402
from zavisha_core.results import CheckResult, CheckStatus, exit_code, format_results  # noqa: E402

STATUS = {spec.PASSED: CheckStatus.PASSED, spec.FAILED: CheckStatus.FAILED, spec.SKIPPED: CheckStatus.UNVERIFIED,
          spec.UNVERIFIED: CheckStatus.UNVERIFIED}


def _now() -> datetime:
    return datetime.now().astimezone()


def _ok(check_id: str, message: str) -> list[CheckResult]:
    return [CheckResult(check_id, CheckStatus.PASSED, message)]


def _profile(root: Path) -> spec.Profile:
    bad = [r for r in release_profile.check(root, _now().date()) if r.status is not CheckStatus.PASSED]
    if bad:
        raise spec.ReleaseError("release.profile", "; ".join(r.message for r in bad))
    return release_profile.load(root)


def _open_plan(root: Path, release_id: str) -> tuple[Path, spec.Plan]:
    path = spec.plan_path(root, release_id)
    plan = release_plan.parse(path)
    if plan.status not in ("draft", "in-review"):
        raise spec.ReleaseError("release.plan", f"{release_id} is {plan.status}; new code is a new release")
    return path, plan


# --- before the approval ------------------------------------------------------------------------------------------

def profile_check(root: Path, args) -> list[CheckResult]:
    release_scope.check_root(root)
    return release_profile.check(root, _now().date())


def new(root: Path, args) -> list[CheckResult]:
    profile = _profile(root)
    last = release_log.last_released(root)
    base = args.base or last
    running = release_log.in_progress(root)
    if not base and running:
        raise spec.ReleaseError("release.target", f"{running[0]} is still in progress; finish it first, or name the "
                                                  "commit that runs in production with --base")
    if not base:
        raise spec.ReleaseError("release.target", "this is the first release: name the commit that runs in production "
                                                  "with --base")
    target = release_scope.resolve_commit(root, args.target)
    replaces = last if last and not release_scope.holds(root, target, last) else ""
    if replaces and not args.base:
        raise spec.ReleaseError("release.target", f"the commit {last[:12]}, released last, is not part of this one: "
                                                  "this release would undo it, or it came in as another commit; a "
                                                  "person names the base with --base")
    scope = release_scope.resolve(root, release_scope.resolve_commit(root, base), target, profile)
    trace = release_scope.trace(root, scope)
    path = release_plan.create(root, PLUGIN / "templates" / "analysis", scope, profile,
                               release_profile.digest(profile), args.release_version, _now(),
                               knowledge_templates=PLUGIN / "templates" / "knowledge", replaces=replaces)
    release_plan.refresh(path, trace=trace)
    rows = [CheckResult("release.base", CheckStatus.UNVERIFIED, f"the base is not {last[:12]}, the commit released "
                        "last" + ("; that commit is not in this one, so say whether its changes are" if replaces
                                  else "; is the named commit really the one in production?"))] if last and scope.base != last else []
    return rows + _ok("release.new", f"{path.stem}: {scope.commits} commit(s), {len(scope.files)} file(s), "
                              f"{len(scope.migrations)} migration(s), {len(trace)} requirement(s) or scenario(s)")


def refresh(root: Path, args) -> list[CheckResult]:
    path, plan = _open_plan(root, args.release)
    profile = _profile(root)
    scope = release_scope.resolve(root, plan.base, plan.target, profile)
    trace = release_scope.trace(root, scope)
    release_plan.refresh(path, scope=scope, trace=trace, profile=profile,
                         profile_hash=release_profile.digest(profile))
    return _ok("release.refresh", f"{plan.id}: scope, trace and steps are written again")


def _rows(results: list[spec.RunResult]) -> list[CheckResult]:
    return [CheckResult(f"release.{r.id}", STATUS[r.state], f"{r.state}: {r.note}") for r in results]


def test(root: Path, args) -> list[CheckResult]:
    path, plan = _open_plan(root, args.release)
    profile = _profile(root)
    other = release_scope.other_files(root, plan.target)
    if other:
        raise spec.ReleaseError("release.target", "the project folder holds other code than the target commit, so the "
                                f"tests would say nothing about the release: {release_checks.names(other)}")
    results = release_scan.tests(root, profile, plan.target, _now)
    if not release_scope.same_code(root, plan.target):
        results = [spec.RunResult(r.id, spec.UNVERIFIED if r.state == spec.PASSED else r.state, r.commit, r.at,
                                  f"{r.note}; the code changed while the tests ran") for r in results]
    spec.save_tests(root, plan.id, results, profile.tests)
    release_plan.refresh(path, runs=results)
    return _rows(results)


def scan(root: Path, args) -> list[CheckResult]:
    path, plan = _open_plan(root, args.release)
    profile = _profile(root)
    scope = release_scope.resolve(root, plan.base, plan.target, profile)
    results = [release_scan.secrets(root, scope, profile.scan_secrets, _now()),
               release_scan.dependencies(root, scope, profile.scan_dependencies, _now())]
    for result in results:
        spec.save_scan(root, plan.id, result)
    release_plan.refresh(path, scans=results)
    return _rows([r.run for r in results])


def finding(root: Path, args) -> list[CheckResult]:
    path, plan = _open_plan(root, args.release)
    row = next((f for f in plan.findings if f.id == args.id), None)
    key = row.finding.split(" ", 1)[0] if row else ""
    if args.decision == "accept" and release_plan.scan_of(key) == "secrets" and not key.startswith("scan:"):
        raise spec.ReleaseError("release.finding", "a found secret cannot be accepted; remove it, or list a false "
                                                   "alarm in .gitleaksignore and commit it")
    release_plan.set_finding(path, args.id, args.decision, args.reason, args.by)
    return _ok("release.finding", f"{args.id}: {args.decision}, by {spec.one_line(args.by)}")


def accept(root: Path, args) -> list[CheckResult]:
    path, _ = _open_plan(root, args.release)
    release_plan.set_acceptance(path, args.id, args.result, args.note, args.by, _now().date())
    return _ok("release.accept", f"{args.id}: {args.result}, by {spec.one_line(args.by)}")


def check(root: Path, args) -> list[CheckResult]:
    path = spec.plan_path(root, args.release)
    results = release_checks.check_plan(root, path, _now().date())
    if not any(r.check_id == "release.plan" for r in results):
        print("The approval confirms:")
        for line in release_checks.decisions(release_plan.parse(path)) or ["(no result and no decision yet)"]:
            print(f"- {line}")
        print()
    return results


# --- the deployment -----------------------------------------------------------------------------------------------

def _approved(root: Path, release_id: str) -> tuple[Path, spec.Plan]:
    path = spec.plan_path(root, release_id)
    plan = release_plan.parse(path)
    if plan.status != "approved":
        raise spec.ReleaseError("release.approval", f"{release_id} is not approved; use /zavisha:approve")
    if not plan.approved_body or plan.approved_body != release_checks.digest(path):
        raise spec.ReleaseError("release.approval", f"{release_id} changed after the approval, or it was approved by an "
                                                    "older zavisha plugin; it needs a new plan and a new approval")
    return path, plan


def _steps(root: Path, plan: spec.Plan) -> spec.Profile:
    """The profile the approval was given for."""
    profile = release_profile.load(root)
    if release_profile.digest(profile) != plan.profile_hash:
        raise spec.ReleaseError("release.profile", "the profile changed after the approval; put it back, go back with "
                                                   "next --rollback, or finish this release as stopped")
    return profile


def _kept(root: Path, release_id: str) -> Path:
    """A small project folder with the approved plan and profile, made at the start of the deployment."""
    return spec.state_dir(root, release_id) / "approved"


def _keep(root: Path, release_id: str) -> None:
    for source in (root / spec.PROFILE_PATH, spec.plan_path(root, release_id)):
        copy = _kept(root, release_id) / source.relative_to(root)
        copy.parent.mkdir(parents=True, exist_ok=True)
        copy.write_bytes(source.read_bytes())


def _started(root: Path, release_id: str) -> tuple[spec.Plan, spec.Profile, list[CheckResult]]:
    """The plan and the profile this deployment started with. A later change of them never closes the way back."""
    try:
        plan, profile = _approved(root, release_id)[1], release_profile.load(root)
        if release_profile.digest(profile) == plan.profile_hash:
            return plan, profile, []
    except spec.ReleaseError:
        pass
    kept = _kept(root, release_id)
    if spec.plan_path(kept, release_id).is_file():
        message, place = "the plan or the profile changed after the start; this comes from the approved ones", kept
    else:
        message, place = "the plan or the profile changed and the approved ones are not in this project folder; read " \
                         "each step with care", root
    return (release_plan.parse(spec.plan_path(place, release_id)), release_profile.load(place),
            [CheckResult("release.profile", CheckStatus.UNVERIFIED, message)])


def _running(root: Path, release_id: str, rollback: bool = False) -> list[spec.LogEntry]:
    entries = release_log.load(root, release_id)
    if release_id in release_log.in_progress(root) or (rollback and release_log.can_reopen(root, release_id)):
        return entries
    raise spec.ReleaseError("release.log", f"{release_id} {_state(entries)}")


def _state(entries: list[spec.LogEntry]) -> str:
    end = release_log.outcome(entries)
    if end is not None:
        return f"has ended: {end.result}"
    return "is not started" if not entries else "is being rolled back" if _going_back(entries) else "is in progress"


def _going_back(entries: list[spec.LogEntry]) -> bool:
    return any(e.event == "rollback-step" and e.result != "skipped" for e in entries)


def _print_step(step: spec.Step, rollback: bool) -> None:
    print(f"{'Rollback step' if rollback else 'Step'}: {step.id} - {step.title}")
    print("A person runs this command:" if step.how == "command" else "A person does this:")
    print(step.text)
    print(f"Done when: {step.done_when}")
    print(f"Source: {step.source}")
    if not step.reversible:
        print("This step cannot be undone.")
    print()


def ship_start(root: Path, args) -> list[CheckResult]:
    entries = release_log.load(root, args.release)
    if entries:
        raise spec.ReleaseError("release.log", f"{args.release} {_state(entries)}; it cannot start again")
    path, plan = _approved(root, args.release)
    rows = release_checks.check_plan(root, path, _now().date())
    bad = [r for r in rows if r.status in (CheckStatus.FAILED, CheckStatus.ERROR)]
    if bad:
        return bad
    warnings = [r for r in rows if r.check_id == "release.branch" and r.status is not CheckStatus.PASSED]
    profile = _steps(root, plan)
    now, note = _now(), ""
    if not release_profile.in_window(profile, now):
        reason = spec.one_line(args.outside_window)
        if not reason:
            window = profile.window
            raise spec.ReleaseError("release.window", f"now is outside the window ({', '.join(window.days)} "
                                                      f"{window.start}-{window.end} {window.zone})")
        note = f"outside the window: {reason}"
    _keep(root, plan.id)
    release_log.start(root, plan.id, plan.target, now, note)
    final = [s.id for s in profile.steps
             if not s.reversible and release_checks.applies(s, bool(plan.migrations))]
    return warnings + _ok("release.start", f"{plan.id} started for commit {plan.target[:12]}"
                                + (f"; cannot be undone: {', '.join(final)}" if final else ""))


def _next(profile: spec.Profile, plan: spec.Plan, entries: list[spec.LogEntry], rollback: bool) -> spec.Step | None:
    step = release_log.next_step(profile.rollback if rollback else profile.steps, entries, bool(plan.migrations),
                                 rollback)
    if rollback or step is None or not release_checks.waits_for_backup(profile, step):
        return step
    # a skipped backup comes back before the first step that needs it
    done = {e.id: e.result for e in entries if e.event == "step"}.get(profile.backup.step) == "done"
    return step if done else next(s for s in profile.steps if s.id == profile.backup.step)


def _forward(root: Path, release_id: str) -> tuple[spec.Plan, spec.Profile, list[CheckResult]]:
    """For a step towards the new version, with a warning when other code could be deployed than the approved one."""
    if _going_back(_running(root, release_id)):
        raise spec.ReleaseError("release.step", "this release is being rolled back; use --rollback")
    _, plan = _approved(root, release_id)
    profile = _steps(root, plan)
    rows, other = [], []
    try:
        rows.append(release_checks.branch(root, plan, profile))
        other = release_scope.other_files(root, plan.target)
    except spec.ReleaseError as exc:  # only warnings: a branch removed meanwhile must not stop a deployment halfway
        rows.append(CheckResult(exc.check_id, CheckStatus.UNVERIFIED, f"not compared with the approved commit: "
                                                                      f"{exc.message}"))
    if other:
        rows.append(CheckResult("release.target", CheckStatus.UNVERIFIED, "the project folder holds other code than "
                                f"the approved commit: {release_checks.names(other)}; put it back before a step that "
                                "deploys from this folder"))
    return plan, profile, [r for r in rows if r.status is not CheckStatus.PASSED]


def _prepare_step(root: Path, args) -> tuple[spec.Plan, spec.Profile, list[CheckResult], list[spec.LogEntry]]:
    entries = _running(root, args.release, args.rollback)
    return *(_started if args.rollback else _forward)(root, args.release), entries


def ship_next(root: Path, args) -> list[CheckResult]:
    plan, profile, rows, entries = _prepare_step(root, args)
    step = _next(profile, plan, entries, args.rollback)
    if step is None:
        then = ("finish" if not _unhealthy(profile, entries) else "run health; when it does not pass, a person decides "
                "about the way back" + ("" if args.rollback else " (next --rollback)"))
        return rows + _ok("release.step", f"no {'rollback ' if args.rollback else ''}step is left; {then}")
    if not args.rollback and any(e.event == "step" and (e.id, e.result) == (step.id, "skipped") for e in entries):
        rows.append(CheckResult("release.backup", CheckStatus.UNVERIFIED, "the backup was skipped; the step after it "
                                                                          "is not given without a backup"))
    _print_step(step, args.rollback)
    return rows + _ok("release.step", f"{step.id} is next; record the result a person reports")


def ship_step(root: Path, args) -> list[CheckResult]:
    plan, profile, rows, entries = _prepare_step(root, args)
    step = _next(profile, plan, entries, args.rollback)
    if step is None or step.id != args.id:
        raise spec.ReleaseError("release.step", f"'{spec.one_line(args.id)}' is not the next step"
                                                + (f"; the next one is '{step.id}'" if step else ""))
    release_log.record_step(root, plan.id, step.id, args.result, args.note, _now(), args.rollback)
    if args.result == "failed":
        return rows + [CheckResult("release.step", CheckStatus.FAILED,
                                   f"{step.id} failed; a person decides: try again, next --rollback, or stop")]
    return rows + _ok("release.step", f"{step.id}: {args.result}")


def ship_health(root: Path, args) -> list[CheckResult]:
    entries = _running(root, args.release)
    _, profile, rows = _started(root, args.release)
    results = release_health.probe(profile)
    release_log.record_health(root, args.release, results, _now())
    if any(r.status is not CheckStatus.PASSED for r in results) and profile.health:
        rows.append(CheckResult("release.health", CheckStatus.UNVERIFIED, "a person decides: check again, or "
                                + ("repeat a rollback step" if _going_back(entries) else "go back with next --rollback")))
    return rows + results


def ship_status(root: Path, args) -> list[CheckResult]:
    plan = release_plan.parse(spec.plan_path(root, args.release))
    entries = release_log.load(root, plan.id)
    for e in entries:
        print(f"{e.at}  {e.event}  {e.id}  {e.result}" + (f"  {e.note}" if e.note else ""))
    state = _state(entries)
    if entries and release_log.outcome(entries) is None:
        back = _going_back(entries)
        started, profile, _ = _started(root, plan.id)
        step = _next(profile, started, entries, back)
        state += f", next: {step.id if step else 'health, then finish'}"
    others = [r for r in release_log.in_progress(root) if r != plan.id]
    also = f"; also in progress: {', '.join(others)}" if others else ""
    return _ok("release.status", f"{plan.id}: plan {plan.status}, the deployment {state}{also}")


def _unhealthy(profile: spec.Profile, entries: list[spec.LogEntry]) -> list[str]:
    """Health addresses without a passed check after the last step."""
    last = max((n for n, e in enumerate(entries) if e.event in ("step", "rollback-step")), default=-1)
    latest = {e.id: e.result for e in entries[last + 1:] if e.event == "health"}
    return [h.id for h in profile.health if latest.get(h.id) != spec.PASSED]


def ship_finish(root: Path, args) -> list[CheckResult]:
    entries = _running(root, args.release)
    if args.outcome != "stopped":
        back = args.outcome == "rolled-back"
        if back:
            plan, profile, _ = _started(root, args.release)
        else:
            plan = _approved(root, args.release)[1]
            profile = _steps(root, plan)
        if back != _going_back(entries):
            raise spec.ReleaseError("release.finish", "no rollback step was recorded" if back
                                    else "this release was rolled back; it cannot end as released")
        step = _next(profile, plan, entries, back)
        if step is not None:
            raise spec.ReleaseError("release.finish", f"step '{step.id}' is not done")
        bad = _unhealthy(profile, entries)
        if bad:
            raise spec.ReleaseError("release.finish", f"no passed health check after the last step: {', '.join(bad)}")
        if not profile.health and not spec.one_line(args.note):
            raise spec.ReleaseError("release.finish", "the profile has no health address; say in the note how the "
                                                      "application was checked")
    release_log.finish(root, args.release, args.outcome, args.note, _now())
    return _ok("release.finish", f"{args.release}: {args.outcome}")


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Lead one release. A person runs every production command.")
    parser.add_argument("--root", default=None, help="project root (default: $CLAUDE_PROJECT_DIR or cwd)")
    commands = parser.add_subparsers(dest="command", required=True)
    sub = commands.add_parser("profile").add_subparsers(dest="action", required=True).add_parser("check")
    sub.set_defaults(work=profile_check)
    sub = commands.add_parser("new")
    sub.add_argument("--target", required=True)
    sub.add_argument("--base", default="")
    sub.add_argument("--release-version", default="")
    sub.set_defaults(work=new)
    for name, work in (("refresh", refresh), ("test", test), ("scan", scan), ("check", check)):
        sub = commands.add_parser(name)
        sub.add_argument("release")
        sub.set_defaults(work=work)
    sub = commands.add_parser("finding")
    sub.add_argument("release")
    sub.add_argument("id")
    sub.add_argument("--decision", required=True, choices=[d for d in spec.FINDING_DECISIONS if d])
    sub.add_argument("--reason", required=True)
    sub.add_argument("--by", required=True)
    sub.set_defaults(work=finding)
    sub = commands.add_parser("accept")
    sub.add_argument("release")
    sub.add_argument("id")
    sub.add_argument("--result", required=True, choices=[r for r in spec.ACCEPTANCE_RESULTS if r])
    sub.add_argument("--note", default="")
    sub.add_argument("--by", required=True)
    sub.set_defaults(work=accept)
    ship = commands.add_parser("ship")
    ship.add_argument("release")
    actions = ship.add_subparsers(dest="action", required=True)
    sub = actions.add_parser("start")
    sub.add_argument("--outside-window", default="", help="reason to start outside the window")
    sub.set_defaults(work=ship_start)
    sub = actions.add_parser("next")
    sub.add_argument("--rollback", action="store_true")
    sub.set_defaults(work=ship_next)
    sub = actions.add_parser("step")
    sub.add_argument("id")
    sub.add_argument("--result", required=True, choices=spec.STEP_RESULTS)
    sub.add_argument("--note", default="")
    sub.add_argument("--rollback", action="store_true")
    sub.set_defaults(work=ship_step)
    for name, work in (("health", ship_health), ("status", ship_status)):
        actions.add_parser(name).set_defaults(work=work)
    sub = actions.add_parser("finish")
    sub.add_argument("--outcome", required=True, choices=spec.OUTCOMES)
    sub.add_argument("--note", default="")
    sub.set_defaults(work=ship_finish)
    return parser


def main(argv: list[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    root = Path(args.root or os.environ.get("CLAUDE_PROJECT_DIR") or Path.cwd()).resolve()
    sys.stdout.reconfigure(encoding="utf-8")
    try:
        results = args.work(root, args)
    except spec.ReleaseError as exc:
        results = [CheckResult(exc.check_id, CheckStatus.FAILED, exc.message)]
    except Exception as exc:  # last resort: no traceback, and no message that could hold a secret
        results = [CheckResult("release.error", CheckStatus.ERROR, f"the command failed ({type(exc).__name__})")]
    sys.stdout.write(format_results(results))
    return exit_code(results)


if __name__ == "__main__":
    sys.exit(main())
