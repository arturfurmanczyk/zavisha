"""Gate B3: record a semantic artifact review into the gate report of the artifact.

B3 is the review done by the agent (`/analyst:artifact-review`): it never edits the artifact and its
findings join the gate report that `approval` reads. Findings of B3 carry `"gate": "b3"`; findings of B2
(no `gate` key), the B1 `results`, `path` and `b2_status` are never touched. A report is merged only
when its `sha256` matches the artifact now; any other report (or none) is replaced by a new one that
holds no B1 rows, so it never allows a clean approval, while a `critical` finding blocks anyway.
"""
from __future__ import annotations

import hashlib
import json
from dataclasses import asdict
from datetime import datetime
from pathlib import Path

from .chain import _atomic_write
from .judge import SEVERITIES, Finding, write_gate_report
from .results import CheckResult, CheckStatus
from .signals import record_gate_findings

GATE = "b3"


def load_findings(path: Path) -> list[Finding] | CheckResult:
    """Read `{"findings": [{severity, message, quote, location}]}`; any other shape is an `error`."""
    def bad(why: str) -> CheckResult:
        return CheckResult("b3.findings-file", CheckStatus.ERROR, why, Path(path).as_posix())

    try:
        data = json.loads(Path(path).read_bytes().decode("utf-8"))
    except (OSError, UnicodeDecodeError, ValueError) as exc:
        return bad(f"cannot read the findings file ({type(exc).__name__})")
    items = data.get("findings") if isinstance(data, dict) else None
    if not isinstance(items, list):
        return bad('expected a JSON object {"findings": [...]}')
    findings: list[Finding] = []
    for n, item in enumerate(items, 1):
        if not isinstance(item, dict) or set(item) != {"severity", "message", "quote", "location"}:
            return bad(f"finding {n}: expected exactly severity, message, quote and location")
        if item["severity"] not in SEVERITIES:
            return bad(f"finding {n}: severity must be one of {', '.join(SEVERITIES)}")
        if not all(isinstance(item[k], str) for k in ("message", "quote", "location")):
            return bad(f"finding {n}: message, quote and location must be strings")
        if not item["message"].strip() or not item["quote"].strip():
            return bad(f"finding {n}: message and quote must not be empty")
        findings.append(Finding(item["severity"], item["message"], item["quote"], item["location"]))
    return findings


def _read_report(report_path: Path, sha: str) -> dict | None:
    """The current report as a dict, or None when missing, unreadable, malformed or for other content."""
    try:
        report = json.loads(report_path.read_bytes().decode("utf-8"))
    except (OSError, UnicodeDecodeError, ValueError):
        return None
    if (not isinstance(report, dict) or report.get("sha256") != sha
            or not isinstance(report.get("findings"), list)):
        return None
    return report


def _tagged(findings: list[Finding]) -> list[dict]:
    return [asdict(f) | {"gate": GATE} for f in findings]


def record(root: Path, target: Path, findings: list[Finding], now: datetime) -> tuple[Path, list[CheckResult]]:
    """Merge `findings` into the gate report of `target`; returns the report path and the results.

    Raises ValueError when `target` is outside `root`."""
    root = Path(root).resolve()
    target = Path(target)
    target = (target if target.is_absolute() else root / target).resolve()
    try:
        rel = target.relative_to(root).as_posix()
    except ValueError:
        raise ValueError(f"target {target} is outside the project root {root}") from None
    raw = target.read_bytes()
    sha = hashlib.sha256(raw).hexdigest()
    report_path = root / ".zavisha" / "gates" / (rel.replace("/", "__") + ".json")
    report = _read_report(report_path, sha)
    results: list[CheckResult] = []
    if report is None:
        report_path = write_gate_report(root, target, [], findings, artifact_bytes=raw)
        report = json.loads(report_path.read_bytes().decode("utf-8"))
        report["findings"] = _tagged(findings)
        results.append(CheckResult(
            "b3.no-current-gate", CheckStatus.UNVERIFIED,
            "no gate report for the current version of the file; the B3 findings were saved in a new report "
            "without B1 rows. Run /zavisha:gate so the approval has a verdict", rel))
    else:
        kept = [f for f in report["findings"] if not (isinstance(f, dict) and f.get("gate") == GATE)]
        report["findings"] = kept + _tagged(findings)
    report["open_critical"] = sum(1 for f in report["findings"]
                                  if isinstance(f, dict) and f.get("severity") == "critical")
    _atomic_write(report_path, json.dumps(report, indent=2, ensure_ascii=False) + "\n")
    critical = sum(1 for f in findings if f.severity == "critical")
    try:
        record_gate_findings(root, rel, findings, now, sha256=sha)
    except (OSError, ValueError) as exc:
        results.append(CheckResult("b3.signals", CheckStatus.UNVERIFIED,
                                   f"the feedback signals could not be recorded ({type(exc).__name__})", rel))
    note = f"{len(findings)} B3 finding(s) recorded, {critical} critical"
    if critical:
        note += "; a critical finding blocks /zavisha:approve until it is resolved"
    results.append(CheckResult("b3.record", CheckStatus.PASSED, note, report_path.relative_to(root).as_posix()))
    return report_path, results
