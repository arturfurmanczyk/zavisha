"""Human approval of artifacts: draft -> approved.

The frontmatter is edited textually (status, version, verified_by lines only) so
other keys, their order and comments survive. Line endings (LF or CRLF) are
preserved: the file is read and written as bytes and the dominant ending reused.
"""
from __future__ import annotations

import json
import re
import subprocess
from datetime import datetime
from pathlib import Path

from .artifact import Artifact, parse_artifact, parse_text, validate_metadata
from .results import CheckResult, CheckStatus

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


def approve(path: Path, approver: str, note: str, now: datetime, log_path: Path) -> list[CheckResult]:
    path = Path(path)
    log_path = Path(log_path)
    parsed = parse_artifact(path)
    if not isinstance(parsed, Artifact):
        return [parsed]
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

    raw = path.read_bytes().decode("utf-8")
    nl = "\r\n" if "\r\n" in raw else "\n"
    edited = _edit_frontmatter(raw, "status: approved", f"version: {_quote(new_version)}",
                               f"verified_by: {_quote(verified_by)}", nl)
    if edited is None:
        return [CheckResult("approval.write", CheckStatus.ERROR, "cannot locate frontmatter to edit", path.as_posix())]

    check = parse_text(edited, path)
    if (not isinstance(check, Artifact) or check.meta.get("status") != "approved"
            or str(check.meta.get("version")) != new_version
            or check.meta.get("verified_by") != verified_by):
        return [CheckResult("approval.edit", CheckStatus.ERROR,
                            "textual frontmatter edit did not produce the expected metadata "
                            "(multi-line values or duplicate keys?); file left untouched", path.as_posix())]

    try:
        rel = path.resolve().relative_to(log_path.resolve().parent.parent).as_posix()
    except ValueError:
        rel = path.as_posix()
    project_root = log_path.resolve().parent.parent
    legacy_columns = False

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
    try:
        path.write_bytes(edited.encode("utf-8"))
    except OSError as exc:
        return [CheckResult("approval.write", CheckStatus.ERROR,
                            f"cannot write artifact: {exc}; a log row for this approval WAS already "
                            f"appended to {log_path} and must be removed by hand", path.as_posix())]

    return [CheckResult("approval.approve", CheckStatus.PASSED,
                        f"approved by {approver.strip()}; version {new_version}", path.as_posix())]
