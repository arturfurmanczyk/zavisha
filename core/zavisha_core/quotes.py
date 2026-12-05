"""Quote check: a source reference followed by a quoted text must find that text in the source.

References (see the analyst global constraints): `S-NNN#page-N`, `S-NNN#sheet-<name>`, `S-NNN#slide-N`,
`S-NNN@hh:mm:ss` and `INT-NNN@hh:mm:ss`. A reference followed by `"text"` or `„text”` claims a verbatim
quote. Imported sources live at `sources/S-NNN/*.md` with `<!-- page: N -->`, `<!-- sheet: name -->`,
`<!-- slide: N -->` markers and, for recordings, `<!-- time: hh:mm:ss -->` markers followed by
`[hh:mm:ss] text` lines. An interview is the `transcript` section of `INT-NNN-transcript.md`.
References without a quote are not counted.

Conventions: an optional `:` or `,` may sit between the reference and the quote; a trailing `.` is not part of
a page/sheet/slide name; a backslash before a pipe in a quote (an escaped table pipe) means a plain `|`; `…` and `...` compare equal.
In a sheet reference `-` and `_` stand for a space, so `S-001#sheet-Price_list_2024` finds
`<!-- sheet: Price list 2024 -->`. `S-NNN` is resolved through `sources/manifest.yml` (the entry's `files`),
falling back to `sources/S-NNN/*.md` when the manifest is missing, unreadable or has no such entry.
"""
from __future__ import annotations

import re
from pathlib import Path

import yaml

from .artifact import Artifact, parse_artifact
from .markdown_scan import FenceTracker
from .results import CheckResult, CheckStatus

CHECK_ID = "analysis.quote"
TIME_WINDOW_S = 60

_QUOTE = r'(?:"(?P<q1>[^"\n]+)"|„(?P<q2>[^”“\n]+)[”“]|“(?P<q3>[^”\n]+)”)'
SOURCE_REF_RE = re.compile(
    r"(?<![\w-])(?P<id>S-\d+|INT-\d+)"
    r"(?:#(?P<kind>page|sheet|slide)-(?P<name>[\w\-]+(?:\.[\w\-]+)*)|@(?P<time>\d{1,2}:\d{2}:\d{2}))?"
    rf"(?:[ \t]*[:,]?[ \t]*{_QUOTE})?")
_MARKER_RE = re.compile(r"<!--\s*(page|sheet|slide)\s*:\s*(.+?)\s*-->")
_TIME_MARKER_RE = re.compile(r"^\s*<!--\s*time\s*:\s*(\d{1,2}:\d{2}:\d{2})\s*-->\s*$")
_TIME_LINE_RE = re.compile(r"^\s*\[(\d{1,2}:\d{2}:\d{2})\]\s*(.*)$")

_QUOTE_MAP = str.maketrans({c: '"' for c in "“”„‟«»"} | {c: "'" for c in "‘’‚‛"}
                           | {c: "-" for c in "‐‑‒–—―−"} | {"…": "..."})


def normalize_quote(text: str) -> str:
    """Lower case, unified quotes and dashes, collapsed white space."""
    return " ".join(text.translate(_QUOTE_MAP).lower().split())


def parse_time(value: str) -> int:
    h, m, s = (int(p) for p in value.split(":"))
    return h * 3600 + m * 60 + s


def _result(status: CheckStatus, message: str, location: str | None) -> CheckResult:
    return CheckResult(CHECK_ID, status, message, location)


def _sheet_key(name: str) -> str:
    return normalize_quote(re.sub(r"[-_]+", " ", name))


def _block(text: str, kind: str, name: str) -> str | None:
    """Text from the `<!-- kind: name -->` marker to the next page/sheet/slide marker (None: no such marker)."""
    wanted = _sheet_key(name)
    found = [m for m in _MARKER_RE.finditer(text)]
    for i, m in enumerate(found):
        if m.group(1) == kind and _sheet_key(m.group(2)) == wanted:
            end = found[i + 1].start() if i + 1 < len(found) else len(text)
            return text[m.end():end]
    return None


def _segments(text: str) -> list[tuple[int, str]]:
    segments: list[list] = []
    for line in text.splitlines():
        marker = _TIME_MARKER_RE.match(line)
        if marker:
            segments.append([parse_time(marker.group(1)), ""])
            continue
        spoken = _TIME_LINE_RE.match(line)
        if spoken:
            t = parse_time(spoken.group(1))
            if segments and segments[-1][0] == t and not segments[-1][1]:
                segments[-1][1] = spoken.group(2)
            else:
                segments.append([t, spoken.group(2)])
        elif segments:
            segments[-1][1] += "\n" + line
    return [(t, body) for t, body in segments]


def _window(text: str, start: str) -> str:
    t0 = parse_time(start)
    return "\n".join(body for t, body in _segments(text) if t0 <= t <= t0 + TIME_WINDOW_S)


def _read(path: Path) -> str | None:
    try:
        return path.read_bytes().decode("utf-8").replace("\r\n", "\n")
    except (OSError, UnicodeDecodeError):
        return None


def _manifest_files(root: Path, ref_id: str) -> list[Path]:
    """The .md files the manifest lists for `ref_id` (empty when the manifest is missing, broken or silent)."""
    base = root / "sources"
    try:
        data = yaml.safe_load((base / "manifest.yml").read_text(encoding="utf-8"))
        entries = data.get("sources", []) if isinstance(data, dict) else []
        files: list[Path] = []
        for entry in entries:
            if isinstance(entry, dict) and entry.get("id") == ref_id and isinstance(entry.get("files"), list):
                for name in entry["files"]:
                    path = (base / str(name)).resolve()
                    if path.suffix == ".md" and path.is_file() and path.is_relative_to(base.resolve()):
                        files.append(path)
        return files
    except Exception:  # a broken manifest must never fail the check; the folder lookup takes over
        return []


def _source_text(ref_id: str, root: Path) -> tuple[str | None, str]:
    """(text, problem). For `S-NNN`: all .md under sources/S-NNN/; for `INT-NNN`: its transcript section."""
    if ref_id.startswith("INT-"):
        matches = sorted((root / "knowledge").rglob(f"{ref_id}-transcript.md")) if (root / "knowledge").is_dir() else []
        if not matches:
            return None, f"no transcript knowledge/**/{ref_id}-transcript.md"
        art = parse_artifact(matches[0])
        if not isinstance(art, Artifact):
            return None, f"transcript {matches[0].name} cannot be parsed"
        section = art.sections.get("transcript")
        if section is None:
            return None, f"{matches[0].name} has no 'transcript' section"
        return section, ""
    files = _manifest_files(root, ref_id)
    if not files:
        folder = root / "sources" / ref_id
        files = sorted(folder.glob("*.md")) if folder.is_dir() else []
    if not files:
        return None, f"no source file sources/{ref_id}/*.md (or a manifest entry)"
    texts = [t for t in (_read(f) for f in files) if t is not None]
    if not texts:
        return None, f"source sources/{ref_id} cannot be read"
    return "\n".join(texts), ""


def check_quotes(path: Path, root: Path) -> list[CheckResult]:
    """Check every quoted source reference in the body of `path` (frontmatter and code fences are skipped)."""
    path, root = Path(path), Path(root)
    text = _read(path)
    if text is None:
        return [_result(CheckStatus.ERROR, "cannot read file", str(path))]
    lines = text.split("\n")
    start = 0
    if lines and lines[0].strip() == "---":
        start = next((i + 1 for i in range(1, len(lines)) if lines[i].strip() == "---"), 0)
    results: list[CheckResult] = []
    fence = FenceTracker()
    cache: dict[str, tuple[str | None, str]] = {}
    for idx in range(start, len(lines)):
        if fence.skip(lines[idx]):
            continue
        for m in SOURCE_REF_RE.finditer(lines[idx]):
            quote = m.group("q1") or m.group("q2") or m.group("q3")
            if not quote:
                continue
            quote = quote.replace("\\|", "|")
            loc = f"{path}:{idx + 1}"
            ref_id = m.group("id")
            if ref_id not in cache:
                cache[ref_id] = _source_text(ref_id, root)
            source, problem = cache[ref_id]
            label = _label(m)
            if source is None:
                results.append(_result(CheckStatus.FAILED, f"{label}: {problem}", loc))
                continue
            scope, why = source, ""
            if m.group("kind"):
                scope = _block(source, m.group("kind"), m.group("name"))
                if scope is None:
                    why = f"{label}: source has no {m.group('kind')} '{m.group('name')}' marker"
            elif m.group("time"):
                scope = _window(source, m.group("time"))
                if not scope:
                    why = f"{label}: no transcript segment within {TIME_WINDOW_S} s of {m.group('time')}"
            if why:
                results.append(_result(CheckStatus.FAILED, why, loc))
            elif normalize_quote(quote) in normalize_quote(scope or ""):
                results.append(_result(CheckStatus.PASSED, f"{label}: quote found", loc))
            else:
                results.append(_result(CheckStatus.FAILED, f"{label}: quote \"{quote}\" not found in the source", loc))
    return results or [_result(CheckStatus.PASSED, "no quoted source references", str(path))]


def _label(m: re.Match) -> str:
    out = m.group("id")
    if m.group("kind"):
        out += f"#{m.group('kind')}-{m.group('name')}"
    elif m.group("time"):
        out += f"@{m.group('time')}"
    return out
