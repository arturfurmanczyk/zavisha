"""Skill attestation: a human records that one skill, as it is now, passed the release bar of an evaluation.

Human-only, like the approval script: the guard blocks agents from running the release script or this
module (no click route). The bar is the one `report.py` computed (per-skill `release_ready`); it is read
from report.json, never recomputed here. The skill digest is the rule the series records in series.json
(`suite.tree_digest`), so an attestation matches the series only while the skill is unchanged.

An attestation names the report by series id, report SHA-256 and the git commit evaluated; it never
stores a local path (that would hold the user's name).
"""
from __future__ import annotations

import hashlib
import json
import re
from datetime import datetime
from pathlib import Path

import yaml

from ..results import CheckResult, CheckStatus
from .cases import load_cases
from .suite import ATTESTATION_FILE, _atomic_write, tree_digest

VERSION_RE = re.compile(r"^\d+\.\d+\.\d+$")


class AttestationRefused(Exception):
    """attest refused: the skill is below the bar, changed since the series, or the input is unusable."""

    def __init__(self, result: CheckResult):
        super().__init__(result.message)
        self.result = result


def skill_digest(skill_dir: Path) -> str:
    """SHA-256 over the sorted relative paths and bytes of the skill's files: the digest `plan` records
    in series.json (evaluated.skills) and the report repeats in meta.evaluated."""
    digest = tree_digest(Path(skill_dir))
    if digest is None:
        raise FileNotFoundError(f"no skill folder at {skill_dir}")
    return digest


def attestation_path(plugins_root: Path, plugin: str, skill: str) -> Path:
    return Path(plugins_root) / plugin / "evals" / skill / ATTESTATION_FILE


def _refuse(plugin: str, skill: str, message: str) -> AttestationRefused:
    return AttestationRefused(CheckResult(f"attest.{plugin}.{skill}", CheckStatus.FAILED, message))


def attest(plugins_root: Path, plugin: str, skill: str, report_json: Path, version: str, decided_by: str,
           now: datetime) -> Path:
    """Write plugins/<plugin>/evals/<skill>/attestation.yml, or raise AttestationRefused (status failed)
    when the skill is not release ready in the report or its digest differs from the one the report's
    series recorded. A report of a forked series is valid when the digests match."""
    root = Path(plugins_root)
    name = f"{plugin}/{skill}"
    if not VERSION_RE.match(version or ""):
        raise _refuse(plugin, skill, f"version {version!r} must be MAJOR.MINOR.PATCH, for example 1.0.0")
    if not (decided_by or "").strip():
        raise _refuse(plugin, skill, "--by must name the person who decides")
    skill_dir = root / plugin / "skills" / skill
    if not (skill_dir / "SKILL.md").is_file():
        raise _refuse(plugin, skill, f"no skill {name} under the plugins folder")
    report_json = Path(report_json)
    try:
        raw = report_json.read_bytes()
        report = json.loads(raw.decode("utf-8"))
        per_skill = report["per_skill"]
        meta = report["meta"]
    except (OSError, UnicodeDecodeError, ValueError, KeyError, TypeError) as exc:
        raise _refuse(plugin, skill, f"cannot read the report {report_json.name}: {type(exc).__name__}") from None
    stats = per_skill.get(name) if isinstance(per_skill, dict) else None
    if not isinstance(stats, dict):
        raise _refuse(plugin, skill, f"{name} is not in the report of series {meta.get('series')}")
    if stats.get("release_ready") is not True:
        failed = [c for c, ok in (stats.get("release_conditions") or {}).items() if not ok]
        raise _refuse(plugin, skill, f"{name} is below the release bar in series {meta.get('series')}"
                      + (f" (not met: {', '.join(failed)})" if failed else ""))
    evaluated = meta.get("evaluated") if isinstance(meta.get("evaluated"), dict) else {}
    recorded = (evaluated.get("skills") or {}).get(name)
    if not recorded:
        raise _refuse(plugin, skill, f"series {meta.get('series')} recorded no skill digest for {name}, so the "
                      "evaluated version cannot be proven")
    current = skill_digest(skill_dir)
    if current != recorded:
        raise _refuse(plugin, skill, f"{name} changed since the series {meta.get('series')} evaluated it "
                      f"(recorded {recorded[:12]}, now {current[:12]}); a new series is needed")
    data = {
        "skill": skill,
        "plugin": plugin,
        "version": version,
        "skill_sha256": current,
        "report": {"series": meta.get("series"), "sha256": hashlib.sha256(raw).hexdigest(),
                   "git_commit": evaluated.get("git_commit")},
        "pass_with": stats.get("pass_with"),
        "pass_without": stats.get("pass_without"),
        "critical_failures": stats.get("critical_failures"),
        "decided_by": decided_by.strip(),
        "decided_at": now.isoformat(timespec="seconds"),
    }
    path = attestation_path(root, plugin, skill)
    _atomic_write(path, yaml.safe_dump(data, sort_keys=False, allow_unicode=True))
    return path


def _attestations(root: Path) -> list[tuple[str, str, Path]]:
    return [(p.parents[2].name, p.parent.name, p) for p in sorted(root.glob(f"*/evals/*/{ATTESTATION_FILE}"))]


def stale(plugins_root: Path) -> list[CheckResult]:
    """One row per attestation: passed when its skill digest matches the skill folder now, unverified when
    the skill changed since (or the attestation is unreadable, or the skill is gone)."""
    root = Path(plugins_root)
    out: list[CheckResult] = []
    for plugin, skill, path in _attestations(root):
        cid, loc = f"attestation.{plugin}.{skill}", path.relative_to(root).as_posix()
        try:
            data = yaml.safe_load(path.read_text(encoding="utf-8"))
        except (OSError, UnicodeDecodeError, yaml.YAMLError):
            data = None
        recorded = data.get("skill_sha256") if isinstance(data, dict) else None
        if not isinstance(recorded, str):
            out.append(CheckResult(cid, CheckStatus.UNVERIFIED, "attestation unreadable or without skill_sha256", loc))
            continue
        current = tree_digest(root / plugin / "skills" / skill)
        version = data.get("version")
        if current == recorded:
            out.append(CheckResult(cid, CheckStatus.PASSED, f"current (version {version})", loc))
        else:
            out.append(CheckResult(cid, CheckStatus.UNVERIFIED, f"skill changed since the attestation for version "
                                   f"{version}; it needs a new series and a new attestation", loc))
    return out


def plugin_release_status(plugins_root: Path) -> dict[str, dict]:
    """Per plugin with eval cases: the skills with (reviewed) cases and which of them have a current, stale or
    no attestation. A plugin gets 1.0.0 only when every skill with cases has a current attestation."""
    root = Path(plugins_root)
    rows = {(r.check_id.split(".")[1], r.check_id.split(".", 2)[2]): r.status for r in stale(root)}
    out: dict[str, dict] = {}
    for evals in sorted(root.glob("*/evals")):
        plugin = evals.parent.name
        with_cases = sorted(d.name for d in evals.iterdir()
                            if d.is_dir() and any(not c.draft for c in load_cases(d)))
        if not with_cases:
            continue
        current = [s for s in with_cases if rows.get((plugin, s)) == CheckStatus.PASSED]
        stale_ = [s for s in with_cases if rows.get((plugin, s)) == CheckStatus.UNVERIFIED]
        missing = [s for s in with_cases if (plugin, s) not in rows]
        out[plugin] = {"skills_with_cases": with_cases, "current": current, "stale": stale_, "missing": missing,
                       "ready_for_1_0_0": len(current) == len(with_cases)}
    return out
