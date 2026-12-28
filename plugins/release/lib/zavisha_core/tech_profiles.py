"""Technology profiles and a deterministic code inventory for the architect.

Files matching `SECRET_PATTERNS` are never read or printed by architect scripts and skills; an
inventory lists them only as excluded (path without content). Every file read goes through `_read`,
which refuses secret paths and symlinks.
"""
from __future__ import annotations

import json
import os
import re
import tomllib
import xml.etree.ElementTree as ET
from dataclasses import asdict, dataclass, field
from fnmatch import fnmatchcase
from pathlib import Path

SECRET_PATTERNS: tuple[str, ...] = (
    ".env", ".env.*",
    "app/etc/env.php",
    "auth.json",
    "*.pem", "*.key", "*.p12", "*.pfx",
    "id_rsa*",
    "secrets.*",
    "credentials*",
    "*.tfstate",
)


def is_secret_path(rel: str) -> bool:
    r"""True when the path, its basename or one of its directory names matches `SECRET_PATTERNS`.

    Matching is case-insensitive and treats `\` and `/` alike; a pattern with a slash also matches at
    the end of a longer path (`shop/app/etc/env.php`)."""
    path = rel.replace("\\", "/").strip().lower()
    parts = [p for p in path.split("/") if p and p != "."]
    if not parts:
        return False
    joined = "/".join(parts)
    for pattern in SECRET_PATTERNS:
        if "/" in pattern:
            if joined == pattern or joined.endswith("/" + pattern):
                return True
        elif any(fnmatchcase(part, pattern) for part in parts):
            return True
    return False


SKIP_DIRS = (".git", "node_modules", "vendor", "generated", "var", "pub/static", "dist", "build", ".venv",
             "__pycache__")

_PY_INTEGRATIONS = re.compile(r"^(requests|httpx|boto3|psycopg\w*|sqlalchemy|redis|kafka[\w-]*|celery|stripe)$", re.I)
_JS_INTEGRATIONS = re.compile(r"^(axios|pg|mysql2|redis|kafkajs|@aws-sdk/.+|stripe|prisma|mongoose)$")


@dataclass
class Module:
    name: str
    path: str
    kind: str
    depends_on: list[str]
    evidence: str


@dataclass
class Inventory:
    profiles: list[str]
    modules: list[Module]
    entry_points: list[str]
    integrations: list[str]
    data_stores: list[str]
    excluded: list[str]
    truncated: bool
    notes: list[str] = field(default_factory=list)

    def to_dict(self) -> dict:
        return asdict(self)


def _is_link_or_junction(path: Path) -> bool:
    """Symlink, or a Windows junction / other reparse point (os.path.islink misses junctions)."""
    if os.path.islink(path):
        return True
    try:
        attrs = os.lstat(path).st_file_attributes  # Windows only
    except (OSError, AttributeError):
        return False
    return bool(attrs & 0x400)  # FILE_ATTRIBUTE_REPARSE_POINT


def _inside_junction(root: Path, rel: str) -> bool:
    cur = Path(root)
    for part in rel.replace("\\", "/").split("/")[:-1]:
        cur = cur / part
        if _is_link_or_junction(cur):
            return True
    return False


def _read(root: Path, rel: str) -> str | None:
    """The single read helper: never opens a secret path or a symlink."""
    if is_secret_path(rel):
        return None
    path = Path(root) / rel
    if _is_link_or_junction(path) or _inside_junction(Path(root), rel):
        return None
    try:
        return path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return None


def _walk(root: Path, max_files: int, links: list[str] | None = None) -> tuple[list[str], list[str], bool]:
    """(files, excluded secret files, truncated); prunes SKIP_DIRS in place and counts visited files.

    Directories and files that are links or other reparse points (junctions, OneDrive placeholders) are never
    followed or read; when `links` is given their relative paths are appended to it."""
    root = Path(root)
    files: list[str] = []
    excluded: list[str] = []
    visited = 0
    skip_names = {d for d in SKIP_DIRS if "/" not in d}
    skip_paths = {d for d in SKIP_DIRS if "/" in d}
    for dirpath, dirnames, filenames in os.walk(root):
        reldir = os.path.relpath(dirpath, root).replace("\\", "/")
        reldir = "" if reldir == "." else reldir
        kept = []
        for d in sorted(dirnames):
            rel_d = f"{reldir}/{d}" if reldir else d
            if d in skip_names or rel_d in skip_paths:
                continue
            if _is_link_or_junction(Path(dirpath) / d):
                if links is not None:
                    links.append(rel_d)
                continue
            kept.append(d)
        dirnames[:] = kept
        for name in sorted(filenames):
            visited += 1
            if visited > max_files:
                return files, sorted(excluded), True
            rel = f"{reldir}/{name}" if reldir else name
            if links is not None and not is_secret_path(rel) and _is_link_or_junction(Path(dirpath) / name):
                links.append(rel)
            (excluded if is_secret_path(rel) else files).append(rel)
    return files, sorted(excluded), False


def _json(root: Path, rel: str, notes: list[str]) -> dict | None:
    text = _read(root, rel)
    if text is None:
        return None
    try:
        data = json.loads(text)
    except ValueError:
        notes.append(f"{rel}: not valid JSON, skipped")
        return None
    return data if isinstance(data, dict) else None


def _toml(root: Path, rel: str, notes: list[str]) -> dict | None:
    text = _read(root, rel)
    if text is None:
        return None
    try:
        return tomllib.loads(text)
    except tomllib.TOMLDecodeError:
        notes.append(f"{rel}: not valid TOML, skipped")
        return None


def _xml(root: Path, rel: str, notes: list[str]) -> tuple[ET.Element | None, str]:
    text = _read(root, rel)
    if text is None:
        return None, ""
    try:
        return ET.fromstring(text), text
    except ET.ParseError:
        notes.append(f"{rel}: not valid XML, skipped")
        return None, text


def _blank_xml_comments(text: str) -> str:
    return re.sub(r"<!--.*?-->", lambda m: re.sub(r"[^\n]", " ", m.group(0)), text, flags=re.S)


def _line_of(text: str, pattern: str, start: int = 0) -> int:
    """1-based line of the first regex match at or after offset `start` (1 when not found)."""
    m = re.compile(pattern, re.M).search(text, start)
    return text.count("\n", 0, m.start()) + 1 if m else 1


def _evidence(rel: str, text: str | None, pattern: str | None, start: int = 0) -> str:
    if text and pattern:
        return f"{rel}:{_line_of(text, pattern, start)}"
    return rel


def _depth(rel: str) -> int:
    return rel.count("/")


def _profiles_from(root: Path, files: list[str]) -> list[str]:
    notes: list[str] = []
    fset = set(files)
    found: list[str] = []
    magento = "app/etc/di.xml" in fset
    if not magento and "composer.json" in fset:
        data = _json(root, "composer.json", notes) or {}
        reqs = {**(data.get("require") or {}), **(data.get("require-dev") or {})}
        magento = any(str(k).startswith("magento/") for k in reqs)
    if magento:
        found.append("magento2")
    if any(f in fset for f in ("pyproject.toml", "setup.py")) or any(
            "/" not in f and fnmatchcase(f, "requirements*.txt") for f in files):
        found.append("python")
    pkg = _json(root, "package.json", notes) if "package.json" in fset else None
    if "package.json" in fset:
        found.append("jsts")
    mono = (pkg is not None and "workspaces" in pkg) or any(
        f in fset for f in ("pnpm-workspace.yaml", "nx.json", "turbo.json"))
    if not mono:
        mono = sum(1 for f in files if f.endswith("pyproject.toml") and (f == "pyproject.toml" or f.endswith("/pyproject.toml"))
                   and _depth(f) <= 3) > 1
    if mono:
        found.append("monorepo")
    return found


def detect_profiles(root: Path, max_files: int = 20000) -> list[str]:
    files, _, _ = _walk(Path(root), max_files)
    return _profiles_from(Path(root), files)


def _dedupe(items: list[str]) -> list[str]:
    return sorted(set(items))


def _magento(root: Path, files: list[str], inv: Inventory) -> None:
    for rel in files:
        parts = rel.split("/")
        if len(parts) == 6 and parts[:2] == ["app", "code"] and parts[4:] == ["etc", "module.xml"]:
            elem, text = _xml(root, rel, inv.notes)
            if elem is None:
                continue
            mod = elem.find("module")
            if mod is None or not mod.get("name"):
                continue
            seq = [m.get("name") for m in mod.findall("./sequence/module") if m.get("name")]
            inv.modules.append(Module(mod.get("name"), "/".join(parts[:4]), "magento-module", seq,
                                      _evidence(rel, _blank_xml_comments(text), r"<module\b")))
        elif len(parts) == 6 and parts[:2] == ["app", "code"] and parts[4] == "etc":
            fname = parts[5]
            if fname == "webapi.xml":
                elem, _ = _xml(root, rel, inv.notes)
                if elem is not None:
                    for r in elem.iter("route"):
                        if r.get("url"):
                            inv.integrations.append(f"webapi {r.get('method', '').upper()} {r.get('url')}".replace("  ", " "))
            elif fnmatchcase(fname, "queue*.xml"):
                elem, _ = _xml(root, rel, inv.notes)
                if elem is not None:
                    for tag in ("queue", "consumer", "publisher", "topic"):
                        for e in elem.iter(tag):
                            name = e.get("name") or e.get("queue") or e.get("topic")
                            if name:
                                inv.integrations.append(f"queue {name}")
            elif fname == "db_schema.xml":
                elem, _ = _xml(root, rel, inv.notes)
                if elem is not None:
                    inv.data_stores.extend(f"table {t.get('name')}" for t in elem.iter("table") if t.get("name"))


def _python(root: Path, files: list[str], inv: Inventory) -> None:
    for rel in files:
        parts = rel.split("/")
        if parts[-1] == "__init__.py" and 2 <= len(parts) <= 3:
            pkg_parts = parts[:-1]
            name_parts = pkg_parts[1:] if pkg_parts[0] == "src" and len(pkg_parts) > 1 else pkg_parts
            inv.modules.append(Module(".".join(name_parts), "/".join(pkg_parts), "python-package", [], rel))
        elif parts[-1] == "pyproject.toml":
            data = _toml(root, rel, inv.notes)
            if data is None:
                continue
            text = _read(root, rel)
            project = data.get("project") or {}
            sec = re.search(r"^\s*\[project\.scripts\]", text or "", re.M)
            for name, target in (project.get("scripts") or {}).items():
                key = re.escape(str(name))
                ev = _evidence(rel, text, r"^\s*[\"']?" + key + r"[\"']?\s*=", sec.end() if sec else 0)
                inv.entry_points.append(f"{name} = {target} ({ev})")
            for dep in project.get("dependencies") or []:
                m = re.match(r"[A-Za-z0-9_.-]+", str(dep))
                if m and _PY_INTEGRATIONS.match(m.group(0)):
                    inv.integrations.append(m.group(0).lower())
        elif len(parts) == 1 and fnmatchcase(rel, "requirements*.txt"):
            text = _read(root, rel) or ""
            for line in text.splitlines():
                m = re.match(r"\s*([A-Za-z0-9_.-]+)", line)
                if m and not line.lstrip().startswith("#") and _PY_INTEGRATIONS.match(m.group(1)):
                    inv.integrations.append(m.group(1).lower())


def _workspace_patterns(root: Path, files: list[str], inv: Inventory) -> list[str]:
    pats: list[str] = []
    pkg = _json(root, "package.json", inv.notes) if "package.json" in files else None
    ws = (pkg or {}).get("workspaces")
    if isinstance(ws, dict):
        ws = ws.get("packages")
    if isinstance(ws, list):
        pats.extend(str(w) for w in ws)
    if "pnpm-workspace.yaml" in files:
        for line in (_read(root, "pnpm-workspace.yaml") or "").splitlines():
            m = re.match(r"\s*-\s*['\"]?([^'\"#\s]+)", line)
            if m:
                pats.append(m.group(1))
    return [p.strip("/").removeprefix("./") for p in pats]


def _flatten_strings(value) -> list[str]:
    if isinstance(value, str):
        return [value]
    if isinstance(value, dict):
        return [s for v in value.values() for s in _flatten_strings(v)]
    if isinstance(value, list):
        return [s for v in value for s in _flatten_strings(v)]
    return []


def _jsts(root: Path, files: list[str], inv: Inventory) -> None:
    pats = _workspace_patterns(root, files, inv)
    pkgs = [f for f in files if f == "package.json" or f.endswith("/package.json")]
    data: dict[str, tuple[str, dict, str | None]] = {}
    for rel in pkgs:
        d = _json(root, rel, inv.notes)
        if d is not None:
            data[rel] = (rel, d, _read(root, rel))
    ws_names = {d.get("name") for rel, (_, d, _) in data.items()
                if rel != "package.json" and d.get("name")
                and any(fnmatchcase(rel[: -len("/package.json")], p) for p in pats)}
    for rel, (_, d, text) in data.items():
        is_root = rel == "package.json"
        pdir = "" if is_root else rel[: -len("/package.json")]
        deps = {**(d.get("dependencies") or {}), **(d.get("devDependencies") or {}),
                **(d.get("peerDependencies") or {})}
        for dep in deps:
            if _JS_INTEGRATIONS.match(dep):
                inv.integrations.append(dep)
        prefix = f"{pdir}/" if pdir else ""
        for key in ("main", "bin", "exports"):
            for target in _flatten_strings(d.get(key)):
                needle = '"' + key + r'"\s*:'
                shown = target.removeprefix("./")
                inv.entry_points.append(f"{prefix}{shown} ({_evidence(rel, text, needle)})")
        if not is_root and d.get("name") and any(fnmatchcase(pdir, p) for p in pats):
            inv.modules.append(Module(d["name"], pdir, "js-workspace",
                                      sorted(n for n in deps if n in ws_names and n != d["name"]),
                                      _evidence(rel, text, r'"name"\s*:')))


def inventory(root: Path, max_files: int = 20000) -> Inventory:
    root = Path(root)
    links: list[str] = []
    files, excluded, truncated = _walk(root, max_files, links)
    inv = Inventory(_profiles_from(root, files), [], [], [], [], excluded, truncated)
    if links:
        inv.notes.append(f"{len(links)} path(s) behind links or reparse points (symlinks, junctions, OneDrive "
                         "placeholders) were not read or followed")
    if "magento2" in inv.profiles:
        _magento(root, files, inv)
    if "python" in inv.profiles:
        _python(root, files, inv)
    if "jsts" in inv.profiles:
        _jsts(root, files, inv)
    inv.modules.sort(key=lambda m: (m.kind, m.path))
    inv.entry_points = _dedupe(inv.entry_points)
    inv.integrations = _dedupe(inv.integrations)
    inv.data_stores = _dedupe(inv.data_stores)
    inv.notes = _dedupe(inv.notes)
    return inv
