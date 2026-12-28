"""The checks of a release plan and the digest a person's approval covers.

`check_plan` compares the plan with the profile, git, the stored results and the flags as they are now. A `failed` or
`error` row stops the approval and the start of the deployment; `unverified` rows are warnings. What could not be
checked is never `passed`."""
from __future__ import annotations

import hashlib
import json
import re
from collections.abc import Callable, Iterable
from datetime import date
from pathlib import Path

from . import flags, release_log, release_plan, release_profile, release_scope
from . import release_spec as spec
from .artifact import OWNER_PLACEHOLDERS, Artifact, parse_artifact
from .results import CheckResult, CheckStatus
from .spec_engine import run_bounded

DIGEST_KEY = "approved_body"
# what the approval itself changes in the frontmatter; everything else is covered by the digest
_NOT_COVERED = frozenset(("status", "version", "verified_by", DIGEST_KEY))
_THREAT_AREAS = ("security", "money")
_LINE_RE = re.compile(r":\d+(?:-\d+)?$")
_NAME_PREFIX_RE = re.compile(r"^(?:\d{4}-\d{2}-\d{2}|\d+)-")
_BAD = (CheckStatus.FAILED, CheckStatus.ERROR)


def digest(path: Path) -> str:
    """SHA-256 of the text and of the frontmatter without the fields an approval writes."""
    art = parse_artifact(Path(path))
    if not isinstance(art, Artifact):
        raise spec.ReleaseError("release.plan", art.message)
    meta = {str(k): str(v) for k, v in art.meta.items() if k not in _NOT_COVERED}
    covered = json.dumps([meta, release_plan.body_hash(path)], ensure_ascii=False, sort_keys=True)
    return hashlib.sha256(covered.encode("utf-8")).hexdigest()


def blockers(root: Path, path: Path, today: date | None = None, run: Callable = run_bounded) -> list[CheckResult]:
    return [r for r in check_plan(root, path, today, run) if r.status in _BAD]


def decisions(plan: spec.Plan) -> list[str]:
    """Every acceptance result and decision with the person who gave it: what the approval confirms."""
    return ([f"{r.id} {r.result or 'no result'} ({r.by or 'nobody'})" + (f": {r.note}" if r.note else "")
             for r in plan.acceptance]
            + [f"{f.id} {f.decision or 'no decision'} ({f.by or 'nobody'}): {f.reason or 'no reason'}"
               for f in plan.findings])


def check_file(path: Path) -> list[CheckResult]:
    """Only whether the plan can be read: gate B1 also sees old, approved plans, whose commit is long gone by."""
    try:
        release_plan.parse(path)
    except spec.ReleaseError as exc:
        return [_row("release.plan", CheckStatus.FAILED, exc.message, path)]
    return [_row("release.plan", CheckStatus.PASSED, "the plan can be read", path)]


def check_plan(root: Path, path: Path, today: date | None = None, run: Callable = run_bounded) -> list[CheckResult]:
    root, path, today = Path(root), Path(path), today or date.today()
    try:
        plan = release_plan.parse(path)
        expected = spec.plan_path(root, plan.id)
        if path.resolve() != expected.resolve():
            raise spec.ReleaseError("release.plan", f"the plan must be {expected.relative_to(root).as_posix()}")
    except spec.ReleaseError as exc:
        return [_row("release.plan", CheckStatus.FAILED, exc.message, path)]
    results = [r for r in release_profile.check(root, today) if r.status is not CheckStatus.PASSED]
    if results:
        return results  # nothing below can be judged without the profile
    try:
        profile = release_profile.load(root)
    except spec.ReleaseError as exc:
        return [_row(exc.check_id, CheckStatus.FAILED, exc.message, path)]
    scope: spec.Scope | None = None

    def scoped() -> CheckResult:
        nonlocal scope
        row, scope = _target(root, plan, profile, run)
        return row

    results.append(_guarded("release.approval", path, lambda: _approval(plan)))
    results.append(_guarded("release.profile", path, lambda: _profile(plan, profile)))
    results.append(_guarded("release.target", path, scoped))
    if plan.replaces:
        results.append(_row("release.replaces", CheckStatus.UNVERIFIED, f"the commit {plan.replaces[:12]}, released "
                            "last, is not in this one; whether its changes came in another way was not checked", path))
    results.append(_guarded("release.branch", path, lambda: branch(root, plan, profile, run)))
    results.append(_guarded("release.tests", path, lambda: _tests(root, plan, profile)))
    for scan_id in ("secrets", "dependencies"):
        results.append(_guarded(f"release.{scan_id}", path, lambda s=scan_id: _scan(root, plan, s)))
    if scope is None:
        results += [_row(c, CheckStatus.ERROR, "not checked: the scope of the release is not known", path)
                    for c in ("release.flags", "release.threats")]
    else:
        results.append(_guarded("release.flags", path, lambda: _flags(root, scope)))
        results.append(_guarded("release.threats", path, lambda: _threats(root, plan, scope)))
    results.append(_guarded("release.acceptance", path, lambda: _acceptance(plan)))
    results.append(_guarded("release.rollback", path, lambda: _rollback(plan, profile)))
    results.append(_guarded("release.trace", path, lambda: _trace(plan)))
    results.append(_guarded("release.restore-test", path, lambda: _restore_test(profile, today)))
    return results


def _row(check_id: str, status: CheckStatus, message: str, location: Path | None = None) -> CheckResult:
    return CheckResult(check_id, status, message, str(location) if location is not None else None)


def _guarded(check_id: str, path: Path, check: Callable[[], CheckResult]) -> CheckResult:
    """A check that breaks is an `error`, so it stops the release like a failed one."""
    try:
        result = check()
    except (spec.ReleaseError, flags.RegisterError) as exc:
        message = exc.message if isinstance(exc, spec.ReleaseError) else str(exc)
        return _row(check_id, CheckStatus.FAILED, message, path)
    except Exception as exc:  # fail closed; the text of an unknown error could quote anything
        return _row(check_id, CheckStatus.ERROR, f"the check broke ({type(exc).__name__})", path)
    return _row(result.check_id, result.status, result.message, path)


def _verdict(check_id: str, problems: Iterable[str], ok: str) -> CheckResult:
    found = list(problems)
    if found:
        more = f"; and {len(found) - 8} more" if len(found) > 8 else ""
        return _row(check_id, CheckStatus.FAILED, "; ".join(found[:8]) + more)
    return _row(check_id, CheckStatus.PASSED, ok)


# --- the single checks --------------------------------------------------------------------------------------------

def _approval(plan: spec.Plan) -> CheckResult:
    if plan.status == "approved":
        return _verdict("release.approval", ["the plan changed after the approval; it needs a new plan and a new "
                                             "approval"] * (plan.approved_body != digest(plan.path)),
                        "the plan is the approved one")
    owner = str(parse_artifact(plan.path).meta.get("owner") or "").strip()
    return _verdict("release.approval", ["the plan has no owner; write the name of a person in 'owner' of the "
                                         "frontmatter"] * (not owner or owner.lower() in OWNER_PLACEHOLDERS),
                    "the plan can be approved when nothing else stops it")


def branch(root: Path, plan: spec.Plan, profile: spec.Profile, run: Callable = run_bounded) -> CheckResult:
    """A warning: the script cannot see whether a step deploys the approved commit or the end of a branch."""
    if release_scope.later_code(root, profile.source_ref, plan.target, run):
        return _row("release.branch", CheckStatus.UNVERIFIED, f"{profile.source_ref} already holds other code than "
                    f"the commit {plan.target[:12]}; a step that deploys the branch would deploy that code")
    return _row("release.branch", CheckStatus.PASSED, f"{profile.source_ref} holds the code of the release")


def _profile(plan: spec.Plan, profile: spec.Profile) -> CheckResult:
    changed = plan.profile_hash != release_profile.digest(profile)
    return _verdict("release.profile", ["the profile changed after the approval; put it back, or make a new plan"
                                         if plan.status == "approved" else
                                         "the profile changed since the plan was written; run refresh"] * changed,
                    "the profile is complete and the one of the plan")


def _target(root: Path, plan: spec.Plan, profile: spec.Profile,
            run: Callable) -> tuple[CheckResult, spec.Scope | None]:
    if not (spec.COMMIT_RE.fullmatch(plan.target) and spec.COMMIT_RE.fullmatch(plan.base)):
        return _verdict("release.target", ["the plan does not name a full target and base commit"], ""), None
    scope = release_scope.resolve(root, plan.base, plan.target, profile, run)
    problems = []
    if not release_scope.contains(root, profile.source_ref, plan.target, run):
        problems.append(f"the commit is not in {profile.source_ref} (as this computer last fetched it)")
    other = release_scope.other_files(root, plan.target, run)
    if other:
        problems.append(f"the project folder holds other code than the target commit: {names(other)}")
    if plan.scope != release_plan.scope_table(scope):
        problems.append("the scope in the plan is not that of its commits; run refresh, then test and scan")
    last = release_log.last_released(root)
    if last and last != plan.replaces and not release_scope.holds(root, plan.target, last, run):
        problems.append(f"the commit {last[:12]}, released last, is not part of this release: it would be undone, "
                        "or it came in as another commit; make a new plan and name the base")
    return _verdict("release.target", problems, f"commit {plan.target[:12]}, {scope.commits} commit(s)"), scope


def names(files: list[str]) -> str:
    more = f" and {len(files) - 5} more" if len(files) > 5 else ""
    return spec.one_line(", ".join(files[:5])) + more


def _shown(plan: spec.Plan, result: spec.RunResult) -> bool:
    """The table a person reads says the same as the stored result."""
    row = next((c for c in plan.checks if c.id == result.id), None)
    return row is not None and (row.state, row.commit) == (result.state, result.commit)


def _tests(root: Path, plan: spec.Plan, profile: spec.Profile) -> CheckResult:
    stored = {r.id: r for r in spec.load_tests(root, plan.id) or ()}
    problems = []
    if stored and not spec.tests_belong_to(root, plan.id, profile.tests):
        return _verdict("release.tests", ["the test commands of the profile changed; run the tests again"], "")
    for command in profile.tests:
        result = stored.get(f"tests.{command.id}")
        if result is None:
            problems.append(f"tests '{command.id}' were not run in this project folder")
        elif result.commit != plan.target:
            problems.append(f"tests '{command.id}' were run for another commit")
        elif result.state != spec.PASSED:
            problems.append(f"tests '{command.id}': {result.state} ({result.note})")
        elif not _shown(plan, result):
            problems.append(f"the plan does not show the stored result of tests '{command.id}'; run them again")
    return _verdict("release.tests", problems, f"{len(profile.tests)} test command(s) passed for this commit")


def _scan(root: Path, plan: spec.Plan, scan_id: str) -> CheckResult:
    check_id = f"release.{scan_id}"
    scan = spec.load_scan(root, plan.id, scan_id)
    if scan is None:
        return _verdict(check_id, ["the scan was not run in this project folder"], "")
    if scan.run.commit != plan.target:
        return _verdict(check_id, ["the scan was run for another commit"], "")
    problems = []
    if not _shown(plan, scan.run):
        problems.append("the plan does not show the stored result; run the scan again")
    if scan.run.state == spec.UNVERIFIED or (scan.run.state != spec.PASSED and not scan.findings):
        problems.append(f"{scan.run.state}: {scan.run.note}")
    rows = {row.finding.split(" ", 1)[0]: row for row in plan.findings}
    seen = {release_plan.finding_key(f.key) for f in scan.findings}
    # found earlier, and no finished scan has removed it since
    for key, row in rows.items():
        if key not in seen and (release_plan.scan_of(key) or "dependencies") == scan_id:
            if scan_id == "secrets" and not key.startswith("scan:"):
                problems.append(f"{row.id}: a secret found by an earlier scan; only a scan that runs can clear it")
            elif row.decision != "accept" or not (row.reason and row.by):
                problems.append(f"{row.id}: from an earlier scan, not accepted with a reason and a person")
    accepted = 0
    for finding in scan.findings:
        row = rows.get(release_plan.finding_key(finding.key))
        if row is None:
            problems.append(f"a finding is missing in the plan ({finding.place or finding.key}); run the scan again")
        elif scan_id == "secrets" and not finding.key.startswith("scan:"):
            problems.append(f"{row.id}: a secret in {finding.place}; remove it, or list a false alarm in "
                            ".gitleaksignore")
        elif row.decision != "accept":
            problems.append(f"{row.id}: {'to be fixed' if row.decision == 'fix' else 'no decision'}")
        elif not (row.reason and row.by):
            problems.append(f"{row.id}: accepted without a reason or a person")
        else:
            accepted += 1
    if not problems and scan.run.state == spec.SKIPPED:
        return _row(check_id, CheckStatus.UNVERIFIED, f"not checked, accepted by a person: {scan.run.note}")
    return _verdict(check_id, problems, f"{scan.run.note}; {accepted} accepted")


def _short(name: str) -> str:
    return _NAME_PREFIX_RE.sub("", name)


def _relevant(root: Path, scope: spec.Scope) -> tuple[list[flags.Flag], list[flags.Flag]]:
    """(flags that belong to this release, unresolved flags that belong to no change)"""
    register = flags.load(root)
    if register is None:
        return [], []
    names, files = {_short(c) for c in scope.changes}, set(scope.files)
    linked, loose = [], []
    for flag in register.flags:
        places = (flag.source, flag.found_by.partition(":")[2])
        in_file = any(_LINE_RE.sub("", p.strip().strip("`")).replace("\\", "/") in files for p in places)
        if in_file or names & {_short(c) for c in flag.changes}:
            linked.append(flag)
        elif not flag.changes and flag.status in flags.UNRESOLVED:
            loose.append(flag)
    return linked, loose


def _flags(root: Path, scope: spec.Scope) -> CheckResult:
    linked, loose = _relevant(root, scope)
    problems = [f"{f.id} ({f.area}) is {f.status}" for f in linked if f.status in flags.UNRESOLVED]
    problems += [f"{f.id} ({f.area}) is {f.status} and belongs to no change" for f in loose]
    if not problems and flags.load(root) is None:
        return _row("release.flags", CheckStatus.UNVERIFIED, "there is no flag register: nobody looked at the "
                    "consequences of these changes")
    return _verdict("release.flags", problems, f"{len(linked)} flag(s) of this release, none unresolved")


def _threats(root: Path, plan: spec.Plan, scope: spec.Scope) -> CheckResult:
    linked, loose = _relevant(root, scope)
    needed = [f.id for f in (*linked, *loose) if f.area in _THREAT_AREAS and f.status != "not-applicable"]
    problems = []
    if needed and not plan.threats:
        problems.append(f"no threat is written although {', '.join(needed)} concerns security or money")
    for row in plan.threats:
        place = _LINE_RE.sub("", row.place.strip().strip("`"))
        if not place:
            problems.append(f"{row.id} names no place in the code")
        elif Path(place).is_absolute() or ".." in Path(place).parts or not (root / place).is_file():
            problems.append(f"{row.id} names a file that is not in the project")
    return _verdict("release.threats", problems, f"{len(plan.threats)} threat(s) written")


def _acceptance(plan: spec.Plan) -> CheckResult:
    problems = [] if plan.acceptance else ["there is no acceptance criterion"]
    for row in plan.acceptance:
        if not row.criterion:
            problems.append(f"{row.id} has no criterion")
        elif row.result == "fail":
            problems.append(f"{row.id} does not work")
        elif not row.result:
            problems.append(f"{row.id} has no result")
        elif not row.by:
            problems.append(f"{row.id} does not say who checked it")
        elif row.result == "not-checked" and not row.note:
            problems.append(f"{row.id} was not checked and has no reason")
    skipped = sum(row.result == "not-checked" for row in plan.acceptance)
    return _verdict("release.acceptance", problems,
                    f"{len(plan.acceptance) - skipped} work, {skipped} not checked, with a reason")


def applies(step: spec.Step, migrations: bool) -> bool:
    return step.only == "always" or migrations


def _backup_id(profile: spec.Profile) -> tuple[str, ...]:
    return (profile.backup.step,) if profile.backup else ()


def waits_for_backup(profile: spec.Profile, step: spec.Step) -> bool:
    """A step after the backup step that is not given while the backup is not done."""
    order = [s.id for s in profile.steps]
    return (profile.backup is not None and order.index(step.id) > order.index(profile.backup.step)
            and (not step.reversible or step.only == "migrations"))


def _rollback(plan: spec.Plan, profile: spec.Profile) -> CheckResult:
    migrations = bool(plan.migrations)
    steps = [s for s in profile.steps if applies(s, migrations)]
    problems = []
    if not steps:
        problems.append("no deployment step of the profile applies to this release")
    if not any(applies(s, migrations) for s in profile.rollback):
        problems.append("the profile has no rollback step")
    order = [s.id for s in steps]
    backup = order.index(profile.backup.step) if profile.backup and profile.backup.step in order else None
    if backup is not None and not steps[backup].reversible:
        problems.append(f"the backup step '{steps[backup].id}' is marked as one that cannot be undone; name the step "
                        "that makes the backup, or correct the mark")
    # steps such as a maintenance mode may come before the backup, but not all the steps of a migration
    of_migration = [s.id for s in steps if s.only == "migrations" and s.id not in _backup_id(profile)]
    needing = {s.id for s in steps if not s.reversible and s.id not in _backup_id(profile)} | set(of_migration[-1:])
    for number, step in enumerate(steps):
        if step.id in needing and (backup is None or number < backup):
            problems.append(f"no backup step comes before '{step.id}', which "
                            + ("changes the database" if step.reversible else "cannot be undone"))
    if migrations and backup is None:
        problems.append("the release has migrations and the profile names no backup step")
    return _verdict("release.rollback", problems, "there are rollback steps")


def _trace(plan: spec.Plan) -> CheckResult:
    if not plan.trace:
        return _row("release.trace", CheckStatus.SKIPPED, "there are no requirements to trace")
    open_rows = [f"{r.id} ({r.state})" for r in plan.trace if r.state != "tested"]
    if open_rows:
        return _row("release.trace", CheckStatus.UNVERIFIED,
                    f"{len(open_rows)} of {len(plan.trace)} without a test or a definition: {', '.join(open_rows[:8])}")
    return _row("release.trace", CheckStatus.PASSED, f"{len(plan.trace)} requirement(s) or scenario(s) have a test")


def _restore_test(profile: spec.Profile, today: date) -> CheckResult:
    check_id = "release.restore-test"
    if profile.backup is None:
        return _row(check_id, CheckStatus.SKIPPED, "the profile names no backup")
    if profile.backup.last_restore_test is None:
        return _row(check_id, CheckStatus.UNVERIFIED, "the backup was never restored as a test")
    age = (today - date.fromisoformat(profile.backup.last_restore_test)).days
    if age > profile.backup.max_age_days:
        return _row(check_id, CheckStatus.UNVERIFIED, f"the backup was last restored as a test {age} days ago")
    return _row(check_id, CheckStatus.PASSED, f"the backup was restored as a test {age} days ago")
