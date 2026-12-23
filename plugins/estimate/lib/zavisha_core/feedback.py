"""Workshop feedback: records of what went wrong, signal counts and an anonymised export.

Records are YAML files in `.zavisha/feedback/<YYYYMMDD-HHMMSS>-<slug>.yml`. Free text is capped
(excerpts at EXCERPT_LIMIT characters, the other texts at TEXT_LIMIT) and a cut is marked with
TRUNCATION_MARK plus the field name in the record's `truncated` list.

The export (`export-<date>.md`) holds only the records and the signal summary: no author, e-mail,
git identity, host name or user name is ever added. Every text goes through `anonymize_text` at level
`rules` or higher, even when the project config says `off`. `send` creates a PUBLIC GitHub issue (issues
have no private mode); it never runs on its own: the skill asks the human first. Any `gh` problem is
`unverified` with instructions to submit the file by hand.
"""
from __future__ import annotations

import dataclasses
import hashlib
import json
import shutil
import subprocess
from datetime import datetime
from pathlib import Path
from typing import Callable

import yaml

from .anonymize import show
from .ner import DEFAULT_MODEL_ID, NerUnavailable, SubprocessNer
from .pii import anonymize_text
from .pseudonyms import PseudonymError, PseudonymMap
from .results import CheckResult, CheckStatus
from .signals import KINDS, SIGNALS_FILE
from .spec_engine import run_bounded, slugify

TYPES = ("skill-error", "missed-defect", "false-alarm", "template-gap", "process")
FEEDBACK_DIR = Path(".zavisha") / "feedback"
EXCERPT_LIMIT = 500
TEXT_LIMIT = 2000
TRUNCATION_MARK = "…[truncated]"
REPO = "arturfurmanczyk/zavisha"
LABEL = "feedback"
GH_TIMEOUT_S = 60
EXPORT_LEVELS = ("rules", "full")
_EXCERPTS = ("input_excerpt", "output_excerpt")
_TEXTS = ("what_happened", "expected")
_MANUAL = (f"submit it by hand: open a new issue in https://github.com/{REPO}/issues and paste the file content "
           "(the issue will be public)")


def _cap(value: str, limit: int) -> tuple[str, bool]:
    if len(value) <= limit:
        return value, False
    return value[: limit - len(TRUNCATION_MARK)] + TRUNCATION_MARK, True


def _slug(text: str) -> str:
    """File-name slug: the shared `slugify` (diacritics folded, R19), at most 40 characters."""
    return slugify(text)[:40].strip("-") or "record"


def add(root: Path, skill: str, skill_version: str, type: str, what_happened: str, expected: str,
        input_excerpt: str, output_excerpt: str, now: datetime) -> Path:
    """Write one record; raises ValueError for an unknown `type`. Never overwrites an existing record."""
    if type not in TYPES:
        raise ValueError(f"unknown feedback type '{type}'; use one of: {', '.join(TYPES)}")
    record: dict = {"skill": skill, "skill_version": skill_version, "type": type}
    truncated: list[str] = []
    for name, value, limit in (("what_happened", what_happened, TEXT_LIMIT), ("expected", expected, TEXT_LIMIT),
                               ("input_excerpt", input_excerpt, EXCERPT_LIMIT),
                               ("output_excerpt", output_excerpt, EXCERPT_LIMIT)):
        record[name], cut = _cap(value, limit)
        if cut:
            truncated.append(name)
    record["truncated"] = truncated
    record["created"] = now.isoformat(timespec="seconds")
    body = yaml.safe_dump(record, allow_unicode=True, sort_keys=False, default_flow_style=False)

    directory = Path(root) / FEEDBACK_DIR
    directory.mkdir(parents=True, exist_ok=True)
    base = f"{now.strftime('%Y%m%d-%H%M%S')}-{_slug(f'{skill}-{type}')}"
    n = 1
    while True:
        path = directory / (f"{base}.yml" if n == 1 else f"{base}-{n}.yml")
        try:
            with path.open("x", encoding="utf-8", newline="\n") as fh:
                fh.write(body)
            return path
        except FileExistsError:
            n += 1


def _read_records(root: Path) -> tuple[list[dict], int]:
    records, bad = [], 0
    for path in sorted((Path(root) / FEEDBACK_DIR).glob("*.yml")):
        try:
            data = yaml.safe_load(path.read_text(encoding="utf-8"))
        except (OSError, UnicodeDecodeError, yaml.YAMLError):
            bad += 1
            continue
        record = _validated(data)
        if record is None:
            bad += 1
            continue
        records.append({"file": path.name, **record})
    return records, bad


def _validated(data: object) -> dict | None:
    """A record with only known fields, all text as `str`; None when the shape is wrong (hand-edited file)."""
    if not isinstance(data, dict) or data.get("type") not in TYPES:
        return None
    record: dict = {"type": data["type"]}
    for name in ("skill", "skill_version", *_TEXTS, *_EXCERPTS):
        value = data.get(name, "")
        if value is None:
            value = ""
        if not isinstance(value, str):
            return None
        record[name] = value
    cut = data.get("truncated", [])
    if cut is None:
        cut = []
    if not isinstance(cut, list) or any(n not in (*_TEXTS, *_EXCERPTS) for n in cut):
        return None
    record["truncated"] = [n for n in (*_TEXTS, *_EXCERPTS) if n in cut]
    created = data.get("created")
    if isinstance(created, str):
        record["created"] = created
    return record


def signal_counts(root: Path) -> tuple[dict[str, int], int, str | None]:
    """Signals per kind, the number of malformed lines skipped and a read error (None when fine).

    A missing file is normal (no signals yet); any other read problem is returned as the third item.

    `gate-finding` counts once per distinct (target, sha256); one without a sha256 always counts.
    """
    counts: dict[str, int] = {}
    seen: set[tuple[str, str]] = set()
    malformed = 0
    path = Path(root) / SIGNALS_FILE
    try:
        text = path.read_bytes().decode("utf-8", errors="replace")
    except FileNotFoundError:
        return counts, 0, None
    except OSError as exc:
        return counts, 0, f"cannot read {SIGNALS_FILE.as_posix()}: {exc}"
    for line in text.splitlines():
        if not line.strip():
            continue
        try:
            obj = json.loads(line)
        except ValueError:
            malformed += 1
            continue
        kind = obj.get("kind") if isinstance(obj, dict) else None
        if kind not in KINDS:
            malformed += 1
            continue
        if kind == "gate-finding":
            sha = obj.get("sha256")
            if isinstance(sha, str) and sha:
                key = (str(obj.get("target")), sha)
                if key in seen:
                    continue
                seen.add(key)
        counts[kind] = counts.get(kind, 0) + 1
    return counts, malformed, None


def list_records(root: Path) -> list[dict]:
    """The records (each with its `file` name), then one summary dict.

    The last item is `{"summary": True, "signals": {kind: count}, "malformed_signal_lines": n,
    "signals_error": str | None, "unreadable_records": n}`.
    """
    records, bad = _read_records(root)
    counts, malformed, error = signal_counts(root)
    return records + [{"summary": True, "signals": counts, "malformed_signal_lines": malformed,
                       "signals_error": error, "unreadable_records": bad}]


def effective_config(cfg):
    """`cfg` with a privacy level of at least `rules` (the export never goes out unmasked)."""
    return cfg if cfg.privacy_level in EXPORT_LEVELS else dataclasses.replace(cfg, privacy_level="rules")


def _fence(text: str) -> str:
    return "\n".join(f"    {line}" for line in text.splitlines()) if text else "    (empty)"


def export_bundle(root: Path, cfg, pmap, now: datetime,
                  ner_factory: Callable = SubprocessNer) -> tuple[Path, list[CheckResult], int]:
    """Write `.zavisha/feedback/export-<date>.md`: anonymised records plus the signal summary.

    At privacy level full the local NER (offline, never a download) masks the texts as well; when it cannot run
    nothing is written and the result is `failed` with the hint and the model size.

    Returns (path, results, number of records in the export)."""
    root = Path(root)
    cfg = effective_config(cfg)
    path = root / FEEDBACK_DIR / f"export-{now.strftime('%Y-%m-%d')}.md"
    records, bad = _read_records(root)
    counts, malformed, signals_error = signal_counts(root)
    results: list[CheckResult] = []
    ner = ner_factory(DEFAULT_MODEL_ID, False) if cfg.privacy_level == "full" else None

    def clean(text: object, where: str) -> str:
        masked, found = anonymize_text(str(text), cfg, pmap, ner)
        results.extend(dataclasses.replace(r, location=where) for r in found if r.status is not CheckStatus.PASSED)
        return masked

    lines = ["# Zavisha workshop feedback export", "",
             f"Generated: {now.strftime('%Y-%m-%d')}. Contains only the records below and the signal summary.", "",
             f"## Records ({len(records)})", ""]
    try:
        for i, rec in enumerate(records, 1):
            where = f"record {i}"
            lines += [f"### Record {i}: {clean(rec.get('skill', ''), where)} "
                      f"{clean(rec.get('skill_version', ''), where)} - {rec['type']}", ""]
            for name in (*_TEXTS, *_EXCERPTS):
                lines += [f"{name.replace('_', ' ')}:", "", _fence(clean(rec.get(name, ""), f"{where} {name}")), ""]
            if rec["truncated"]:  # validated: only known field names
                lines += [f"truncated fields: {', '.join(rec['truncated'])}", ""]
        lines += ["## Signals", ""]
        lines += [f"- {kind}: {counts[kind]}" for kind in sorted(counts)] or ["- unreadable" if signals_error else "- none recorded"]
        lines += [""]
    except NerUnavailable as exc:
        return path, [CheckResult("feedback.export", CheckStatus.FAILED,
                                  f"privacy level is full but local NER is unavailable: {exc.message()} "
                                  f"(model size about {exc.size_mb} MB). Nothing was written; "
                                  "only the user may choose level rules for this run instead")], 0
    except PseudonymError as exc:
        return path, [CheckResult("feedback.export", CheckStatus.ERROR, str(exc))], 0

    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(lines), encoding="utf-8", newline="\n")
    note = f"{len(records)} record(s), {sum(counts.values())} signal(s) written"
    results.insert(0, CheckResult("feedback.export", CheckStatus.PASSED, note, show(path, root)))
    if bad:
        results.append(CheckResult("feedback.records", CheckStatus.UNVERIFIED,
                                   f"{bad} unreadable record file(s) skipped", FEEDBACK_DIR.as_posix()))
    if signals_error:
        results.append(CheckResult("feedback.signals", CheckStatus.UNVERIFIED, signals_error, SIGNALS_FILE.as_posix()))
    if malformed:
        results.append(CheckResult("feedback.signals", CheckStatus.UNVERIFIED,
                                   f"{malformed} malformed signal line(s) skipped", SIGNALS_FILE.as_posix()))
    return path, results, len(records)


def export_project(root: Path, cfg, now: datetime,
                   ner_factory: Callable = SubprocessNer) -> tuple[Path, list[CheckResult], int]:
    """`export_bundle` with the project's pseudonym map (loaded and saved around the run)."""
    try:
        pmap = PseudonymMap.for_project(Path(root))
        pmap.load()
        path, results, count = export_bundle(root, cfg, pmap, now, ner_factory)
        pmap.save()
        return path, results, count
    except PseudonymError as exc:
        return Path(root) / FEEDBACK_DIR, [CheckResult("feedback.export", CheckStatus.ERROR, str(exc))], 0


def sent_marker(export_path: Path) -> Path:
    """`export-<date>.sent` next to the export: one JSON line per issue created from it."""
    return Path(export_path).with_suffix(".sent")


def _earlier_send(marker: Path, sha: str) -> str | None:
    """URL of an earlier send of the export with this sha256, else None (an unreadable marker blocks)."""
    if not marker.exists():
        return None
    try:
        lines = marker.read_text(encoding="utf-8").splitlines()
    except (OSError, UnicodeDecodeError):
        return "(unknown: the .sent record is unreadable)"
    for line in lines:
        try:
            row = json.loads(line)
        except ValueError:
            continue
        if isinstance(row, dict) and row.get("sha256") == sha:
            return str(row.get("url", "(no URL recorded)"))
    return None


def send(root: Path, export_path: Path, now: datetime, which: Callable | None = None,
         run: Callable | None = None, timeout: float = GH_TIMEOUT_S) -> list[CheckResult]:
    """Create a PUBLIC issue in arturfurmanczyk/zavisha with the export as body. Any `gh` failure is `unverified`."""
    which, run = which or shutil.which, run or run_bounded  # resolved late so tests can patch them
    shown = show(Path(export_path), Path(root))
    manual = f"export file: {shown}; {_MANUAL}"
    try:
        sha = hashlib.sha256(Path(export_path).read_bytes()).hexdigest()
    except OSError as exc:
        return [CheckResult("feedback.send", CheckStatus.ERROR, f"cannot read the export: {exc}", shown)]
    marker = sent_marker(export_path)
    earlier = _earlier_send(marker, sha)
    if earlier:
        return [CheckResult("feedback.send", CheckStatus.SKIPPED,
                            f"already sent: this export is the public issue {earlier}; not sent again", shown)]
    exe = which("gh")
    if not exe:
        return [CheckResult("feedback.send", CheckStatus.UNVERIFIED, f"the 'gh' CLI is not available; {manual}", shown)]
    cmd = [exe, "issue", "create", "--repo", REPO, "--label", LABEL,
           "--title", f"Workshop feedback {now.strftime('%Y-%m-%d')}", "--body-file", str(export_path)]
    try:
        done = run(cmd, timeout=timeout, text=True, encoding="utf-8", capture_output=True)
    except subprocess.TimeoutExpired:
        return [CheckResult("feedback.send", CheckStatus.UNVERIFIED, f"'gh' timed out after {timeout:g}s; {manual}", shown)]
    except OSError as exc:
        return [CheckResult("feedback.send", CheckStatus.UNVERIFIED, f"cannot run 'gh': {exc}; {manual}", shown)]
    if done.returncode != 0:
        detail = (done.stderr or "").strip()[:200]
        return [CheckResult("feedback.send", CheckStatus.UNVERIFIED,
                            f"'gh' exited with code {done.returncode}: {detail}; {manual}", shown)]
    url = ((done.stdout or "").strip().splitlines()[-1:] or ["(no URL printed)"])[0]
    results = [CheckResult("feedback.send", CheckStatus.PASSED, f"public issue created: {url}", shown)]
    try:
        old = marker.read_text(encoding="utf-8") if marker.exists() else ""
        if old and not old.endswith("\n"):
            old += "\n"
        marker.write_text(old + json.dumps({"sha256": sha, "url": url, "date": now.isoformat()}) + "\n",
                          encoding="utf-8", newline="\n")
    except (OSError, UnicodeDecodeError) as exc:
        results.append(CheckResult("feedback.sent-record", CheckStatus.UNVERIFIED,
                                   f"the issue was created ({url}) but {marker.name} could not be written: {exc}; "
                                   "do not send again", show(marker, Path(root))))
    return results
