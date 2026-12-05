"""Code review stage: run the third-party Claude Code plugin cc-review in no-fix mode.

cc-review (https://github.com/rhuss/cc-review, pinned in docs/research/2026-12-plan04-dependencies.md) is a
Claude Code plugin, not a standalone CLI, so it is driven headlessly through `claude -p "/cc-review:review ..."`.
Zavisha never installs it: when something is missing the stage is `skipped` with the command for the human.
The review never edits the code (`--no-fix`, no `Edit`, no bare `Write`, only read-only git/gh/jq tools and a
`Write` limited to the one report file in a temporary directory, no permission bypass); its Markdown
report is parsed into `CodeFinding`s. A non-zero exit, a timeout, a missing or unreadable report are
`unverified`, never "zero findings".

Severity mapping (cc-review label, case-insensitive -> Zavisha severity):
    blocker, critical, high -> critical        medium, major -> major        low, minor, info, nit -> minor
Any other label makes the whole report unparseable (`unverified`).

Report format read here (synthetic, based on the cc-review Markdown report; see parse_report):
    ### [HIGH] src/app.py:42 - SQL built from user input        (heading form)
    optional description lines
    | high | src/app.py:42 | SQL built from user input |         (table form)
    No findings.                                                  (explicit zero marker)
"""
from __future__ import annotations

import hashlib
import json
import re
import shutil
import subprocess
import tempfile
from dataclasses import asdict, dataclass
from datetime import datetime
from pathlib import Path
from typing import Callable, Literal

from .chain import _atomic_write
from .results import CheckResult, CheckStatus
from .spec_engine import run_bounded

PROFILES = ("quick", "thorough")
CHECK_ID = "code.review"
GATE = "code"
CC_REVIEW_SOURCE = "https://github.com/rhuss/cc-review"
MARKETPLACE = "cc-review-plugin-development"
REPORT_NAME = "review-findings.md"
# R16: read-only tools; the only write permission is the exact report path (added per run). yq is a
# detected prerequisite of cc-review, not a tool the headless run is given.
BASE_TOOLS = ("Read", "Grep", "Glob", "Bash(git diff:*)", "Bash(git log:*)", "Bash(git show:*)",
              "Bash(git status:*)", "Bash(git rev-parse:*)", "Bash(git ls-files:*)", "Bash(git blame:*)",
              "Bash(gh pr view:*)", "Bash(gh pr diff:*)", "Bash(jq:*)")
SCOPE = "chosen by cc-review"
REQUIRED_TOOLS = ("bash", "jq", "yq", "gh")
SEVERITY_MAP = {"blocker": "critical", "critical": "critical", "high": "critical",
                "medium": "major", "major": "major",
                "low": "minor", "minor": "minor", "info": "minor", "nit": "minor"}
INSTALL_HINTS = {
    "claude": "install Claude Code (https://claude.com/claude-code)",
    "bash": "install Git Bash (https://git-scm.com/downloads) and put bash on PATH",
    "jq": "install jq 1.6+ (for example `winget install jqlang.jq` or `brew install jq`)",
    "yq": "install mikefarah yq 4.18+ (for example `winget install MikeFarah.yq` or `brew install yq`)",
    "gh": "install and authenticate the GitHub CLI (`gh auth login`)",
}
PLUGIN_HINT = (f"git clone {CC_REVIEW_SOURCE} <path>; claude plugin marketplace add <path>; "
               f"claude plugin install cc-review@{MARKETPLACE}; it also needs jq and yq: "
               + INSTALL_HINTS["jq"] + "; " + INSTALL_HINTS["yq"])


@dataclass
class CodeFinding:
    severity: Literal["critical", "major", "minor"]
    file: str
    line: int | None
    message: str


def _result(status: CheckStatus, message: str) -> CheckResult:
    return CheckResult(CHECK_ID, status, message)


def _skipped(message: str) -> CheckResult:
    return _result(CheckStatus.SKIPPED, message)


def _unverified(message: str) -> CheckResult:
    return _result(CheckStatus.UNVERIFIED, message)


# --- parsing ---------------------------------------------------------------------------------------

_HEADING = re.compile(r"^#{2,6}\s*\[(?P<sev>[A-Za-z]+)\]\s*(?P<loc>\S+?)(?:\s+[-\u2013\u2014:]\s*(?P<msg>.*))?\s*$")
_HEADING_CANDIDATE = re.compile(r"^#{2,6}\s*\[(?P<sev>[A-Za-z]+)\]")
_ROW = re.compile(r"^\|\s*(?P<sev>[A-Za-z]+)\s*\|\s*(?P<loc>[^|]+?)\s*\|\s*(?P<msg>[^|]+?)\s*\|\s*$")
_ROW_CANDIDATE = re.compile(r"^\|\s*(?P<sev>[A-Za-z]+)\s*\|")
_LOC = re.compile(r"^`?(?P<file>.+?)(?::(?P<line>\d+)(?:-\d+)?)?`?$")
_ZERO = re.compile(r"^\W*(no (issues|findings)( found)?|0 findings|findings:\s*0)\W*$", re.IGNORECASE)


def _split_location(text: str) -> tuple[str, int | None]:
    match = _LOC.match(text.strip())
    if not match or not match.group("file"):
        return text.strip(), None
    line = match.group("line")
    return match.group("file"), int(line) if line else None


def parse_report(text: str) -> list[CodeFinding] | CheckResult:
    """Findings of a cc-review style Markdown report.

    Candidate lines (a `[severity]` heading, or a table row whose first cell is a severity word) must all
    parse; one that does not (no ` - ` after the location, a row with another column count, an unknown
    severity) makes the whole report `unverified`. The zero marker counts only when there is no candidate
    line, and a report with neither findings nor the marker is `unverified`: never silently zero findings."""
    findings: list[CodeFinding] = []
    body_for: CodeFinding | None = None
    zero = False
    for raw in text.splitlines():
        line = raw.strip()
        heading_c, row_c = _HEADING_CANDIDATE.match(line), _ROW_CANDIDATE.match(line)
        if row_c and row_c.group("sev").lower() not in SEVERITY_MAP:
            row_c = None  # table header row or a non-severity first cell
        candidate = heading_c or row_c
        if candidate:
            label = candidate.group("sev").lower()
            severity = SEVERITY_MAP.get(label)
            if severity is None:
                return _unverified(f"cc-review report has an unknown severity {label!r}")
            match = _HEADING.match(line) if heading_c else _ROW.match(line)
            if match is None:
                return _unverified(f"cc-review report has a finding line that cannot be parsed: {line[:80]!r}")
            file, lineno = _split_location(match.group("loc"))
            message = (match.group("msg") or "").strip()
            finding = CodeFinding(severity, file, lineno, message)  # type: ignore[arg-type]
            findings.append(finding)
            body_for = finding if heading_c and not message else None
        elif _ZERO.match(line):
            zero = True
            body_for = None
        elif body_for is not None and line and not line.startswith("#"):
            body_for.message = line
            body_for = None
    if any(not f.message for f in findings):
        return _unverified("cc-review report has a finding without a message")
    if findings:
        return findings
    if zero:
        return []
    return _unverified("cc-review report has no recognisable findings and no 'no findings' marker")


# --- running ---------------------------------------------------------------------------------------

def _quoted(path: Path) -> str:
    text = path.as_posix()
    return f'"{text}"' if any(c.isspace() for c in text) else text


def build_prompt(profile: str, output: Path) -> str:
    return f"/cc-review:review --no-fix --profile {profile} --output {_quoted(output)}"


def allowed_tools(output: Path) -> list[str]:
    return [*BASE_TOOLS, f"Write({output.as_posix()})"]


def build_command(exe: str, profile: str, output: Path) -> list[str]:
    """`claude -p` with default permission mode, the report directory added and only the R16 tools allowed."""
    return [exe, "-p", build_prompt(profile, output), "--permission-mode", "default",
            "--add-dir", output.parent.as_posix(), "--allowedTools", *allowed_tools(output)]


def _plugin_missing(listing: str) -> bool:
    """True unless `cc-review` appears as a whole token (not as part of another name or marketplace)."""
    return re.search(r"(?<![\w@-])cc-review(?![\w-])", listing, re.IGNORECASE) is None


def check_prerequisites(root: Path, which: Callable = shutil.which, run: Callable = run_bounded) -> CheckResult | str:
    """The `claude` path when cc-review can be run, else a `skipped` (tool or plugin missing) or
    `unverified` (cannot tell) result. Detection order: claude, bash/jq/yq/gh, then `claude plugin list`
    (read-only). Install commands are only printed, never run."""
    exe = which("claude")
    if not exe:
        return _skipped(f"cc-review not installed: claude not found; {INSTALL_HINTS['claude']}")
    for tool in REQUIRED_TOOLS:
        if not which(tool):
            return _skipped(f"cc-review not installed: {tool} not found; {INSTALL_HINTS[tool]}. "
                            f"Plugin install: {PLUGIN_HINT}")
    try:
        listing = run([exe, "plugin", "list"], timeout=60, cwd=Path(root), text=True, encoding="utf-8",
                      capture_output=True)
    except subprocess.TimeoutExpired:
        return _unverified("`claude plugin list` timed out; cannot tell whether cc-review is installed")
    except OSError as exc:
        return _unverified(f"cannot run `claude plugin list`: {exc}")
    if listing.returncode != 0:
        return _unverified(f"`claude plugin list` exited with code {listing.returncode}")
    if _plugin_missing((listing.stdout or "") + (listing.stderr or "")):
        return _skipped(f"cc-review not installed: {PLUGIN_HINT}")
    return exe


def run_code_review(root: Path, base: str, profile: str = "quick", which: Callable = shutil.which,
                    run: Callable = run_bounded, timeout: int = 900,
                    check_tools: bool = True) -> list[CodeFinding] | CheckResult:
    """Run cc-review with `--no-fix` on the changes of `root` and return its findings, or a CheckResult
    (`skipped` when the tool chain is missing, `unverified` when the run gave no readable verdict).

    `base` is the ref the caller diffs against (it identifies the reviewed diff); cc-review picks the
    changes itself. `check_tools=False` when the caller already ran `check_prerequisites`."""
    if profile not in PROFILES:
        return _result(CheckStatus.ERROR, f"unknown profile {profile!r}; use one of {', '.join(PROFILES)}")
    exe = which("claude") if not check_tools else check_prerequisites(root, which, run)
    if isinstance(exe, CheckResult):
        return exe
    if not exe:
        return _skipped(f"cc-review not installed: claude not found; {INSTALL_HINTS['claude']}")
    root = Path(root)
    tmp = Path(tempfile.mkdtemp(prefix="zavisha-code-review-"))  # outside the repository
    try:
        output = tmp / REPORT_NAME
        try:
            done = run(build_command(exe, profile, output), timeout=timeout, cwd=root, text=True,
                       encoding="utf-8", capture_output=True)
        except subprocess.TimeoutExpired:
            return _unverified(f"cc-review timed out after {timeout}s")
        except OSError as exc:
            return _unverified(f"cannot run the 'claude' CLI: {exc}")
        if done.returncode != 0:
            return _unverified(f"cc-review exited with code {done.returncode}: {(done.stderr or '').strip()[:200]}")
        try:
            text = output.read_bytes().decode("utf-8")
        except (OSError, UnicodeDecodeError):
            return _unverified("cc-review wrote no readable report")
        return parse_report(text)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


# --- gate report -----------------------------------------------------------------------------------

def diff_sha(root: Path, base: str, run: Callable = run_bounded) -> str | CheckResult:
    """SHA-256 of `git diff <base>` (the reviewed changes); a failure is `unverified`."""
    if not base or base.startswith("-"):
        return _unverified(f"invalid base ref {base!r}")
    try:
        done = run(["git", "diff", "--no-color", base, "--"], timeout=120, cwd=Path(root), text=True,
                   encoding="utf-8", capture_output=True)
    except (subprocess.TimeoutExpired, OSError) as exc:
        return _unverified(f"cannot compute the diff against {base}: {type(exc).__name__}")
    if done.returncode != 0:
        return _unverified(f"git diff against {base} failed: {(done.stderr or '').strip()[:200]}")
    if not (done.stdout or "").strip():
        return _skipped(f"no changes against {base}; nothing to review")
    return hashlib.sha256((done.stdout or "").encode("utf-8")).hexdigest()


def findings_to_results(findings: list[CodeFinding]) -> list[CheckResult]:
    if not findings:
        return [_result(CheckStatus.PASSED, "no findings")]
    out = []
    for f in findings:
        status = CheckStatus.PASSED if f.severity == "minor" else CheckStatus.FAILED
        location = f.file + (f":{f.line}" if f.line else "")
        out.append(CheckResult(f"code.{f.severity}", status, f.message, location))
    return out


def record(root: Path, base: str, sha: str, findings: list[CodeFinding], now: datetime) -> Path:
    """Write the code findings (`"gate": "code"`) into `.zavisha/gates/code-review.json` for diff `sha`.

    A report for the same diff keeps its other findings; a report for another diff is replaced.
    A critical finding blocks until it is resolved (`open_critical`)."""
    root = Path(root).resolve()
    path = root / ".zavisha" / "gates" / "code-review.json"
    tagged = [asdict(f) | {"gate": GATE} for f in findings]
    old: dict = {}
    try:
        loaded = json.loads(path.read_bytes().decode("utf-8"))
        if isinstance(loaded, dict) and loaded.get("sha256") == sha and isinstance(loaded.get("findings"), list):
            old = loaded
    except (OSError, UnicodeDecodeError, ValueError):
        pass
    kept = [f for f in old.get("findings", []) if isinstance(f, dict) and f.get("gate") != GATE]
    all_findings = kept + tagged
    report = {
        "target": f"code review (diff sha against {base}; scope chosen by cc-review)", "scope": SCOPE,
        "path": None, "sha256": sha, "date": now.isoformat(),
        "results": [], "findings": all_findings, "b2_status": "not_run",
        "open_critical": sum(1 for f in all_findings if f.get("severity") == "critical"),
    }
    path.parent.mkdir(parents=True, exist_ok=True)
    _atomic_write(path, json.dumps(report, indent=2, ensure_ascii=False) + "\n")
    return path
