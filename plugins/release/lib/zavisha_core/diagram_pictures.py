"""Pictures (PNG/SVG) of diagrams through draw.io Desktop or mermaid-cli, and the `diagrams.pictures` key.

Rendering runs locally: draw.io Desktop exports the `.drawio` files, `mmdc` (mermaid-cli) the `.mmd` files.
Nothing is installed or downloaded here. `find_renderer` only looks on PATH and in the standard install
places; `set_pictures` writes only the `diagrams.pictures` line of `.zavisha/config.yml`.
"""
from __future__ import annotations

import copy
import os
import re
import shutil
import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Literal, Mapping

import yaml

from .chain import _atomic_write
from .config import ConfigError, load_config, normalize_config, validate_config
from .diagram_spec import PICTURE_TIMEOUT
from .results import CheckResult, CheckStatus
from .spec_engine import run_bounded

PICTURES_VALUES = ("auto", "off")
SECTIONS_VALUES = ("required", "suggested", "off")
EXPORT_TIMEOUT_S = 60
SETUP_HINT = "run /diagram:setup"
DRAWIO_CANDIDATES: tuple[str, ...] = (
    "draw.io",
    "drawio",
    r"%ProgramFiles%\draw.io\draw.io.exe",
    r"%LOCALAPPDATA%\Programs\draw.io\draw.io.exe",
    "/Applications/draw.io.app/Contents/MacOS/draw.io",
)
LABELS = {"drawio": "draw.io Desktop", "mmdc": "mermaid-cli"}

_VAR_RE = re.compile(r"%([A-Za-z_][A-Za-z0-9_]*)%")
_DIAGRAMS_RE = re.compile(r"^diagrams[ \t]*:(.*)$")


def _r(check_id: str, status: CheckStatus, message: str, location: Path | str | None = None) -> CheckResult:
    return CheckResult(check_id, status, message, str(location) if location is not None else None)


@dataclass(frozen=True)
class Renderer:
    """A picture renderer found on this computer: `drawio` (draw.io Desktop) or `mmdc` (mermaid-cli)."""
    name: Literal["drawio", "mmdc"]
    exe: Path

    def command(self, src: Path, out: Path) -> list[str]:
        if self.name == "mmdc":
            return [str(self.exe), "-i", str(src), "-o", str(out)]
        fmt = out.suffix.lstrip(".").lower()
        return [str(self.exe), "--export", "--format", fmt, "--output", str(out), str(src)]

    def export(self, src: Path, out: Path) -> CheckResult:
        """Write one picture; passed only when the renderer exits 0 and `out` exists and is not empty. The paths are
        made absolute first: the renderer runs in the file's folder, so a path relative to the project root (as host
        rendering passes it) would not be found from there."""
        src, out = Path(src).resolve(), Path(out).resolve()
        cid, label = "diagram.picture.export", LABELS.get(self.name, self.name)
        try:
            out.unlink(missing_ok=True)  # a stale picture from an earlier run must not count as success
        except OSError as exc:  # e.g. the old picture is open in a viewer and locked (Windows)
            return _r(cid, CheckStatus.UNVERIFIED,
                      f"cannot replace {out.name}; close any program that has it open ({exc})", out)
        try:
            proc = run_bounded(self.command(src, out), timeout=EXPORT_TIMEOUT_S, cwd=src.parent)
        except subprocess.TimeoutExpired:
            return _r(PICTURE_TIMEOUT, CheckStatus.UNVERIFIED,
                      f"{label} timed out after {EXPORT_TIMEOUT_S} s on {src.name}", out)
        except OSError as exc:
            return _r(cid, CheckStatus.UNVERIFIED, f"{label} at {self.exe} cannot be started ({exc})", out)
        if proc.returncode != 0:
            tail = " ".join((proc.stderr or proc.stdout or "").split())[-300:]
            return _r(cid, CheckStatus.UNVERIFIED,
                      f"{label} exited with code {proc.returncode} on {src.name}" + (f": {tail}" if tail else ""), out)
        try:
            empty = not out.is_file() or out.stat().st_size == 0
        except OSError:
            empty = True
        if empty:
            return _r(cid, CheckStatus.UNVERIFIED, f"{label} exited 0 but wrote no {out.name}", out)
        return _r(cid, CheckStatus.PASSED, f"{label} wrote {out.name}", out)


def _expand(candidate: str, env: Mapping[str, str]) -> Path | None:
    """The candidate path with %VAR% taken from `env`; None when a variable is unset."""
    missing = False

    def sub(m: re.Match) -> str:
        nonlocal missing
        value = env.get(m.group(1))
        if not value:
            missing = True
            return ""
        return value

    text = _VAR_RE.sub(sub, candidate.replace("\\", "/"))
    return None if missing else Path(text)


def find_drawio(which: Callable = shutil.which, exists: Callable = Path.is_file,
                env: Mapping[str, str] = os.environ) -> Path | None:
    for candidate in DRAWIO_CANDIDATES:
        if "/" not in candidate and "\\" not in candidate:
            found = which(candidate)
            if found:
                return Path(found)
            continue
        path = _expand(candidate, env)
        if path is not None and exists(path):
            return path
    return None


def find_renderer(pictures: str | None, which: Callable = shutil.which, exists: Callable = Path.is_file,
                  env: Mapping[str, str] = os.environ) -> Renderer | None:
    """draw.io Desktop if found, else mermaid-cli, else None; always None when `pictures` is `off`.

    `pictures` None (no key in the config) behaves as `auto`.
    """
    if pictures == "off":
        return None
    drawio = find_drawio(which, exists, env)
    if drawio is not None:
        return Renderer("drawio", drawio)
    mmdc = which("mmdc")
    return Renderer("mmdc", Path(mmdc)) if mmdc else None


def pictures_check(pictures: str | None, renderer: Renderer | None, check_id: str) -> CheckResult:
    """The state of pictures for this project (shared by `diagram.py renderers` and doctor)."""
    if pictures == "off":
        return _r(check_id, CheckStatus.SKIPPED, "diagrams.pictures is off; diagrams get no pictures")
    if renderer is None:
        return _r(check_id, CheckStatus.UNVERIFIED,
                  "no picture renderer found (draw.io Desktop or mermaid-cli); diagrams get no pictures; "
                  + SETUP_HINT)
    label = f"{LABELS[renderer.name]} at {renderer.exe}"
    if pictures is None:
        return _r(check_id, CheckStatus.UNVERIFIED,
                  f"diagrams.pictures is not set (behaves as auto: pictures through {label}); {SETUP_HINT}")
    return _r(check_id, CheckStatus.PASSED, f"pictures through {label}")


def renderer_report(pictures: str | None, which: Callable = shutil.which, exists: Callable = Path.is_file,
                    env: Mapping[str, str] = os.environ) -> list[CheckResult]:
    """One row per renderer (found or not) and one for the current setting."""
    drawio = find_drawio(which, exists, env)
    mmdc = which("mmdc")
    rows = [
        _r("diagram.renderer.drawio", CheckStatus.PASSED, f"draw.io Desktop found: {drawio}")
        if drawio else _r("diagram.renderer.drawio", CheckStatus.SKIPPED, "draw.io Desktop not found"),
        _r("diagram.renderer.mmdc", CheckStatus.PASSED, f"mermaid-cli found: {mmdc}")
        if mmdc else _r("diagram.renderer.mmdc", CheckStatus.SKIPPED, "mermaid-cli (mmdc) not found"),
    ]
    return rows + [pictures_check(pictures, find_renderer(pictures, which, exists, env), "diagram.pictures")]


# --- the config key ---------------------------------------------------------------------------------

def _edit(raw: str, key: str, value: str, has_key: bool) -> str | None:
    """`raw` with only the diagrams.<key> line set; None when the diagrams block cannot be edited safely
    (flow style, more than one, or a `diagrams` key the parser sees but the line match does not, e.g. quoted)."""
    nl = "\r\n" if "\r\n" in raw else "\n"
    line = f'{key}: "{value}"' if value == "off" else f"{key}: {value}"  # a bare off reads as false
    key_re = re.compile(rf"^([ \t]+){key}[ \t]*:")
    lines = raw.splitlines(keepends=True)
    starts = [i for i, ln in enumerate(lines) if _DIAGRAMS_RE.match(ln.rstrip("\r\n"))]
    if not starts and has_key:
        return None
    if not starts:
        prefix = raw if not raw or raw.endswith("\n") else raw + nl
        return f"{prefix}diagrams:{nl}  {line}{nl}"
    if len(starts) > 1:
        return None
    start = starts[0]
    rest = re.sub(r"\s+#.*$", "", _DIAGRAMS_RE.match(lines[start].rstrip("\r\n")).group(1)).strip()
    if rest and not rest.startswith("#"):
        return None
    end = start + 1
    while end < len(lines) and (not lines[end].strip() or lines[end][:1] in (" ", "\t")):
        end += 1
    while end > start + 1 and not lines[end - 1].strip():
        end -= 1
    for i in range(start + 1, end):
        m = key_re.match(lines[i])
        if m:
            ending = lines[i][len(lines[i].rstrip("\r\n")):] or nl
            lines[i] = f"{m.group(1)}{line}{ending}"
            return "".join(lines)
    child = next((ln for ln in lines[start + 1:end] if ln.strip() and not ln.lstrip().startswith("#")), None)
    indent = child[: len(child) - len(child.lstrip(" \t"))] if child else "  "
    if not lines[end - 1].endswith("\n"):
        lines[end - 1] += nl
    lines.insert(end, f"{indent}{line}{nl}")
    return "".join(lines)


def _set_key(root: Path, key: str, values: tuple[str, ...], value: str) -> list[CheckResult]:
    """Write only `diagrams.<key>` into `.zavisha/config.yml`; every other byte stays as it is.

    Refuses (nothing written) a bad value, a missing config, a `diagrams` block it cannot edit safely and a
    result that does not pass the config schema.
    """
    cid = "diagram.setup"
    path = Path(root) / ".zavisha" / "config.yml"
    if value not in values:
        return [_r(cid, CheckStatus.FAILED, f"diagrams.{key} must be {' or '.join(values)}, not '{value}'")]
    if not path.is_file():
        return [_r(cid, CheckStatus.FAILED, "no .zavisha/config.yml; run /zavisha:init first", path)]
    try:
        raw = path.read_bytes().decode("utf-8")
    except UnicodeDecodeError as exc:
        return [_r(cid, CheckStatus.FAILED, f"config is not UTF-8 text, nothing written: {exc}", path)]
    bom = "﻿" if raw.startswith("﻿") else ""  # kept as it is; the line match runs without it
    raw = raw[len(bom):]
    try:
        before = yaml.safe_load(raw) if raw.strip() else {}
    except yaml.YAMLError as exc:
        return [_r(cid, CheckStatus.FAILED, f"config is not valid YAML, nothing written: {exc}", path)]
    before = before if isinstance(before, dict) else {}
    text = _edit(raw, key, value, "diagrams" in before)
    if text is None:
        return [_r(cid, CheckStatus.FAILED, "the 'diagrams' block cannot be edited safely (flow style, quoted key "
                   "or more than one); nothing written", path)]
    try:
        after = yaml.safe_load(text)
    except yaml.YAMLError as exc:
        return [_r(cid, CheckStatus.FAILED, f"the edit would break the YAML, nothing written: {exc}", path)]
    expected = normalize_config(copy.deepcopy(before))
    block = expected.get("diagrams")
    expected["diagrams"] = {**(block if isinstance(block, dict) else {}), key: value}
    got = normalize_config(after) if isinstance(after, dict) else after
    if got != expected:
        return [_r(cid, CheckStatus.FAILED, f"the edit would change more than diagrams.{key}; nothing written",
                   path)]
    try:
        validate_config(got)
    except ConfigError as exc:
        return [_r(cid, CheckStatus.FAILED, f"{exc}; nothing written", path)]
    _atomic_write(path, bom + text)
    return [_r(cid, CheckStatus.PASSED, f"diagrams.{key} is {value}", path)]


def set_pictures(root: Path, value: str) -> list[CheckResult]:
    """Write only `diagrams.pictures` into `.zavisha/config.yml` (see `_set_key` for what is refused)."""
    return _set_key(root, "pictures", PICTURES_VALUES, value)


def set_sections(root: Path, value: str) -> list[CheckResult]:
    """Write only `diagrams.sections` into `.zavisha/config.yml` (see `_set_key` for what is refused)."""
    return _set_key(root, "sections", SECTIONS_VALUES, value)


def sections_mode(root: Path) -> str:
    """`required`, `suggested` or `off`; `suggested` for no config, no key or an invalid config."""
    try:
        return load_config(Path(root)).diagram_sections or "suggested"
    except ConfigError:
        return "suggested"
