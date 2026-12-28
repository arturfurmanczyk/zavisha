"""Code review stage: run the third-party Claude Code plugin cc-review in no-fix mode.

cc-review (https://github.com/rhuss/cc-review, pinned in docs/research/2026-12-plan04-dependencies.md) is a
Claude Code plugin, not a standalone CLI, so it is driven headlessly through `claude -p "/cc-review:review ..."`.
Zavisha never installs it: when something is missing the stage is `skipped` with the command for the human.
The review never edits the code (`--no-fix`, only read-only git/gh/jq tools and one file-write rule,
`Edit(//<absolute path>)`, limited to the report file in a temporary directory, no permission bypass); its
Markdown report is parsed into `CodeFinding`s. Claude Code matches file-write permissions only through `Edit`
rules, and an absolute path only in the `//` form (`C:/t/r.md` -> `//c/t/r.md`); a `Write(...)` rule never
matches. cc-review's own helper scripts need free-form shell blocks, which this read-only list does not
allow, so the review runs inside the model, as in cc-review's own CI. A non-zero exit, a timeout, a missing or unreadable report are
`unverified`, never "zero findings".

Severity mapping (cc-review label, case-insensitive -> Zavisha severity):
    blocker, critical, high -> critical    important, medium, major -> major    low, minor, notable, info, nit -> minor
Any other label makes the whole report unparseable (`unverified`).

The report format cc-review documents (core/commands/review.md, Step 7) is read first; see
parse_structured and tests/fixtures/cc-review/review-findings-quick.md (a real report on synthetic code):
    ## Summary  (table: | Severity | Found | Fixed | Remaining |, with a **Total** row)
    ### FINDING-N
    - **Severity:** Critical|Important|Minor|Notable
    - **File:** path/to/file:start-end
    - **Resolution:** pending|fixed (round N)|...
    - **Calibrated Severity:** <severity> (original -> calibrated)      (optional, wins over Severity)
    **What is wrong:**
    <first line becomes the message>
Blocks under "## Removed Findings" and headings marked "(removed ...)" are false positives and are skipped.

Older loose format, still read when there is no FINDING block:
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
# R16: read-only tools; the only write permission is the exact report path (added per run as an Edit rule). yq is a
# detected prerequisite of cc-review, not a tool the headless run is given.
BASE_TOOLS = ("Read", "Grep", "Glob", "Bash(git diff:*)", "Bash(git log:*)", "Bash(git show:*)",
              "Bash(git status:*)", "Bash(git rev-parse:*)", "Bash(git ls-files:*)", "Bash(git blame:*)",
              "Bash(gh pr view:*)", "Bash(gh pr diff:*)", "Bash(jq:*)")
SCOPE = "chosen by cc-review"
REQUIRED_TOOLS = ("bash", "jq", "yq", "gh")
SEVERITY_MAP = {"blocker": "critical", "critical": "critical", "high": "critical",
                "important": "major", "medium": "major", "major": "major",
                "low": "minor", "minor": "minor", "notable": "minor", "info": "minor", "nit": "minor"}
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


_FINDING_HEAD = re.compile(r"^###\s+FINDING-\d+\b(?P<rest>.*)$")
_FIELD = re.compile(r"^-\s+\*\*(?P<key>[^*]+?):\*\*\s*(?P<value>.*)$")
_WHAT = re.compile(r"^\*\*What is wrong:?\*\*:?\s*(?P<inline>.*)$", re.IGNORECASE)
_SUMMARY_ROW = re.compile(r"^\|\s*(?P<label>\*{0,2}[A-Za-z]+\*{0,2})\s*\|\s*\*{0,2}(?P<found>\d+)\*{0,2}\s*\|")


def _summary_found(text: str) -> dict[str, int]:
    """Found counts per severity label (lower case, 'total' included) from the Summary table, if any."""
    counts: dict[str, int] = {}
    section = ""
    for raw in text.splitlines():
        line = raw.strip()
        if line.startswith("## "):
            section = line[3:].strip().lower()
            continue
        if section == "summary":
            match = _SUMMARY_ROW.match(line)
            if match:
                counts[match.group("label").strip("*").lower()] = int(match.group("found"))
    return counts


_SEVERITY_RANK = {"minor": 0, "major": 1, "critical": 2}
_ANY_FINDING_HEAD = re.compile(r"^#{1,6}\s*finding\b", re.IGNORECASE)
_SEVERITY_LINE = re.compile(r"^-\s+\*\*\s*(calibrated\s+)?severity\s*:", re.IGNORECASE)
_BRACKET_HEAD = re.compile(r"^#{1,6}\s*\[[A-Za-z]+\]")


def _label(value: str) -> str:
    """First word of a field value without Markdown emphasis or code marks, lower case."""
    words = value.split()
    return words[0].strip("*`_").lower() if words else ""


def parse_structured(text: str) -> list[CodeFinding] | CheckResult:
    """Findings of the report format cc-review documents (### FINDING-N blocks); see the module docstring.

    Fail closed, because a doubtful report must never become a confident list or zero findings:
    - fields are read only from the field list at the top of a block, first occurrence wins;
    - a block without a known severity, or (except Notable) without a file or a "What is wrong" line, is
      `unverified`;
    - Zavisha always runs `--no-fix`, so a block resolved as fixed, or a Fixed count above 0, is `unverified`;
    - the Summary counts must match the blocks: the Critical + Important + Minor rows against the
      non-Notable blocks, and the Total row against all blocks;
    - zero findings need a Summary Total of 0 and no finding-like line anywhere in the text;
    - a calibrated severity never lowers a finding: the more severe of the two is kept and the message says
      what cc-review calibrated."""
    blocks: list[dict] = []
    current: dict | None = None
    section = ""
    expect_what = False
    for raw in text.splitlines():
        line = raw.strip()
        if line.startswith("## "):
            section, current, expect_what = line[3:].strip().lower(), None, False
            continue
        head = _FINDING_HEAD.match(line)
        if not head and not section.startswith("removed") and (_ANY_FINDING_HEAD.match(line) or
                                                               _BRACKET_HEAD.match(line)):
            return _unverified(f"cc-review report has a finding heading outside the documented format: {line[:80]!r}")
        if head:
            removed = section.startswith("removed") or "removed" in head.group("rest").lower()
            current = None if removed else {"fields": {}, "what": None, "in_fields": True}
            if current is not None:
                blocks.append(current)
            expect_what = False
            continue
        if current is None:
            continue
        field = _FIELD.match(line)
        if field and current["in_fields"]:
            current["fields"].setdefault(field.group("key").strip().lower(), field.group("value").strip())
            continue
        if line and not field:
            current["in_fields"] = False  # the field list ends at the first other line
        what = _WHAT.match(line)
        if what:
            inline = what.group("inline").strip()
            if inline:
                current["what"] = inline
            expect_what = not inline
            continue
        if expect_what and line and not line.startswith("```"):
            if not (line.startswith("**") and line.endswith(":**")):  # the next part's label: no message
                current["what"] = line
            expect_what = False
    summary = _summary_found(text)
    if summary.get("fixed", 0):
        return _unverified("cc-review report says findings were fixed, but the review runs with --no-fix")
    findings: list[CodeFinding] = []
    counted = 0
    for item in blocks:
        fields = item["fields"]
        original = _label(fields.get("severity", ""))
        calibrated = _label(fields.get("calibrated severity", ""))
        if not original:
            return _unverified("cc-review report has a finding without a severity")
        for word in (original, calibrated):
            if word and word not in SEVERITY_MAP:
                return _unverified(f"cc-review report has an unknown severity {word!r}")
        severity = SEVERITY_MAP[original]
        note = ""
        if calibrated and calibrated != original:
            if _SEVERITY_RANK[SEVERITY_MAP[calibrated]] > _SEVERITY_RANK[severity]:
                severity = SEVERITY_MAP[calibrated]
            note = f" (cc-review calibrated {original} -> {calibrated})"
        notable = original == "notable"
        if not notable:
            counted += 1
        if fields.get("resolution", "").lower().startswith("fixed"):
            return _unverified("cc-review report has a finding resolved as fixed, but the review runs with --no-fix")
        location = fields.get("file", "")
        if not location and not notable:
            return _unverified("cc-review report has a finding without a file")
        message = item["what"] or (fields.get("category", "") if notable else "")
        if not message:
            return _unverified("cc-review report has a finding without a 'What is wrong' message")
        file, lineno = _split_location(location) if location else ("", None)
        findings.append(CodeFinding(severity, file, lineno, message + note))  # type: ignore[arg-type]
    expected = [summary[k] for k in ("critical", "important", "minor") if k in summary]
    if expected and sum(expected) != counted:
        return _unverified(f"cc-review report lists {sum(expected)} findings in its summary but has {counted} "
                           "finding blocks")
    if "total" in summary and summary["total"] != len(blocks):
        return _unverified(f"cc-review report has a Summary total of {summary['total']} but {len(blocks)} "
                           "finding blocks")
    if not blocks:
        lines, section = [], ""
        for raw in text.splitlines():  # removed (false-positive) findings do not count
            line = raw.strip()
            if line.startswith("## "):
                section = line[3:].strip().lower()
            elif not section.startswith("removed"):
                lines.append(line)
        if any(_ANY_FINDING_HEAD.match(l) or _SEVERITY_LINE.match(l) or _BRACKET_HEAD.match(l) for l in lines):
            return _unverified("cc-review report has finding-like lines that are not in the documented format")
        if summary.get("total") == 0:
            return []
        return _unverified("cc-review report has no finding blocks and no Summary total of 0")
    return findings


def parse_report(text: str) -> list[CodeFinding] | CheckResult:
    """Findings of a cc-review Markdown report: the documented FINDING-N format when the report has a FINDING
    block or a Summary table, else the older loose format below.

    Candidate lines (a `[severity]` heading, or a table row whose first cell is a severity word) must all
    parse; one that does not (no ` - ` after the location, a row with another column count, an unknown
    severity) makes the whole report `unverified`. The zero marker counts only when there is no candidate
    line, and a report with neither findings nor the marker is `unverified`: never silently zero findings."""
    if any(_FINDING_HEAD.match(l.strip()) for l in text.splitlines()) or _summary_found(text):
        return parse_structured(text)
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


def permission_path(path: Path) -> str:
    """An absolute path in the form Claude Code permission rules match: `//c/dir/file` for `C:/dir/file`,
    `//tmp/file` for `/tmp/file`."""
    text = path.as_posix()
    drive = re.match(r"^([A-Za-z]):/(.*)$", text)
    if drive:
        return f"//{drive.group(1).lower()}/{drive.group(2)}"
    return "/" + text if text.startswith("/") else text


def allowed_tools(output: Path) -> list[str]:
    """R16 tools plus the one file-write rule: an `Edit` rule (it covers the Write tool) on the report only."""
    return [*BASE_TOOLS, f"Edit({permission_path(output)})"]


def build_command(exe: str, profile: str, output: Path) -> list[str]:
    """`claude -p` with default permission mode, the report directory added and only the R16 tools allowed."""
    return [exe, "-p", build_prompt(profile, output), "--permission-mode", "default",
            "--add-dir", output.parent.as_posix(), "--allowedTools", *allowed_tools(output)]


def _plugin_missing(listing: str, name: str = "cc-review") -> bool:
    """True unless plugin `name` appears as a whole token (not as part of another name or marketplace)."""
    return re.search(rf"(?<![\w@-]){re.escape(name)}(?![\w-])", listing, re.IGNORECASE) is None


def plugin_listing(root: Path, exe: str, run: Callable = run_bounded) -> str | CheckResult:
    """Output of `claude plugin list` (read-only), or an `unverified` result when it cannot be read."""
    try:
        listing = run([exe, "plugin", "list"], timeout=60, cwd=Path(root), text=True, encoding="utf-8",
                      capture_output=True)
    except subprocess.TimeoutExpired:
        return _unverified("`claude plugin list` timed out; cannot tell which plugins are installed")
    except OSError as exc:
        return _unverified(f"cannot run `claude plugin list`: {exc}")
    if listing.returncode != 0:
        return _unverified(f"`claude plugin list` exited with code {listing.returncode}")
    return (listing.stdout or "") + (listing.stderr or "")


def plugin_installed(listing: str, name: str) -> bool:
    """True when plugin `name` appears in a `claude plugin list` output."""
    return not _plugin_missing(listing, name)


def check_prerequisites(root: Path, which: Callable = shutil.which, run: Callable = run_bounded,
                        listing: Callable[[], str | CheckResult] | None = None) -> CheckResult | str:
    """The `claude` path when cc-review can be run, else a `skipped` (tool or plugin missing) or
    `unverified` (cannot tell) result. Detection order: claude, bash/jq/yq/gh, then `claude plugin list`
    (read-only; `listing` supplies it when the caller already has it). Install commands are only printed,
    never run."""
    exe = which("claude")
    if not exe:
        return _skipped(f"cc-review not installed: claude not found; {INSTALL_HINTS['claude']}")
    for tool in REQUIRED_TOOLS:
        if not which(tool):
            return _skipped(f"cc-review not installed: {tool} not found; {INSTALL_HINTS[tool]}. "
                            f"Plugin install: {PLUGIN_HINT}")
    text = listing() if listing is not None else plugin_listing(root, exe, run)
    if isinstance(text, CheckResult):
        return text
    if _plugin_missing(text):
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
    # outside the repository; resolved so a short 8.3 TEMP name becomes the long path permission rules match
    tmp = Path(tempfile.mkdtemp(prefix="zavisha-code-review-")).resolve()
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
