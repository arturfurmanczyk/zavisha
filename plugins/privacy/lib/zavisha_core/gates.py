"""Gate B1: deterministic checks on knowledge and spec artifacts, plus the approved-version check.

B1 never calls a model. It combines the knowledge lint, structural spec checks, a ban on
unverifiable words in criteria (business-rules rows and requirement text) and a git-based check
that an approved artifact is not edited without a new version.
"""
from __future__ import annotations

import re
import subprocess
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import Callable, Iterable

from .artifact import Artifact, parse_artifact, parse_text, required_sections, validate_metadata
from .config import ConfigError, load_config
from .knowledge_checks import LAYER_FILES, TableRow, lint_knowledge, table_rows
from .results import CheckResult, CheckStatus
from .spec_engine import Requirement, SpecEngine, SpecReadError, get_engine, run_bounded, structural_checks
from .templates_spec import TEMPLATE_SECTIONS

FORBIDDEN_TERMS: dict[str, tuple[str, ...]] = {
    "en": ("fast", "quickly", "user-friendly", "intuitive", "optimal", "easy", "simple", "flexible",
           "robust", "seamless", "etc."),
    "pl": ("szybk", "intuicyjn", "optymaln", "łatw", "prost", "elastyczn", "wygodn", "itd."),
}
# en terms match whole words; terms of these languages match word prefixes (inflection).
PREFIX_LANGS = frozenset({"pl"})
DEFAULT_LANG = "en"
GIT_TIMEOUT_S = 30
VERSION_CHECK = "b1.version-bump"
TERM_CHECK = "b1.forbidden-term"

_FENCE_RE = re.compile(r"^\s*(```|~~~)")
_INLINE_CODE_RE = re.compile(r"(`+).+?\1")
_HEADING_RE = re.compile(r"^ {0,3}(#{1,6})\s")
_patterns: dict[str, re.Pattern] = {}


def _pattern(lang: str) -> re.Pattern:
    if lang not in _patterns:
        body = "|".join(re.escape(t) for t in sorted(FORBIDDEN_TERMS[lang], key=len, reverse=True))
        tail = "" if lang in PREFIX_LANGS else r"(?!\w)"
        _patterns[lang] = re.compile(rf"(?<!\w)(?:{body}){tail}", re.IGNORECASE)
    return _patterns[lang]


def _result(check_id: str, status: CheckStatus, message: str, location: str | None = None) -> CheckResult:
    return CheckResult(check_id, status, message, location)


def _language(lang: str) -> tuple[str, CheckResult | None]:
    if lang in FORBIDDEN_TERMS:
        return lang, None
    return DEFAULT_LANG, _result("b1.config", CheckStatus.UNVERIFIED,
                                 f"no forbidden-term list for language '{lang}'; using '{DEFAULT_LANG}'")


def _numbered_lines(text: str, start: int = 1) -> list[tuple[int, str]]:
    """(line number, text) of the lines outside fenced code."""
    out: list[tuple[int, str]] = []
    in_fence = False
    for number, line in enumerate(text.splitlines(), start=start):
        if _FENCE_RE.match(line):
            in_fence = not in_fence
        elif not in_fence:
            out.append((number, line))
    return out


def _terms_in(items: Iterable[tuple[int, str]], lang: str, path: Path) -> list[CheckResult]:
    pattern = _pattern(lang)
    hits = []
    for number, line in items:
        for m in pattern.finditer(_INLINE_CODE_RE.sub(" ", line)):
            hits.append(_result(TERM_CHECK, CheckStatus.FAILED,
                                f"'{m.group(0)}' cannot be verified; state a measurable criterion",
                                f"{path}:{number}"))
    return hits or [_result(TERM_CHECK, CheckStatus.PASSED, "no unverifiable terms", str(path))]


def check_forbidden_terms(text: str, lang: str, path: Path) -> list[CheckResult]:
    """Fail every line of `text` that uses an unverifiable word (fenced code and code spans are skipped)."""
    used, note = _language(lang)
    results = _terms_in(_numbered_lines(text), used, Path(path))
    return results + [note] if note else results


# --- version bump ------------------------------------------------------------------------------

def _git(root: Path, run: Callable, *args: str) -> tuple[subprocess.CompletedProcess | None, str | None]:
    """(process, None) or (None, reason) when git is missing, times out or cannot start."""
    cmd = ["git", "--no-optional-locks", "-C", str(root), "-c", "core.quotepath=false", *args]
    try:
        proc = run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace",
                   timeout=GIT_TIMEOUT_S)
    except FileNotFoundError:
        return None, "git is not installed"
    except subprocess.TimeoutExpired:
        return None, f"git timed out after {GIT_TIMEOUT_S} s"
    except (OSError, ValueError) as exc:
        return None, f"git could not run: {exc}"
    return proc, None


def _unverified(path: Path, reason: str) -> CheckResult:
    return _result(VERSION_CHECK, CheckStatus.UNVERIFIED, reason, str(path))


def check_version_bump(root: Path, path: Path, base: str = "HEAD", run: Callable = run_bounded) -> CheckResult:
    """An artifact approved at `base` must get a new `version` when its content changes."""
    root, path = Path(root), Path(path)
    current = parse_artifact(path)
    if isinstance(current, CheckResult):
        return current
    try:
        rel = path.resolve().relative_to(root.resolve()).as_posix()
    except ValueError:
        return _unverified(path, f"{path} is outside the project root")
    inside, reason = _git(root, run, "rev-parse", "--is-inside-work-tree")
    if inside is None:
        return _unverified(path, f"cannot compare with git: {reason}")
    if inside.returncode != 0 or inside.stdout.strip() != "true":
        return _unverified(path, "cannot compare with git: not a git repository")
    known, reason = _git(root, run, "rev-parse", "--verify", "--quiet", f"{base}^{{commit}}")
    if known is None:
        return _unverified(path, f"cannot compare with git: {reason}")
    if known.returncode != 0:
        return _unverified(path, f"cannot compare with git: base '{base}' is not a known commit")
    listed, reason = _git(root, run, "ls-tree", "--name-only", base, "--", f"./{rel}")
    if listed is None or listed.returncode != 0:
        return _unverified(path, f"cannot compare with git: {reason or 'git ls-tree failed'}")
    if not listed.stdout.strip():
        return _result(VERSION_CHECK, CheckStatus.PASSED, f"new file (absent at {base})", str(path))
    shown, reason = _git(root, run, "show", f"{base}:./{rel}")
    if shown is None or shown.returncode != 0:
        return _unverified(path, f"cannot compare with git: {reason or 'git show failed'}")
    baseline = parse_text(shown.stdout, path)
    if isinstance(baseline, CheckResult) or baseline.meta.get("status") != "approved":
        return _result(VERSION_CHECK, CheckStatus.PASSED, f"not approved at {base}", str(path))
    old, new = str(baseline.meta.get("version")), str(current.meta.get("version"))
    if old != new:
        return _result(VERSION_CHECK, CheckStatus.PASSED, f"version changed {old} -> {new}", str(path))
    if baseline.body == current.body:
        return _result(VERSION_CHECK, CheckStatus.PASSED, f"approved {old} unchanged", str(path))
    return _result(VERSION_CHECK, CheckStatus.FAILED,
                   f"content changed but version is still {old}; approved at {base}. "
                   "Bump the version and set status: draft until a human approves again", str(path))


# --- scope -------------------------------------------------------------------------------------

def _git_lines(root: Path, run: Callable, *args: str) -> tuple[list[str] | None, str | None]:
    proc, reason = _git(root, run, *args)
    if proc is None:
        return None, reason
    if proc.returncode != 0:
        tail = (proc.stderr or "").strip().splitlines()
        return None, tail[-1] if tail else f"git {args[0]} failed"
    return [n for n in proc.stdout.split("\0") if n], None


def _changed_files(root: Path, ref: str, run: Callable = run_bounded) -> tuple[set[Path], str | None]:
    """Files changed against `ref` (committed, staged, working tree, untracked), under `root`."""
    names: set[str] = set()
    for args in (("diff", "--name-only", "-z", "--relative", f"{ref}...HEAD"),
                 ("diff", "--name-only", "-z", "--relative", "HEAD"),
                 ("ls-files", "--others", "--exclude-standard", "-z")):
        lines, reason = _git_lines(root, run, *args)
        if lines is None:
            return set(), reason
        names.update(lines)
    base = Path(root).resolve()
    return {(base / n).resolve() for n in names}, None


@dataclass
class _Scope:
    root: Path
    knowledge: Path
    engine: SpecEngine | None
    change_dirs: dict[Path, str]

    def classify(self, path: Path) -> tuple[str, str | None] | None:
        if path.is_relative_to(self.knowledge):
            return "knowledge", None
        for directory, change in self.change_dirs.items():
            if path.is_relative_to(directory):
                return "change", change
        return None


def _settings(root: Path) -> tuple[str, str, list[CheckResult]]:
    try:
        cfg = load_config(root)
    except ConfigError as exc:
        return DEFAULT_LANG, "openspec", [_result("b1.config", CheckStatus.UNVERIFIED,
                                                  f"config unusable ({exc}); using defaults")]
    lang, note = _language(cfg.language)
    return lang, cfg.spec_engine, [note] if note else []


def _scope(root: Path, engine_name: str) -> tuple[_Scope, list[CheckResult]]:
    root = root.resolve()
    notes: list[CheckResult] = []
    engine: SpecEngine | None = None
    change_dirs: dict[Path, str] = {}
    try:
        engine = get_engine(engine_name)
    except (ValueError, NotImplementedError) as exc:
        notes.append(_result("b1.engine", CheckStatus.ERROR, str(exc)))
    if engine is not None and engine.detect(root):
        for change in engine.changes(root):
            change_dirs[engine.status_file(root, change).parent.resolve()] = change
    return _Scope(root, root / "knowledge", engine, change_dirs), notes


def _expand(root: Path, targets: Iterable[Path]) -> list[tuple[Path, bool]]:
    """(absolute path, explicit file) pairs; directories expand to their Markdown files."""
    out: list[tuple[Path, bool]] = []
    for target in targets:
        p = Path(target)
        p = (p if p.is_absolute() else root / p).resolve()
        if p.is_dir():
            out += [(f, False) for f in sorted(p.rglob("*.md")) if f.is_file()]
        else:
            out.append((p, True))
    return out


# --- per-artifact checks -----------------------------------------------------------------------

def _row_items(rows: list[TableRow]) -> dict[Path, list[tuple[int, str]]]:
    by_path: dict[Path, list[tuple[int, str]]] = {}
    for row in rows:
        header = [h.strip().lower() for h in row.header or []]
        skip = header.index("source") if "source" in header else -1
        text = " ".join(c for i, c in enumerate(row.cells) if i != 0 and i != skip)
        by_path.setdefault(row.path, []).append((row.line, text))
    return by_path


def _rule_terms(target: Path, lang: str) -> list[CheckResult]:
    results: list[CheckResult] = []
    for path, items in _row_items(table_rows(target, "business-rules")).items():
        results += _terms_in(items, lang, path)
    return results


def _requirement_items(req: Requirement, lines: list[str]) -> list[tuple[int, str]]:
    """Lines under a requirement heading (text and scenarios) up to the next heading of level 1-3."""
    body: list[str] = []
    in_fence = False
    for line in lines[req.line:]:
        if _FENCE_RE.match(line):
            in_fence = not in_fence
        elif not in_fence and (m := _HEADING_RE.match(line)) and len(m.group(1)) <= 3:
            break
        body.append(line)
    return _numbered_lines("\n".join(body), req.line + 1)


def _spec_checks(scope: _Scope, change: str, sources: set[Path] | None, lang: str) -> list[CheckResult]:
    engine = scope.engine
    try:
        reqs = engine.requirements(scope.root, change)
    except (ValueError, SpecReadError) as exc:
        location = getattr(exc, "path", None)
        return [_result("spec.read", CheckStatus.ERROR, str(exc), str(location) if location else None)]
    if sources is not None:
        reqs = [r for r in reqs if r.source.resolve() in sources]
    results = structural_checks(reqs)
    items: dict[Path, list[tuple[int, str]]] = {}
    for req in reqs:
        try:
            lines = req.source.read_text(encoding="utf-8").splitlines()
        except (OSError, UnicodeDecodeError) as exc:
            results.append(_result("spec.read", CheckStatus.ERROR, f"cannot read spec: {exc}", str(req.source)))
            continue
        items.setdefault(req.source, []).extend(_requirement_items(req, lines))
    for path, found in items.items():
        results += _terms_in(found, lang, path)
    return results


def _artifact_checks(root: Path, path: Path, base: str, layer: bool, lenient: bool) -> list[CheckResult]:
    """Metadata (layer files) and version-bump checks of one artifact; one error if it cannot be parsed.

    `lenient`: a file that does not start with frontmatter is skipped (a change proposal not yet approved).
    """
    if lenient:
        try:
            if not path.read_text(encoding="utf-8").lstrip("﻿").startswith("---"):
                return [_result(VERSION_CHECK, CheckStatus.SKIPPED, "no frontmatter: nothing approved", str(path))]
        except (OSError, UnicodeDecodeError):
            pass  # parse_artifact reports it as an error below
    art = parse_artifact(path)
    if isinstance(art, CheckResult):
        return [art]
    results: list[CheckResult] = []
    if layer:
        results += validate_metadata(art)
        results += required_sections(art, TEMPLATE_SECTIONS[path.stem])
    return results + [check_version_bump(root, path, base)]


def _full(scope: _Scope, lang: str, today: date, base: str) -> list[CheckResult]:
    results = lint_knowledge(scope.root, today)
    if scope.knowledge.is_dir():
        results += _rule_terms(scope.knowledge, lang)
        for name in LAYER_FILES:
            path = scope.knowledge / f"{name}.md"
            if path.is_file():
                art = parse_artifact(path)  # parse errors are already reported by lint_knowledge
                if isinstance(art, Artifact):
                    results.append(check_version_bump(scope.root, path, base))
    for change in scope.change_dirs.values():
        results += _spec_checks(scope, change, None, lang)
        status = scope.engine.status_file(scope.root, change)
        if status.is_file():
            results += _artifact_checks(scope.root, status.resolve(), base, layer=False, lenient=True)
    return results


def _restricted(scope: _Scope, files: list[tuple[Path, bool]], lang: str, base: str) -> list[CheckResult]:
    results: list[CheckResult] = []
    spec_sources: dict[str, set[Path]] = {}
    for path, explicit in files:
        where = scope.classify(path)
        if where is None:
            if explicit:
                results.append(_result("b1.scope", CheckStatus.ERROR,
                                       "not under knowledge/ or a spec change directory", str(path)))
            continue
        if not path.is_file():
            if explicit:
                results.append(_result("b1.scope", CheckStatus.ERROR, "file not found", str(path)))
            continue
        kind, change = where
        if kind == "knowledge":
            layer = path.parent == scope.knowledge and path.stem in LAYER_FILES and path.suffix == ".md"
            if path.suffix != ".md":
                continue
            if explicit or layer:
                found = _artifact_checks(scope.root, path, base, layer=layer, lenient=False)
                results += found
                if len(found) == 1 and found[0].status is CheckStatus.ERROR:
                    continue
            results += _rule_terms(path, lang)
        elif path.name == "spec.md":
            spec_sources.setdefault(change, set()).add(path)
        elif path == scope.engine.status_file(scope.root, change).resolve():
            results += _artifact_checks(scope.root, path, base, layer=False, lenient=not explicit)
        elif explicit:
            results.append(_result("b1.scope", CheckStatus.SKIPPED, "no B1 check applies to this file", str(path)))
    for change, sources in spec_sources.items():
        results += _spec_checks(scope, change, sources, lang)
    return results


def run_b1(root: Path, targets: list[Path] | None, changed_from: str | None,
           today: date | None = None, run: Callable = run_bounded) -> list[CheckResult]:
    """Run gate B1.

    No targets and no `changed_from`: the whole knowledge/ directory and every change of the spec
    engine, with the cross-file knowledge checks. With targets and/or `changed_from` only those files
    are checked (per-file checks: metadata, sections, forbidden terms, version bump, spec structure).
    The version-bump base is `changed_from`, else HEAD.
    """
    root = Path(root)
    lang, engine_name, results = _settings(root)
    scope, notes = _scope(root, engine_name)
    results += notes
    if scope.engine is None:
        return results
    base = changed_from or "HEAD"
    if targets is None and changed_from is None:
        return results + _full(scope, lang, today or date.today(), base)
    files: list[tuple[Path, bool]]
    if targets is not None:
        files = _expand(scope.root, targets)
    else:
        files = []
    if changed_from is not None:
        changed, reason = _changed_files(scope.root, changed_from, run)
        if reason is not None:
            return results + [_result("b1.changed-files", CheckStatus.UNVERIFIED,
                                      f"cannot list files changed from '{changed_from}': {reason}")]
        if targets is None:
            files = [(p, False) for p in sorted(changed)]
        else:
            files = [(p, e) for p, e in files if p in changed]
    return results + _restricted(scope, files, lang, base)
