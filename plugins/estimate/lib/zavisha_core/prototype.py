"""Checks for a clickable prototype: screen map, illustration marker, and mock data free of real personal data."""
from __future__ import annotations

import os
import re
import shutil
from collections import Counter
from dataclasses import dataclass
from html.parser import HTMLParser
from pathlib import Path
from typing import Callable, Mapping

import yaml

from zavisha_core import pii
from zavisha_core.results import CheckResult, CheckStatus

MARKER_ATTR = "data-zavisha-prototype"
MARKER_TEXT = {
    "pl": "PROTOTYP – ilustracja, nie gotowy system",
    "en": "PROTOTYPE – illustration, not a finished system",
}

_ID_RE = re.compile(r"^[a-z0-9-]+$")
_CHECKSUM_TYPES = frozenset({"pesel", "nip", "regon", "iban", "card"})
_SAFE_DOMAINS = ("example.com", "example.org")
_SAFE_SUFFIXES = (".test", ".invalid")
BROWSERS = (  # Chrome first: some Edge versions exit at once with code 0 and write no picture
    r"%ProgramFiles%\Google\Chrome\Application\chrome.exe",
    r"%ProgramFiles(x86)%\Google\Chrome\Application\chrome.exe",
    r"%LOCALAPPDATA%\Google\Chrome\Application\chrome.exe",
    "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
    "google-chrome", "chromium", "chromium-browser", "chrome",
    r"%ProgramFiles(x86)%\Microsoft\Edge\Application\msedge.exe",
    r"%ProgramFiles%\Microsoft\Edge\Application\msedge.exe",
    "/Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge",
    "msedge", "microsoft-edge",
)
_VAR_RE = re.compile(r"%([^%]+)%")
_KEYS = ("id", "name", "purpose", "source", "assumption")


@dataclass(frozen=True)
class Screen:
    id: str
    name: str
    purpose: str
    source: str | None
    assumption: bool


def _r(check_id: str, status: CheckStatus, message: str, location: str | None = None) -> CheckResult:
    return CheckResult(check_id, status, message, location)


def load_screen_map(path: Path) -> list[Screen]:
    doc = yaml.safe_load(Path(path).read_text(encoding="utf-8"))
    entries = doc.get("screens") if isinstance(doc, dict) else None
    if not isinstance(entries, list):
        raise ValueError("screens: expected a list under the 'screens' key")
    screens = []
    for i, entry in enumerate(entries):
        if not isinstance(entry, dict):
            raise ValueError(f"screens[{i}]: expected a mapping")
        missing = [k for k in _KEYS if k not in entry]
        if missing:
            raise ValueError(f"screens[{i}]: missing key(s) {', '.join(missing)}")
        if not isinstance(entry["assumption"], bool):
            raise ValueError(f"screens[{i}]: 'assumption' must be true or false")
        source = None if entry["source"] is None else str(entry["source"]).strip() or None
        screens.append(Screen(str(entry["id"]), str(entry["name"]), str(entry["purpose"]),
                              source, entry["assumption"]))
    return screens


def _source_exists(source: str, root: Path) -> bool:
    base = Path(root).resolve()
    target = (base / source).resolve()
    return (target == base or base in target.parents) and target.exists()


def check_screen_map(screens: list[Screen], root: Path) -> list[CheckResult]:
    counts = Counter(s.id for s in screens)
    bad = sorted({s.id for s in screens if not _ID_RE.match(s.id)})
    dup = sorted(i for i, n in counts.items() if n > 1)
    if bad or dup:
        parts = []
        if bad:
            parts.append("invalid ids (use a-z, 0-9, -): " + ", ".join(bad))
        if dup:
            parts.append("duplicate ids: " + ", ".join(dup))
        ids = _r("prototype.screens.ids", CheckStatus.FAILED, "; ".join(parts))
    else:
        ids = _r("prototype.screens.ids", CheckStatus.PASSED, f"{len(screens)} screen id(s) valid and unique")

    problems = []
    for s in screens:
        if s.source is None or not s.source.strip():
            if not s.assumption:
                problems.append(f"{s.id}: no source and not marked as assumption")
        elif not _source_exists(s.source, root):
            problems.append(f"{s.id}: source {s.source} does not exist")
    if problems:
        src = _r("prototype.screens.sources", CheckStatus.FAILED, "; ".join(problems))
    else:
        src = _r("prototype.screens.sources", CheckStatus.PASSED,
                 "every screen has an existing source or is marked as assumption")
    return [ids, src]


def _rel(path: Path, base: Path) -> str:
    return path.relative_to(base).as_posix()


class _MarkerFinder(HTMLParser):
    """Sets `found` when a start tag carries the marker attribute; comments, text, attribute values and script
    or style content do not count."""

    def __init__(self) -> None:
        super().__init__()
        self.found = False

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        self.found = self.found or any(name == MARKER_ATTR for name, _ in attrs)


def _has_marker(html: str) -> bool:
    finder = _MarkerFinder()
    try:
        # no close(): it would read the rest of an unclosed comment as markup on some Python versions
        finder.feed(html)
    except AssertionError:  # some Python versions raise it on a malformed `<![...` section
        pass
    return finder.found


def check_markers(app_dir: Path) -> list[CheckResult]:
    base = Path(app_dir)
    missing = []
    for f in sorted(base.rglob("*.html")):
        if not _has_marker(f.read_text(encoding="utf-8", errors="replace")):
            missing.append(_rel(f, base))
    if missing:
        return [_r("prototype.marker", CheckStatus.FAILED,
                   f"{len(missing)} HTML file(s) lack {MARKER_ATTR}: " + ", ".join(missing))]
    return [_r("prototype.marker", CheckStatus.PASSED, f"every HTML file carries {MARKER_ATTR}")]


def _email_is_safe(email: str) -> bool:
    domain = email.rsplit("@", 1)[-1].lower().rstrip(".")
    return domain in _SAFE_DOMAINS or domain.endswith(_SAFE_SUFFIXES)


def _is_risky(hit: pii.Hit) -> bool:
    if hit.type in _CHECKSUM_TYPES:
        return hit.valid is True
    if hit.type == "email":
        return not _email_is_safe(hit.text)
    return hit.type == "phone"


def check_mock_data(app_dir: Path) -> list[CheckResult]:
    base = Path(app_dir)
    data_dir = base / "data"
    findings: list[str] = []
    for f in sorted(data_dir.rglob("*.json")) if data_dir.is_dir() else []:
        text = f.read_text(encoding="utf-8", errors="replace")
        counts = Counter(h.type for h in pii.detect(text, [], [], []) if _is_risky(h))
        if counts:
            detail = ", ".join(f"{t}: {n}" for t, n in sorted(counts.items()))
            findings.append(f"{_rel(f, base)} ({detail})")
    if findings:
        return [_r("prototype.mock-data", CheckStatus.FAILED,
                   "mock data looks like real personal data (values not shown): " + "; ".join(findings))]
    return [_r("prototype.mock-data", CheckStatus.PASSED, "no real-looking personal data in mock data")]


def check_app(app_dir: Path, screens_path: Path, root: Path) -> list[CheckResult]:
    return (check_screen_map(load_screen_map(screens_path), root)
            + check_markers(app_dir) + check_mock_data(app_dir))


def find_browsers(which: Callable = shutil.which, exists: Callable = Path.is_file,
                  env: Mapping[str, str] = os.environ) -> list[Path]:
    """Every Chrome, Chromium or Edge already on this machine, best first; nothing is downloaded."""
    out: list[Path] = []
    folded = {k.upper(): v for k, v in env.items()}
    for candidate in BROWSERS:
        if "/" not in candidate and "\\" not in candidate:
            found = which(candidate)
            if found:
                out.append(Path(found))
            continue
        names = _VAR_RE.findall(candidate)
        if any(not folded.get(n.upper()) for n in names):
            continue
        path = Path(_VAR_RE.sub(lambda m: folded[m.group(1).upper()], candidate))
        if exists(path):
            out.append(path)
    return list(dict.fromkeys(out))
