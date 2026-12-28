"""Human approval of artifacts: draft -> approved.

The frontmatter is edited textually (status, version, verified_by lines only) so
other keys, their order and comments survive. Line endings (LF or CRLF) are
preserved: the file is read and written as bytes and the dominant ending reused.

An estimate or a cost case is also checked here, whatever its gate report says (see
`estimate_approval`), and gets a `digest` line, so that every later change is noticed.
"""
from __future__ import annotations

import hashlib
import json
import re
import subprocess
from datetime import datetime
from pathlib import Path

from . import signals
from .artifact import Artifact, parse_text, validate_metadata
from .results import CheckResult, CheckStatus
from .spec_engine import run_bounded

FAST_SECONDS = 120
FAST_MIN_LINES = 150
NO_B2_VERDICT = ("unverified", "not_run", "skipped")
GATE_PATHS = ("short", "full")
NOT_B1_PREFIXES = ("b2.", "gate.")  # every other row of a gate report comes from B1
# B1 rows whose `unverified` is advice, not a missing verdict: `diagram.section-current` warns under
# `diagrams.sections: suggested` (under `required` it is `failed` and counts as any failed row)
# and the consequence flag rows `flags.open`, `flags.coverage`, `flags.way`, `flags.unassigned` (approval reads the
# live register itself and reports them as `approval.flags`); `flags.register` is not advisory;
# `estimate.item-size` only suggests a split and `estimate.mode-ratio` a second look at proposed hours
ADVISORY_B1_IDS = ("diagram.section-current", "flags.open", "flags.coverage", "flags.way", "flags.unassigned",
                  "estimate.item-size", "estimate.mode-ratio")

LOG_TITLE = "# Knowledge log"
LOG_HEADER = "| Date | Action | File | By | Commit | Note |"
LOG_SEPARATOR = "|------|--------|------|----|--------|------|"
LEGACY_LOG_HEADER = "| Date | Action | File | By | Note |"

_KEY_RE = {k: re.compile(rf"^{k}\s*:") for k in ("status", "version", "verified_by")}


def bump_minor(version: object) -> str | None:
    """'0.3' -> '0.4', '1.9' -> '1.10', 0.3 (float) -> '0.4'. None if unparseable."""
    text = str(version).strip()
    m = re.fullmatch(r"(\d+)(?:\.(\d+))?", text)
    if not m:
        return None
    return f"{m.group(1)}.{int(m.group(2) or 0) + 1}"


def _quote(value: str) -> str:
    return json.dumps(value, ensure_ascii=False)  # valid YAML double-quoted scalar


def _cell(value: str) -> str:
    return value.replace("|", "\\|").replace("\r", " ").replace("\n", " ")


def git_short_sha(root: Path) -> str:
    """Short HEAD SHA of the git repo at root; '-' if not a repo or git is unavailable."""
    try:
        proc = subprocess.run(["git", "-C", str(root), "rev-parse", "--short", "HEAD"],
                              capture_output=True, text=True, encoding="utf-8", timeout=10)
    except (OSError, subprocess.SubprocessError, ValueError):
        return "-"
    sha = proc.stdout.strip()
    return sha if proc.returncode == 0 and re.fullmatch(r"[0-9a-fA-F]+", sha) else "-"


def _fail(check_id: str, message: str, path: Path) -> list[CheckResult]:
    return [CheckResult(check_id, CheckStatus.FAILED, message, path.as_posix())]


def _edit_frontmatter(text: str, status_line: str, version_line: str, verified_line: str, nl: str) -> str | None:
    lines = text.splitlines(keepends=True)
    start = 1 if lines and lines[0].strip().lstrip("\ufeff") == "---" else None
    if start is None:
        return None
    end = next((i for i in range(1, len(lines)) if lines[i].strip() == "---"), None)
    if end is None:
        return None
    seen = {"status": False, "version": False, "verified_by": False}
    out = lines[:1]
    for line in lines[1:end]:
        for key, replacement in (("status", status_line), ("version", version_line), ("verified_by", verified_line)):
            if _KEY_RE[key].match(line) and not seen[key]:
                seen[key] = True
                line = replacement + nl
                break
        out.append(line)
    for key, replacement in (("status", status_line), ("version", version_line), ("verified_by", verified_line)):
        if not seen[key]:
            out.append(replacement + nl)
    return "".join(out + lines[end:])


def _rel(path: Path, root: Path) -> tuple[str, bool]:
    """(path relative to root, False), or (file name only, True) for a file outside the root."""
    try:
        return path.resolve().relative_to(root.resolve()).as_posix(), False
    except ValueError:
        return path.name, True


def _changed_lines(root: Path, rel: str) -> int | None:
    """Lines added plus removed against HEAD (`git diff --numstat`); None without git, HEAD or a tracked file."""
    def git(*args: str) -> subprocess.CompletedProcess | None:
        try:
            proc = run_bounded(["git", "--no-optional-locks", "-C", str(root), *args], timeout=10)
        except (OSError, subprocess.SubprocessError, ValueError):
            return None
        return proc if proc.returncode == 0 else None

    diff = git("diff", "--numstat", "HEAD", "--", rel)
    if diff is None:
        return None
    row = next((ln.split("\t") for ln in diff.stdout.splitlines() if ln.strip()), None)
    if row is None:
        return 0 if git("ls-files", "--error-unmatch", "--", rel) is not None else None
    try:
        return int(row[0]) + int(row[1])
    except (ValueError, IndexError):  # binary files print "-"
        return None


def _gate_state(root: Path, rel: str, outside: bool, raw: bytes) -> tuple[str, str, int]:
    """Compare the gate report for `rel` with the current bytes: (state, text, open_critical).

    A report counts only when its sha256 matches `raw`. States, in this order:
    "critical" (blocks), "findings" (open failed checks or majors), "missing" (no usable report, or
    one that does not name its gate path; text is the reason), "no-verdict" (current report, but it
    holds no B1 rows, a B1 row is `error`/`unverified` (an advisory `unverified` row, `ADVISORY_B1_IDS`, does
    not count), or the judge of a full path gave no verdict),
    "passed" (short path with clean B1, or full path with clean B1 and B2).
    """
    if outside:
        return "missing", "the file is outside the project root", 0
    report_path = root / ".zavisha" / "gates" / (rel.replace("/", "__") + ".json")
    if not report_path.is_file():
        return "missing", "no gate report for this file", 0
    try:
        report = json.loads(report_path.read_bytes().decode("utf-8"))
        sha, critical, b2 = report["sha256"], report["open_critical"], report["b2_status"]
        rows, found, mode = report.get("results", []), report.get("findings", []), report.get("path")
        if not (isinstance(sha, str) and isinstance(critical, int) and not isinstance(critical, bool)
                and isinstance(b2, str) and isinstance(rows, list) and isinstance(found, list)):
            raise TypeError("unexpected field types")
    except (OSError, UnicodeDecodeError, ValueError, KeyError, TypeError, AttributeError) as exc:
        return "missing", f"gate report unreadable ({type(exc).__name__})", 0
    if sha != hashlib.sha256(raw).hexdigest():
        return "missing", "the gate report is for an earlier version of the file", 0
    if critical > 0:
        return "critical", f"{critical} open critical finding(s)", critical
    failed = sum(1 for r in rows if isinstance(r, dict) and r.get("status") == "failed")
    major = sum(1 for f in found if isinstance(f, dict) and f.get("severity") == "major")
    if failed or major:
        return "findings", f"approved with open gate findings: {failed} failed checks, {major} major", 0
    if mode not in GATE_PATHS:
        return "missing", "the gate report does not name its gate path (short or full); run /zavisha:gate", 0
    b1 = [r for r in rows if isinstance(r, dict) and not str(r.get("check_id", "")).startswith(NOT_B1_PREFIXES)]
    if not b1:
        return "no-verdict", "the gate report holds no B1 checks; run /zavisha:gate", 0
    unchecked = sorted({str(r.get("check_id")) for r in b1 if r.get("status") in ("error", "unverified")
                        and not (r.get("status") == "unverified" and r.get("check_id") in ADVISORY_B1_IDS)})
    if unchecked:
        return "no-verdict", f"B1 checks without a verdict: {', '.join(unchecked)}", 0
    if mode == "short" and b2 == "not_run":
        return "passed", "current gate report (short path: B1 only)", 0
    if b2 in NO_B2_VERDICT:
        message = next((r["message"] for r in reversed(rows) if isinstance(r, dict)
                        and str(r.get("check_id", "")).startswith("b2.") and r.get("status") == "unverified"
                        and isinstance(r.get("message"), str) and r["message"]), "")
        cause = f": {message[:200]}" if message else ""
        return "no-verdict", f"judge gave no verdict ({b2}){cause}", 0
    return "passed", f"current gate report ({mode} path, b2_status: {b2})", 0


GATE_UNVERIFIED_IDS = ("approval.gate-missing", "approval.gate-findings")


def find_project_root(artifact: Path) -> Path | None:
    """The project root of `artifact`: the nearest ancestor holding `.zavisha/config.yml`, else the
    nearest ancestor whose `knowledge/` directory contains the artifact, else None (never the cwd)."""
    artifact = Path(artifact).resolve()
    for parent in artifact.parents:
        if (parent / ".zavisha" / "config.yml").is_file():
            return parent
    for parent in artifact.parents:
        knowledge = parent / "knowledge"
        if knowledge.is_dir() and artifact.is_relative_to(knowledge):
            return parent
    return None


def no_root_result(artifact: Path) -> CheckResult:
    return CheckResult("approval.root", CheckStatus.ERROR,
                       "cannot find the project root: no .zavisha/config.yml or knowledge/ folder above the file; "
                       "nothing written. Approve a file inside an initialised project", Path(artifact).as_posix())


def unverified_gate_note(results: list[CheckResult]) -> str | None:
    """Closing line for the CLI when an approval went through with an unverified gate result."""
    if not any(r.check_id == "approval.approve" and r.status is CheckStatus.PASSED for r in results):
        return None
    hit = next((r for r in results if r.check_id in GATE_UNVERIFIED_IDS and r.status is CheckStatus.UNVERIFIED), None)
    return f"approved; gate unverified: {hit.check_id}" if hit else None


def approve(path: Path, approver: str, note: str, now: datetime, log_path: Path) -> list[CheckResult]:
    """Approve `path`; see the module docstring. Besides the approval result the list may carry
    `approval.gate*` (human gate B4), `approval.fast` and `approval.signals` (a warning when a
    feedback signal could not be recorded; recording never blocks approval)."""
    path = Path(path)
    log_path = Path(log_path)
    root = log_path.resolve().parent.parent
    extra: list[CheckResult] = []

    def signal(kind: str, data: dict) -> None:
        try:
            signals.record(root, kind, data, now)
        except (OSError, ValueError) as exc:
            extra.append(CheckResult("approval.signals", CheckStatus.UNVERIFIED,
                                     f"cannot record feedback signal '{kind}': {exc}", path.as_posix()))

    out = _approve(path, approver, note, now, log_path, root, extra, signal)
    if any(r.check_id == "approval.approve" for r in out):
        return out + extra
    return out + [r for r in extra if r.check_id == "approval.signals"]  # gate notes only describe an approval


def _flag_rows(root: Path, path: Path) -> tuple[list[CheckResult], bool]:
    """(rows of the live flag register that concern `path`, whether `path` belongs to a change)."""
    from . import flag_checks
    folder = flag_checks.change_dir_of(root, path)
    if folder is None:
        return flag_checks.check_artifact_flags(root, path), False
    rows = flag_checks.check_change(root, path)
    open_row = next((r for r in rows if r.check_id == "flags.open"), None)
    if open_row is not None and open_row.status is not CheckStatus.SKIPPED:
        rows = rows + [r for r in flag_checks.check_register(root) if r.status is CheckStatus.FAILED]
    return rows, True


def _flags_row(root: Path, path: Path) -> CheckResult | None:
    """The `approval.flags` row for `path`, None when the register holds no problem. `failed` means refuse."""
    try:
        rows, is_change = _flag_rows(root, path)
    except (OSError, UnicodeDecodeError, ValueError) as exc:
        rows = [CheckResult("flags.register", CheckStatus.ERROR, str(exc), None)]
        is_change = _rel(path, root)[0].split("/")[0] != "knowledge"  # fail closed for anything that may be a change
    bad = [r for r in rows if r.status in (CheckStatus.UNVERIFIED, CheckStatus.FAILED, CheckStatus.ERROR)]
    if not bad:
        return None
    parts = [f"{r.check_id}: {r.message}" for r in bad]
    message = "; ".join(parts)
    if any(r.check_id == "flags.register" and r.status is CheckStatus.ERROR for r in bad):
        message = "cannot read the register; " + message
    blocking = any((r.check_id in ("flags.open", "flags.coverage") and r.status is CheckStatus.UNVERIFIED)
                   or (r.check_id == "flags.register" and r.status in (CheckStatus.ERROR, CheckStatus.FAILED))
                   for r in bad)
    gate, config_note = "warn", ""
    try:
        from .config import load_config
        gate = load_config(root).flags_gate
    except (ValueError, OSError, UnicodeDecodeError) as exc:  # ConfigError is a ValueError
        gate = "block"
        config_note = f" (cannot read .zavisha/config.yml: {exc})"
    if gate == "block" and is_change and blocking:
        return CheckResult("approval.flags", CheckStatus.FAILED,
                           f"flags.gate: block{config_note}; open consequence flags stop the approval: {message}. "
                           f"Nothing written", path.as_posix())
    return CheckResult("approval.flags", CheckStatus.UNVERIFIED, message + config_note, path.as_posix())


def _legal_brief_rows(root: Path, path: Path) -> list[CheckResult]:
    """The `approval.legal-brief` row; when it is `failed` (refuse), the blocking rows follow it.

    The brief leaves the company, so its blockers run here whatever the gate report says. Any exception refuses;
    only its type is named, because its text could quote the brief."""
    try:
        from . import legal_brief  # imported late: hooks load this module without third-party packages
        bad = [r for r in legal_brief.blockers(root, path) if r.status in (CheckStatus.FAILED, CheckStatus.ERROR)]
        rows = legal_brief.terms(path)
    except Exception as exc:  # fail closed
        return _fail("approval.legal-brief", f"the brief cannot be checked ({type(exc).__name__}); nothing written",
                     path)
    if bad:
        ids = ", ".join(dict.fromkeys(r.check_id for r in bad))
        return _fail("approval.legal-brief", f"checks of the brief stop the approval: {ids}; nothing written",
                     path) + bad
    replaced = sum(1 for t in rows if t.decision == "replace")
    return [CheckResult("approval.legal-brief", CheckStatus.PASSED,  # an empty decision (internal) means keep
                        f"confidential terms: {len(rows) - replaced} kept, {replaced} replaced", path.as_posix())]


def _release_plan_rows(root: Path, path: Path) -> tuple[list[CheckResult], str]:
    """The `approval.release-plan` row and the digest to store; a `failed` first row refuses.

    The checks run here whatever the gate report says, and the row names every result and decision with the person
    who gave it: this click confirms them. Any exception refuses."""
    try:
        from . import release_checks, release_plan  # imported late, as above
        rows = release_checks.check_plan(root, path)
        bad = [r for r in rows if r.status in (CheckStatus.FAILED, CheckStatus.ERROR)]
        confirmed = [] if bad else release_checks.decisions(release_plan.parse(path))
        digest = "" if bad else release_checks.digest(path)
    except Exception as exc:  # fail closed
        return _fail("approval.release-plan", f"the plan cannot be checked ({type(exc).__name__}); nothing written",
                     path), ""
    if bad:
        ids = ", ".join(dict.fromkeys(r.check_id for r in bad))
        return _fail("approval.release-plan", f"checks of the release stop the approval: {ids}; nothing written",
                     path) + bad, ""
    warnings = [r for r in rows if r.status is CheckStatus.UNVERIFIED]
    text = "confirmed: " + "; ".join(confirmed)
    if warnings:  # in this row, because `unverified` rows would read as a gate that was not run
        text += ". Not checked or to know: " + "; ".join(f"{r.check_id}: {r.message}" for r in warnings)
    return [CheckResult("approval.release-plan", CheckStatus.PASSED, text, path.as_posix())], digest


def _approve(path, approver, note, now, log_path, root, extra, signal) -> list[CheckResult]:
    try:
        raw_bytes = path.read_bytes()  # read once: everything below is judged and written from these bytes
        raw = raw_bytes.decode("utf-8")
    except (OSError, UnicodeDecodeError) as exc:
        return [CheckResult("approval.read", CheckStatus.ERROR, f"cannot read artifact: {exc}", path.as_posix())]
    read_sha = hashlib.sha256(raw_bytes).hexdigest()
    parsed = parse_text(raw, path)
    if not isinstance(parsed, Artifact):
        return [parsed]
    if parsed.meta.get("artifact") == "diagram-sketch":
        return _fail("approval.sketch", "a sketch cannot be approved; turn it into a sourced diagram first", path)
    if parsed.meta.get("artifact") == "flags":
        return _fail("approval.flags-register",
                     "the flag register is not approved; its decisions are the human's word", path)
    if parsed.meta.get("artifact") == "legal-case":
        return _fail("approval.legal-case", "the legal case is a working file; approve the brief instead", path)
    if parsed.meta.get("artifact") == "diagram":
        from .diagram_spec import _capped, sketch_sourced_rows  # imported late, like gates.py
        rows = sketch_sourced_rows(parsed)
        if rows:
            return _fail("approval.sketch-source", f"{len(rows)} row(s) still have a SKETCH source: {_capped(rows)}; "
                         "replace them with a source, ASSUMPTION or EDIT-NNN before approving", path)
    if parsed.meta.get("status") == "approved":
        return _fail("approval.status", "artifact is already approved; nothing to do", path)
    if not approver.strip():
        return _fail("approval.approver", "approver name is required", path)
    new_version = bump_minor(parsed.meta.get("version"))
    if new_version is None:
        return _fail("approval.version", "version must look like MAJOR.MINOR (e.g. 0.3)", path)
    verified_by = f"{approver.strip()}/{now.date().isoformat()}"

    simulated = Artifact(path, {**parsed.meta, "status": "approved", "verified_by": verified_by,
                                           "version": new_version},
                         parsed.body, parsed.sections, parsed.duplicate_sections)
    problems = [r for r in validate_metadata(simulated)
                if r.status in (CheckStatus.FAILED, CheckStatus.ERROR)]
    if problems:
        return problems

    rel, outside = _rel(path, root)
    where = {"path": rel, **({"outside_root": True} if outside else {})}

    def changed_since_read() -> bool:
        try:
            return hashlib.sha256(path.read_bytes()).hexdigest() != read_sha
        except OSError:
            return True

    from .estimate_approval import approval_refusals, is_digest_type  # imported late, like gates.py
    gets_digest = is_digest_type(parsed)
    refusals = approval_refusals(parsed, root, outside)
    if gets_digest and changed_since_read():  # the checks read the file again: they may have judged other bytes
        return [CheckResult("approval.changed", CheckStatus.ERROR,
                            "file changed during approval; nothing written, run the approval again",
                            path.as_posix())]
    if refusals:
        return refusals

    flags_row = None if outside else _flags_row(root, path)
    if flags_row is not None:
        if flags_row.status is CheckStatus.FAILED:
            return [flags_row]
        extra.append(flags_row)

    if parsed.meta.get("artifact") == "legal-brief":
        brief_rows = _legal_brief_rows(root, path)
        if brief_rows[0].status is CheckStatus.FAILED:
            return brief_rows
        extra += brief_rows

    release_digest = ""
    if parsed.meta.get("artifact") == "release-plan":
        release_rows, release_digest = _release_plan_rows(root, path)
        if release_rows[0].status is CheckStatus.FAILED:
            return release_rows
        extra += release_rows

    pending: list[tuple[str, dict]] = []
    state, text, critical = _gate_state(root, rel, outside, raw_bytes)
    if state == "critical":
        signal("approval-blocked-critical", {**where, "open_critical": critical})
        return [CheckResult("approval.gate-critical", CheckStatus.FAILED,
                            f"the current gate report has {text}; address them "
                            f"and re-run /zavisha:gate before approving. File left untouched", path.as_posix())]
    if state == "missing":
        extra.append(CheckResult("approval.gate-missing", CheckStatus.UNVERIFIED,
                                 f"no current gate report: {text}; approving without a verified gate",
                                 path.as_posix()))
        pending.append(("approval-no-gate", {**where, "reason": text}))
    elif state == "no-verdict":
        extra.append(CheckResult("approval.gate-missing", CheckStatus.UNVERIFIED,
                                 f"no current gate verdict: {text}", path.as_posix()))
        pending.append(("approval-no-gate", {**where, "reason": text}))
    elif state == "findings":
        extra.append(CheckResult("approval.gate-findings", CheckStatus.UNVERIFIED, text, path.as_posix()))
    else:
        extra.append(CheckResult("approval.gate", CheckStatus.PASSED, text, path.as_posix()))
    line_count = len(raw.splitlines())
    try:
        age = now.timestamp() - path.stat().st_mtime
    except (OSError, OverflowError, ValueError):
        age = None
    if age is not None and abs(age) <= FAST_SECONDS and line_count > FAST_MIN_LINES:
        extra.append(CheckResult("approval.fast", CheckStatus.UNVERIFIED,
                                 f"{line_count} lines were last changed {max(int(age), 0)} s before approval; "
                                 f"make sure you actually read them", path.as_posix()))
        pending.append(("approval-fast", {**where, "lines": line_count,
                                          "seconds_since_change": max(int(age), 0)}))
    changed_lines = _changed_lines(root, rel) if not outside else None

    nl = "\r\n" if "\r\n" in raw else "\n"
    edited = _edit_frontmatter(raw, "status: approved", f"version: {_quote(new_version)}",
                               f"verified_by: {_quote(verified_by)}", nl)
    if edited is None:
        return [CheckResult("approval.write", CheckStatus.ERROR, "cannot locate frontmatter to edit", path.as_posix())]
    digest = None
    if gets_digest:
        from .estimate_digest import content_digest, set_meta
        try:
            digest = content_digest(parsed)
            edited = set_meta(edited, "digest", _quote(digest))
        except (ValueError, RecursionError) as exc:  # text that is not valid Unicode, or YAML that contains itself
            return [CheckResult("approval.edit", CheckStatus.ERROR,
                                f"cannot compute the digest ({type(exc).__name__}); file left untouched",
                                path.as_posix())]

    if parsed.meta.get("artifact") == "legal-brief":
        from . import legal_brief  # imported late, as above
        stamped = parse_text(edited, path)
        if isinstance(stamped, Artifact):
            line = f"approved_body: {legal_brief.body_hash(stamped)}"
            edited = (re.sub(r"(?m)^approved_body:[^\r\n]*", line, edited, count=1) if "approved_body" in stamped.meta
                      else edited.replace(f"status: approved{nl}", f"status: approved{nl}{line}{nl}", 1))
    if release_digest:
        line = f"approved_body: {_quote(release_digest)}"
        edited = (re.sub(r"(?m)^approved_body:[^\r\n]*", line, edited, count=1) if "approved_body" in parsed.meta
                  else edited.replace(f"status: approved{nl}", f"status: approved{nl}{line}{nl}", 1))

    check = parse_text(edited, path)
    if (not isinstance(check, Artifact) or check.meta.get("status") != "approved"
            or str(check.meta.get("version")) != new_version
            or check.meta.get("verified_by") != verified_by
            or (release_digest and check.meta.get("approved_body") != release_digest)
            or (digest is not None and (check.meta.get("digest") != digest or content_digest(check) != digest))):
        return [CheckResult("approval.edit", CheckStatus.ERROR,
                            "textual frontmatter edit did not produce the expected metadata "
                            "(multi-line values or duplicate keys?); file left untouched", path.as_posix())]

    project_root = root
    legacy_columns = False

    if changed_since_read():
        return [CheckResult("approval.changed", CheckStatus.ERROR,
                            "file changed during approval; nothing written, run the approval again",
                            path.as_posix())]

    try:
        log_path.parent.mkdir(parents=True, exist_ok=True)
        if log_path.exists():
            log_raw = log_path.read_bytes().decode("utf-8")
            log_nl = "\r\n" if "\r\n" in log_raw else "\n"
            legacy_columns = any(line.strip() == LEGACY_LOG_HEADER for line in log_raw.splitlines())
            if log_raw and not log_raw.endswith("\n"):
                log_raw += log_nl
        else:
            log_nl = "\n"
            log_raw = log_nl.join([LOG_TITLE, "", LOG_HEADER, LOG_SEPARATOR, ""])
        base = f"| {now.date().isoformat()} | approve | {_cell(rel)} | {_cell(approver.strip())} |"
        if legacy_columns:
            row = f"{base} {_cell(note)} |"
        else:
            row = f"{base} {git_short_sha(project_root)} | {_cell(note)} |"
        log_path.write_bytes((log_raw + row + log_nl).encode("utf-8"))
    except (OSError, UnicodeDecodeError) as exc:
        return [CheckResult("approval.log", CheckStatus.ERROR, f"cannot write log: {exc}; artifact untouched", log_path.as_posix())]
    if changed_since_read():
        return [CheckResult("approval.changed", CheckStatus.ERROR,
                            f"file changed during approval; artifact not written, but a log row for this "
                            f"approval WAS already appended to {log_path} and must be removed by hand",
                            path.as_posix())]
    try:
        path.write_bytes(edited.encode("utf-8"))
    except OSError as exc:
        return [CheckResult("approval.write", CheckStatus.ERROR,
                            f"cannot write artifact: {exc}; a log row for this approval WAS already "
                            f"appended to {log_path} and must be removed by hand", path.as_posix())]

    for kind, data in pending:  # signals describe an approval only once it happened
        signal(kind, data)
    signal("approval", {**where, "changed_lines": changed_lines})
    return [CheckResult("approval.approve", CheckStatus.PASSED,
                        f"approved by {approver.strip()}; version {new_version}", path.as_posix())]
