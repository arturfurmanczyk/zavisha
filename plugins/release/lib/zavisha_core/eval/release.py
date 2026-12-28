"""Skill attestation: a human records that one skill, as it is now, passed the release bar of an evaluation.

Human-only, like the approval script: the guard blocks agents from running the attestation script
(skill_attest.py) or this module, and from writing an attestation.yml (no click route). The bar is the one
`report.py` computed (per-skill `release_ready`); it is read from report.json, never recomputed. The skill
digest is the rule the series records in series.json (`suite.tree_digest`), so an attestation matches the
series only while the skill is unchanged.

An attestation names the report by series id, report SHA-256 and the git commit evaluated; it never
stores a local path (that would hold the user's name).
"""
from __future__ import annotations

import hashlib
import json
import re
from datetime import datetime, timezone
from pathlib import Path

import yaml

from ..results import CheckResult, CheckStatus
from .cases import CaseError, load_cases
from .suite import ATTESTATION_FILE, _atomic_write, tree_digest

VERSION_RE = re.compile(r"^\d+\.\d+\.\d+$")
NAME_RE = re.compile(r"^[a-z0-9]+(-[a-z0-9]+)*$")


def plugin_version(plugins_root: Path, plugin: str) -> str | None:
    """The plugin's version from plugins/<plugin>/.claude-plugin/plugin.json (the release target), or None."""
    try:
        data = json.loads((Path(plugins_root) / plugin / ".claude-plugin" / "plugin.json").read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, ValueError):
        return None
    version = data.get("version") if isinstance(data, dict) else None
    return version if isinstance(version, str) and VERSION_RE.match(version) else None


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


def _read_report(report_json: Path) -> tuple[bytes, dict, dict]:
    """(raw bytes, per_skill, meta); ValueError when the file is not a report this module can read."""
    raw = report_json.read_bytes()
    report = json.loads(raw.decode("utf-8"))
    if not isinstance(report, dict) or not isinstance(report.get("per_skill"), dict) \
            or not isinstance(report.get("meta"), dict):
        raise ValueError("not a report.json")
    return raw, report["per_skill"], report["meta"]


def attest(plugins_root: Path, plugin: str, skill: str, report_json: Path, version: str, decided_by: str,
           now: datetime) -> Path:
    """Write plugins/<plugin>/evals/<skill>/attestation.yml, or raise AttestationRefused (status failed)
    when the skill is not release ready in the report, some of its cases never ran in the series (a partial
    series), or its digest differs from the one the report's series recorded. A report of a forked series is
    valid when the digests match. `decided_at` is stored in UTC (a naive `now` is taken as local time)."""
    root = Path(plugins_root)
    for label, value in (("--plugin", plugin), ("--skill", skill)):
        if not NAME_RE.match(value or ""):
            raise _refuse(str(plugin), str(skill), f"{label} {value!r} must be a lower-case name such as "
                          "domain-glossary (letters, digits, single hyphens)")
    name = f"{plugin}/{skill}"
    if not VERSION_RE.match(version or ""):
        raise _refuse(plugin, skill, f"version {version!r} must be MAJOR.MINOR.PATCH, for example 1.0.0")
    if not (decided_by or "").strip():
        raise _refuse(plugin, skill, "--by must name the person who decides")
    skill_dir = root / plugin / "skills" / skill
    if not (skill_dir / "SKILL.md").is_file():
        raise _refuse(plugin, skill, f"no skill {name} under the plugins folder {root.name}/ (expected "
                      f"{plugin}/skills/{skill}/SKILL.md); run from the repository root or give --plugins-root")
    report_json = Path(report_json)
    try:
        raw, per_skill, meta = _read_report(report_json)
    except (OSError, UnicodeDecodeError, ValueError) as exc:
        raise _refuse(plugin, skill, f"cannot read the report {report_json.name}: {type(exc).__name__}") from None
    series = meta.get("series")
    stats = per_skill.get(name)
    if not isinstance(stats, dict):
        raise _refuse(plugin, skill, f"{name} is not in the report of series {series}")
    conditions = stats.get("release_conditions")
    conditions = conditions if isinstance(conditions, dict) else {}
    if stats.get("release_ready") is not True:
        failed = [str(c) for c, ok in conditions.items() if not ok]
        raise _refuse(plugin, skill, f"{name} is below the release bar in series {series}"
                      + (f" (not met: {', '.join(failed)})" if failed else ""))
    uncovered = meta.get("uncovered_cases")
    if not isinstance(uncovered, list):
        raise _refuse(plugin, skill, f"cannot read the report {report_json.name}: no list of uncovered cases")
    partial = sorted(str(c) for c in uncovered if isinstance(c, str) and c.startswith(name + "/"))
    if partial or conditions.get("all_cases_run") is False:
        raise _refuse(plugin, skill, f"series {series} is partial for {name}: cases without any run: "
                      + (", ".join(partial) or "see all_cases_run"))
    evaluated = meta.get("evaluated") if isinstance(meta.get("evaluated"), dict) else {}
    skills = evaluated.get("skills") if isinstance(evaluated.get("skills"), dict) else {}
    recorded = skills.get(name)
    if not isinstance(recorded, str) or not recorded:
        raise _refuse(plugin, skill, f"series {series} recorded no skill digest for {name}, so the "
                      "evaluated version cannot be proven")
    current = skill_digest(skill_dir)
    if current != recorded:
        raise _refuse(plugin, skill, f"{name} changed since the series {series} evaluated it "
                      f"(recorded {recorded[:12]}, now {current[:12]}); a new series is needed")
    data = {
        "skill": skill,
        "plugin": plugin,
        "version": version,
        "skill_sha256": current,
        "report": {"series": series, "sha256": hashlib.sha256(raw).hexdigest(),
                   "git_commit": evaluated.get("git_commit")},
        "pass_with": stats.get("pass_with"),
        "pass_without": stats.get("pass_without"),
        "critical_failures": stats.get("critical_failures"),
        "decided_by": decided_by.strip(),
        "decided_at": now.astimezone(timezone.utc).isoformat(timespec="seconds"),
    }
    path = attestation_path(root, plugin, skill)
    if not path.resolve().is_relative_to(root.resolve()):
        raise _refuse(plugin, skill, "the attestation path falls outside the plugins folder")
    _atomic_write(path, yaml.safe_dump(data, sort_keys=False, allow_unicode=True))
    return path


def _attestations(root: Path) -> list[tuple[str, str, Path]]:
    return [(p.parents[2].name, p.parent.name, p) for p in sorted(root.glob(f"*/evals/*/{ATTESTATION_FILE}"))]


def _read_attestations(root: Path) -> list[tuple[str, str, str, str | None, bool]]:
    """(plugin, skill, location, version or None, current) per attestation; unreadable ones are not current."""
    out = []
    for plugin, skill, path in _attestations(root):
        loc = path.relative_to(root).as_posix()
        try:
            data = yaml.safe_load(path.read_text(encoding="utf-8"))
        except (OSError, UnicodeDecodeError, yaml.YAMLError):
            data = None
        recorded = data.get("skill_sha256") if isinstance(data, dict) else None
        if not isinstance(recorded, str):
            out.append((plugin, skill, loc, None, False))
            continue
        version = data.get("version")
        current = tree_digest(root / plugin / "skills" / skill) == recorded
        out.append((plugin, skill, loc, str(version) if version is not None else None, current))
    return out


def stale(plugins_root: Path) -> list[CheckResult]:
    """One row per attestation: passed when its skill digest matches the skill folder now, unverified when
    the skill changed since (or the attestation is unreadable, or the skill is gone)."""
    out: list[CheckResult] = []
    for plugin, skill, loc, version, current in _read_attestations(Path(plugins_root)):
        cid = f"attestation.{plugin}.{skill}"
        if version is None and not current:
            out.append(CheckResult(cid, CheckStatus.UNVERIFIED, "attestation unreadable or without skill_sha256", loc))
        elif current:
            out.append(CheckResult(cid, CheckStatus.PASSED, f"current (version {version})", loc))
        else:
            out.append(CheckResult(cid, CheckStatus.UNVERIFIED, f"skill changed since the attestation for version "
                                   f"{version}; it needs a new series and a new attestation", loc))
    return out


def plugin_release_status(plugins_root: Path, target: str | None = None) -> dict[str, dict]:
    """Per plugin with eval cases: the release target (`target`, else the plugin's version in its plugin.json),
    the skills with (reviewed) cases and which of them have a current attestation for the target, a current one
    for another version, a stale one, none, or unreadable cases. A plugin may be released at its target only when
    every skill with cases has a current attestation for that version (`release_ready`)."""
    root = Path(plugins_root)
    found = {(p, s): (version, current) for p, s, _, version, current in _read_attestations(root)}
    out: dict[str, dict] = {}
    for evals in sorted(root.glob("*/evals")):
        plugin = evals.parent.name
        with_cases: list[str] = []
        unreadable: list[str] = []
        for d in sorted(p for p in evals.iterdir() if p.is_dir()):
            try:
                if any(not c.draft for c in load_cases(d)):
                    with_cases.append(d.name)
            except CaseError:
                unreadable.append(d.name)
        if not with_cases and not unreadable:
            continue
        version = target or plugin_version(root, plugin)
        att = {s: found.get((plugin, s)) for s in with_cases}
        current = [s for s, a in att.items() if a and a[1] and version is not None and a[0] == version]
        other = [s for s, a in att.items() if a and a[1] and (version is None or a[0] != version)]
        stale_ = [s for s, a in att.items() if a and not a[1]]
        missing = [s for s, a in att.items() if a is None]
        out[plugin] = {"target": version, "skills_with_cases": with_cases, "current": current,
                       "other_version": other, "stale": stale_, "missing": missing, "unreadable_cases": unreadable,
                       "release_ready": bool(with_cases) and version is not None and len(current) == len(with_cases)
                       and not unreadable}
    return out
