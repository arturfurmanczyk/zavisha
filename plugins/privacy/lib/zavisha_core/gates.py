"""Gate B1: deterministic checks on knowledge and spec artifacts, plus the approved-version check.

B1 never calls a model. It combines the knowledge lint, structural spec checks, a ban on
unverifiable words in criteria (business-rules rows and requirement text) and a git-based check
that an approved artifact is not edited without a new version.

The version check is the only detector of silent edits to approved files, so it never reports
`passed` or `skipped` for an edit it could not verify:
- the baseline is a commit (HEAD, or the merge base with `--changed-from`);
- content = body plus every frontmatter key except `status`, `version`, `verified_by` (the keys the
  approval module writes);
- an approved artifact that lost its frontmatter fails; one that was deleted is `unverified`
  ("confirm with a human"); an unparsable baseline is `unverified`;
- a renamed file (`git diff -M`, working tree against the baseline) is compared with its old path;
- approving an OpenSpec change covers its whole directory: any added, modified or deleted file in
  the change directory without a new proposal version fails.

Known limitations: copy detection is not implemented, and a rename that git does not see (the new
file is untracked and not staged) shows up as a deleted approved file, hence `unverified`.
"""
from __future__ import annotations

import hashlib
import re
import subprocess
from dataclasses import dataclass, replace
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Callable, Iterable

from .analysis_spec import artifact_type
from .artifact import Artifact, parse_artifact, parse_text, required_sections, validate_metadata
from .changes import check_problem_goal
from .config import ConfigError, WorkshopConfig, load_config
from .diagram_host import host_type, section_current
from .flag_checks import check_artifact_flags, check_change, check_register, check_unassigned
from .judge import (SEVERITIES, Finding, Judge, UnavailableJudge, findings_to_results, get_judge,
                    unavailable_reason, write_gate_report)
from .knowledge_checks import ID_RE, LAYER_FILES, TableRow, layer_legal_rows, lint_knowledge, table_rows
from .markdown_scan import FenceTracker
from .results import CheckResult, CheckStatus
from .signals import record_gate_findings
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
# Frontmatter keys the approval module writes; changing only these is not a content change.
APPROVAL_KEYS = frozenset({"status", "version", "verified_by"})

_INLINE_CODE_RE = re.compile(r"(`+).+?\1")
_HEADING_RE = re.compile(r"^ {0,3}(#{1,6})\s")
_BOM = "﻿"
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


def _numbered_lines(text: str, start: int = 1) -> tuple[list[tuple[int, str]], bool]:
    """((line number, text) of the lines outside fenced code, whether a fence was left unclosed)."""
    out: list[tuple[int, str]] = []
    fence = FenceTracker()
    for number, line in enumerate(text.splitlines(), start=start):
        if not fence.skip(line):
            out.append((number, line))
    return out, fence.unclosed


def _fence_note(path: Path) -> CheckResult:
    return _result("b1.fence", CheckStatus.UNVERIFIED,
                   "unclosed code fence: the rest of the file is treated as code and not scanned", str(path))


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
    lines, unclosed = _numbered_lines(text)
    results = _terms_in(lines, used, Path(path))
    if unclosed:
        results.append(_fence_note(Path(path)))
    return results + [note] if note else results


# --- git baseline ------------------------------------------------------------------------------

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


def _git_out(root: Path, run: Callable, *args: str) -> tuple[str | None, str | None]:
    """(stdout, None) or (None, reason) when git cannot run or exits non-zero."""
    proc, reason = _git(root, run, *args)
    if proc is None:
        return None, reason
    if proc.returncode != 0:
        tail = (proc.stderr or "").strip().splitlines()
        return None, tail[-1] if tail else f"git {args[0]} failed"
    return proc.stdout, None


def _name_status(output: str) -> list[tuple[str, list[str]]]:
    """Parse `git diff --name-status -z`: [(status letter, [path] or [old, new])]."""
    tokens = [t for t in output.split("\0") if t]
    entries: list[tuple[str, list[str]]] = []
    i = 0
    while i < len(tokens):
        status = tokens[i]
        width = 2 if status[0] in "RC" else 1
        entries.append((status[0], tokens[i + 1:i + 1 + width]))
        i += 1 + width
    return entries


def _unverified(path: Path, reason: str) -> CheckResult:
    return _result(VERSION_CHECK, CheckStatus.UNVERIFIED, reason, str(path))


def _has_frontmatter(text: str) -> bool:
    return text.lstrip(_BOM).startswith("---")


class _Baseline:
    """The commit approved artifacts are compared with, and the renames since then."""

    def __init__(self, root: Path, ref: str, run: Callable, merge: bool = False):
        self.root = Path(root).resolve()
        self.ref, self.run = ref, run
        self.commit: str | None = None
        self.label = ref                     # how messages name the baseline
        self.error: str | None = None
        self.renames: dict[str, str] = {}    # current relative path -> path at the baseline
        self._open(merge)

    def _open(self, merge: bool) -> None:
        inside, reason = _git(self.root, self.run, "rev-parse", "--is-inside-work-tree")
        if inside is None:
            self.error = reason
            return
        if inside.returncode != 0 or inside.stdout.strip() != "true":
            self.error = "not a git repository"
            return
        known, reason = _git_out(self.root, self.run, "rev-parse", "--verify", "--quiet", f"{self.ref}^{{commit}}")
        if known is None:
            self.error = f"base '{self.ref}' is not a known commit"
            return
        self.commit = known.strip()
        if merge:
            base, reason = _git_out(self.root, self.run, "merge-base", self.ref, "HEAD")
            if base is None or not base.strip():
                self.commit = None
                self.error = (f"no merge base between '{self.ref}' and HEAD "
                              "(shallow clone or unrelated history)")
                return
            self.commit = base.split()[0]
            self.label = f"merge-base of {self.ref} ({self.commit[:7]})"
        diff, reason = _git_out(self.root, self.run, "diff", "-M", "--name-status", "-z", "--relative", self.commit)
        if diff is None:
            self.commit, self.error = None, f"cannot detect renames: {reason}"
            return
        for status, paths in _name_status(diff):
            if status == "R":
                self.renames[paths[1]] = paths[0]

    def _rel(self, path: Path) -> str | None:
        try:
            return Path(path).resolve().relative_to(self.root).as_posix()
        except ValueError:
            return None

    def text_at(self, rel: str) -> tuple[str, str]:
        """("ok", text) | ("absent", "") | ("error", reason) for `rel` at the baseline commit."""
        listed, reason = _git_out(self.root, self.run, "ls-tree", "--name-only", self.commit, "--", f"./{rel}")
        if listed is None:
            return "error", reason or "git ls-tree failed"
        if not listed.strip():
            return "absent", ""
        shown, reason = _git_out(self.root, self.run, "show", f"{self.commit}:./{rel}")
        if shown is None:
            return "error", reason or "git show failed"
        return "ok", shown

    def _approved_at_base(self, text: str, path: Path) -> tuple[str, Artifact | None]:
        """("approved", artifact) | ("draft", None) | ("unknown", None)."""
        art = parse_text(text, path)
        if isinstance(art, Artifact):
            return ("approved", art) if art.meta.get("status") == "approved" else ("draft", None)
        return ("unknown", None) if _has_frontmatter(text) else ("draft", None)

    def changed_in_dir(self, directory: Path, exclude: str) -> tuple[list[str], str | None]:
        """Files added, modified, deleted or renamed in `directory` since the baseline, minus `exclude`."""
        rel = self._rel(directory)
        if rel is None:
            return [], "change directory is outside the project root"
        diff, reason = _git_out(self.root, self.run, "diff", "-M", "--name-status", "-z", "--relative",
                                self.commit, "--", f"./{rel}")
        if diff is None:
            return [], reason
        untracked, reason = _git_out(self.root, self.run, "ls-files", "--others", "--exclude-standard", "-z",
                                     "--", f"./{rel}")
        if untracked is None:
            return [], reason
        names = {p for _, paths in _name_status(diff) for p in paths}
        names.update(n for n in untracked.split("\0") if n)
        names.discard(exclude)
        names.discard(self.renames.get(exclude, exclude))
        return sorted(names), None

    def check(self, path: Path, *, lenient: bool = False, change_dir: Path | None = None) -> CheckResult:
        """Version check of one artifact.

        `lenient`: a file without frontmatter that was not approved at the baseline is `skipped`
        (a proposal or note that never had metadata) instead of an `error`.
        `change_dir`: set for an OpenSpec status file; its directory is covered by the approval.
        """
        path = Path(path)
        if not path.is_file():
            return self.check_missing(path) or _result("artifact.parse", CheckStatus.ERROR,
                                                       "file not found", str(path))
        current = parse_artifact(path)
        if self.error:
            if isinstance(current, CheckResult) and not lenient:
                return current
            return _unverified(path, f"cannot compare with git: {self.error}")
        rel = self._rel(path)
        if rel is None:
            return _unverified(path, f"{path} is outside the project root")
        old_rel = self.renames.get(rel, rel)
        state, text = self.text_at(old_rel)
        if state == "error":
            return _unverified(path, f"cannot compare with git: {text}")
        kind, base_art = (self._approved_at_base(text, path) if state == "ok" else ("absent", None))
        if isinstance(current, CheckResult):
            if kind == "approved":
                return _result(VERSION_CHECK, CheckStatus.FAILED,
                               f"approved artifact lost its frontmatter or it no longer parses ({self.label} "
                               "had it approved); restore it and bump the version", str(path))
            if kind == "unknown":
                return _unverified(path, "the baseline frontmatter does not parse; approval state unknown")
            if lenient and not _has_frontmatter(path.read_text(encoding="utf-8", errors="replace")):
                return _result(VERSION_CHECK, CheckStatus.SKIPPED, "no frontmatter: nothing approved", str(path))
            return current
        if kind == "absent":
            return _result(VERSION_CHECK, CheckStatus.PASSED, f"new file (absent at {self.label})", str(path))
        if kind == "unknown":
            return _unverified(path, "the baseline frontmatter does not parse; approval state unknown")
        if kind == "draft":
            return _result(VERSION_CHECK, CheckStatus.PASSED, f"not approved at {self.label}", str(path))
        old, new = str(base_art.meta.get("version")), str(current.meta.get("version"))
        if old != new:
            return _result(VERSION_CHECK, CheckStatus.PASSED, f"version changed {old} -> {new}", str(path))
        changed: list[str] = []
        if base_art.body != current.body:
            changed.append("body")
        keys = (set(base_art.meta) | set(current.meta)) - APPROVAL_KEYS
        changed += [f"frontmatter '{k}'" for k in sorted(keys) if base_art.meta.get(k) != current.meta.get(k)]
        if change_dir is not None:
            files, reason = self.changed_in_dir(change_dir, rel)
            if reason:
                return _unverified(path, f"cannot compare the change directory with git: {reason}")
            changed += [f"file {name}" for name in files]
        if changed:
            return _result(VERSION_CHECK, CheckStatus.FAILED,
                           f"approved version {old} changed without a new version ({', '.join(changed)}). "
                           "Bump the version and set status: draft until a human approves again", str(path))
        return _result(VERSION_CHECK, CheckStatus.PASSED, f"approved {old} unchanged", str(path))

    def check_missing(self, path: Path) -> CheckResult | None:
        """`unverified` when a file that does not exist now was approved at the baseline, else None."""
        if self.error or self.commit is None:
            return None
        rel = self._rel(path)
        if rel is None:
            return None
        state, text = self.text_at(self.renames.get(rel, rel))
        if state == "error":
            return _unverified(path, f"cannot compare with git: {text}")
        if state == "ok" and self._approved_at_base(text, path)[0] in ("approved", "unknown"):
            return _unverified(path, "approved artifact deleted - confirm with a human")
        return None

    def deleted(self, scope: "_Scope") -> list[CheckResult]:
        """Approved artifacts of the baseline that are gone; renamed ones are checked at their new path."""
        if self.error:
            return []
        out, reason = _git_out(self.root, self.run, "ls-tree", "-r", "--name-only", "-z", self.commit, "--",
                               f"./{scope.knowledge.name}", f"./{scope.changes_rel}")
        if out is None:
            return [_unverified(self.root, f"cannot list approved artifacts at {self.label} "
                                           f"to look for deleted ones: {reason}")]
        results: list[CheckResult] = []
        moved = {old: new for new, old in self.renames.items()}
        for name in (out or "").split("\0"):
            if not name.endswith(".md") or not scope.is_candidate(name):
                continue
            current = self.root / moved.get(name, name)
            if current.exists():
                if name in moved and scope.classify(current.resolve()) is None:
                    results.append(self.check(current))      # moved out of scope, e.g. archived
                continue
            found = self.check_missing(self.root / name)
            if found:
                results.append(found)
        return results

    def changed_files(self) -> tuple[set[Path], str | None]:
        """Files changed since the baseline (committed, staged, working tree, untracked) under the root."""
        names: set[str] = set()
        for args in (("diff", "--name-only", "--no-renames", "-z", "--relative", self.commit),
                     ("ls-files", "--others", "--exclude-standard", "-z")):
            out, reason = _git_out(self.root, self.run, *args)
            if out is None:
                return set(), reason
            names.update(n for n in out.split("\0") if n)
        return {(self.root / n).resolve() for n in names}, None


def check_version_bump(root: Path, path: Path, base: str = "HEAD", run: Callable = run_bounded) -> CheckResult:
    """An artifact approved at `base` must get a new `version` when its content changes."""
    return _Baseline(root, base, run).check(path)


# --- scope -------------------------------------------------------------------------------------

RECORDS_REL = ".zavisha/changes"   # change records of changes without a spec engine
RECORD_NAME = "change.md"


@dataclass
class _Scope:
    root: Path
    knowledge: Path
    engine: SpecEngine | None
    change_dirs: dict[Path, str]
    changes_rel: str = "openspec/changes"
    status_name: str = "proposal.md"

    def classify(self, path: Path) -> tuple[str, str | None] | None:
        if path.is_relative_to(self.knowledge):
            return "knowledge", None
        if path.name == RECORD_NAME and path.parent.parent == self.root / RECORDS_REL:
            return "record", None
        for directory, change in self.change_dirs.items():
            if path.is_relative_to(directory):
                return "change", change
        return None

    def is_candidate(self, rel: str) -> bool:
        """Baseline file that can carry approval: a knowledge Markdown file or a change status file."""
        p = Path(rel)
        if p.parts and p.parts[0] == self.knowledge.name:
            return True
        if p.name == RECORD_NAME and p.parent.parent.as_posix() == RECORDS_REL:
            return True
        return p.name == self.status_name and p.parent.parent.as_posix() == self.changes_rel \
            and p.parent.name != "archive"

    def directory_of(self, change: str) -> Path:
        return next(d for d, c in self.change_dirs.items() if c == change)

    def status_file(self, change: str) -> Path:
        return self.engine.status_file(self.root, change).resolve()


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
    scope = _Scope(root, root / "knowledge", None, {})
    try:
        scope.engine = get_engine(engine_name)
    except (ValueError, NotImplementedError) as exc:
        notes.append(_result("b1.engine", CheckStatus.ERROR, str(exc)))
        return scope, notes
    engine = scope.engine
    for probe_id in ("probe", "000-probe"):   # an id valid for the engine; Spec Kit needs a NNN- prefix
        try:
            probe = engine.status_file(root, probe_id)
            scope.status_name = probe.name
            scope.changes_rel = probe.parent.parent.resolve().relative_to(root).as_posix()
            break
        except ValueError:
            continue
    if engine.detect(root):
        for change in engine.changes(root):
            scope.change_dirs[engine.status_file(root, change).parent.resolve()] = change
    return scope, notes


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

def _row_items(rows: list[TableRow]) -> list[tuple[int, str]]:
    items = []
    for row in rows:
        header = [h.strip().lower() for h in row.header or []]
        skip = header.index("source") if "source" in header else -1
        first = 1 if row.cells and ID_RE.fullmatch(row.cells[0]) else 0
        items.append((row.line, " ".join(c for i, c in enumerate(row.cells) if i >= first and i != skip)))
    return items


def _rule_terms(target: Path, lang: str) -> list[CheckResult]:
    """Forbidden terms in every business-rules table row of a file or of every .md under a directory."""
    target = Path(target)
    paths = sorted(p for p in target.rglob("*.md") if p.is_file()) if target.is_dir() else [target]
    results: list[CheckResult] = []
    for path in paths:
        rows = table_rows(path, "business-rules")
        if rows:
            results += _terms_in(_row_items(rows), lang, path)
        try:
            tracker = FenceTracker()
            for line in path.read_text(encoding="utf-8").splitlines():
                tracker.skip(line)
        except (OSError, UnicodeDecodeError):
            continue
        if tracker.unclosed:
            results.append(_fence_note(path))
    return results


def _requirement_items(req: Requirement, lines: list[str]) -> tuple[list[tuple[int, str]], bool]:
    """The requirement heading and the lines under it (text and scenarios) up to the next heading of
    level 1-3, as (line number, text) outside fenced code, and whether a fence was left unclosed."""
    if req.scan:    # the engine named the exact ranges (fenced lines were already left out by its parser)
        found: list[tuple[int, str]] = []
        for first, last in req.scan:
            found += _numbered_lines("\n".join(lines[first - 1:last]), first)[0]
        return found, False
    body: list[str] = []
    fence = FenceTracker()
    for index, line in enumerate(lines[req.line - 1:]):
        if index and not fence.skip(line) and (m := _HEADING_RE.match(line)) and len(m.group(1)) <= 3:
            break
        if index == 0:
            fence.skip(line)
        body.append(line)
    return _numbered_lines("\n".join(body), req.line)


def _spec_checks(scope: _Scope, change: str, sources: set[Path] | None, lang: str) -> list[CheckResult]:
    try:
        reqs = scope.engine.requirements(scope.root, change)
    except (ValueError, SpecReadError) as exc:
        location = getattr(exc, "path", None)
        return [_result("spec.read", CheckStatus.ERROR, str(exc), str(location) if location else None)]
    if sources is not None:
        reqs = [r for r in reqs if r.source.resolve() in sources]
    results = structural_checks(reqs)
    items: dict[Path, list[tuple[int, str]]] = {}
    unclosed: set[Path] = set()
    for req in reqs:
        try:
            lines = req.source.read_text(encoding="utf-8").splitlines()
        except (OSError, UnicodeDecodeError) as exc:
            results.append(_result("spec.read", CheckStatus.ERROR, f"cannot read spec: {exc}", str(req.source)))
            continue
        found, open_fence = _requirement_items(req, lines)
        seen = items.setdefault(req.source, [])
        seen.extend(item for item in found if item not in seen)   # scenarios may be linked to several FRs
        if open_fence:
            unclosed.add(req.source)
    for path, found in items.items():
        results += _terms_in(found, lang, path)
        if path in unclosed:
            results.append(_fence_note(path))
    return results


def _artifact_checks(ctx: _Baseline, path: Path, layer: bool, lenient: bool,
                     change_dir: Path | None = None) -> list[CheckResult]:
    """Metadata (layer files) and version checks of one artifact. An artifact that cannot be parsed
    yields only the version check's verdict (an error, or a failure when it was approved)."""
    if isinstance(parse_artifact(path), CheckResult):
        return [ctx.check(path, lenient=lenient, change_dir=change_dir)]
    results: list[CheckResult] = []
    if layer:
        art = parse_artifact(path)
        results += validate_metadata(art)
        results += required_sections(art, TEMPLATE_SECTIONS[path.stem])
    return results + [ctx.check(path, lenient=lenient, change_dir=change_dir)]


def _analysis_checks(root: Path, path: Path, lang: str) -> list[CheckResult]:
    """Analysis or architect checks for a knowledge file whose `artifact` field names such a type (with
    `diagram.section-current` of a diagram host); `diagram.section-current` alone for `knowledge/domain.md`, a layer
    file that hosts the domain diagrams; no results otherwise. Never draws."""
    from .analysis_checks import check_artifact  # imported late: analysis_checks uses this module's term helper
    from .architecture_checks import check_arch_artifact  # same reason
    from .architecture_spec import architecture_type
    from .estimate_checks import check_estimate_artifact  # imported late like the two above
    from .estimate_spec import ESTIMATE_ARTIFACTS
    art = parse_artifact(path)
    if isinstance(art, CheckResult):
        return []
    if isinstance(art.meta.get("artifact"), str) and art.meta.get("artifact") in ESTIMATE_ARTIFACTS:
        return check_estimate_artifact(art, root, lang)
    if art.meta.get("artifact") == "rfp":
        from .rfp_checks import check_request  # imported late, as for estimates
        return check_request(art, root, lang)
    if art.meta.get("artifact") == "offer":
        from .offer_checks import check_offer  # imported late, as for estimates
        return check_offer(art, root, lang)
    if art.meta.get("artifact") == "work-log":
        from .work_log_checks import check_work_log  # imported late, as for estimates
        return check_work_log(art, root, lang)
    if art.meta.get("artifact") in ("diagram", "diagram-sketch"):
        from .diagram_spec import check_diagram_artifact  # imported late like the two above
        return check_diagram_artifact(art, root)
    if artifact_type(art) is not None:
        return check_artifact(art, root, lang)
    if architecture_type(art) is not None:
        return check_arch_artifact(art, root, lang)
    if host_type(art) == "domain":
        return section_current(art, root)
    return []


def _record_checks(ctx: _Baseline, path: Path, lenient: bool) -> list[CheckResult]:
    """A change record (`.zavisha/changes/<dir>/change.md`): frontmatter fields, its problem-and-goal
    section (`change.problem-goal`) and the version check. It has no layer sections and no business rules to
    scan."""
    art = parse_artifact(path)
    results = [] if isinstance(art, CheckResult) else validate_metadata(art) + check_problem_goal(art)
    return results + [ctx.check(path, lenient=lenient)]


def _add_unique(results: list[CheckResult], rows: Iterable[CheckResult]) -> None:
    """Append `rows` that are not already in `results` (flag rows may be reached by several paths)."""
    for row in rows:
        if row not in results:
            results.append(row)


def _new_flag_rows(results: list[CheckResult], rows: list[CheckResult]) -> list[CheckResult]:
    """`rows` without the rows about the flag register already reported (`flags.register`, and `legal.decision`,
    which reads its reasons for every file); rows of other checks are never dropped."""
    return [r for r in rows if r.check_id not in ("flags.register", "legal.decision") or r not in results]


def _flag_rows(root: Path, target: Path, explicit: bool) -> list[CheckResult]:
    """Register and change checks of one change record or spec status file."""
    rows = check_register(root) + check_change(root, target)
    return [r for r in rows if explicit or r.status is not CheckStatus.SKIPPED]


def _full(scope: _Scope, lang: str, today: date, ctx: _Baseline) -> list[CheckResult]:
    results = lint_knowledge(scope.root, today)
    if scope.knowledge.is_dir():
        results += _rule_terms(scope.knowledge, lang)
        for path in sorted(p for p in scope.knowledge.rglob("*.md") if p.is_file()):
            found = ctx.check(path, lenient=True)
            if found.status is not CheckStatus.SKIPPED and found not in results:
                results.append(found)
            results += _new_flag_rows(results, _analysis_checks(scope.root, path, lang))
    for directory, change in scope.change_dirs.items():
        results += _spec_checks(scope, change, None, lang)
        status = scope.status_file(change)
        if status.is_file():
            results += _artifact_checks(ctx, status, layer=False, lenient=True, change_dir=directory)
    for record in sorted((scope.root / RECORDS_REL).glob(f"*/{RECORD_NAME}")):
        if record.is_file():
            results += [r for r in _record_checks(ctx, record, lenient=True)
                        if r.status is not CheckStatus.SKIPPED]
            _add_unique(results, [r for r in check_change(scope.root, record)
                                  if r.status is not CheckStatus.SKIPPED and r.check_id != "flags.unassigned"
                                  and r.check_id != "flags.register"])
    _add_unique(results, check_register(scope.root))
    _add_unique(results, check_unassigned(scope.root))
    return results + ctx.deleted(scope)


def _out_of_scope(root: Path, path: Path) -> str:
    if path.suffix == ".md" and root / RECORDS_REL in path.parent.parents and path.name != RECORD_NAME:
        return f"only {RECORD_NAME} of a change record is checked, this file is a note"
    return "not under knowledge/, a spec change directory or a change record"


def _restricted(scope: _Scope, files: list[tuple[Path, bool]], lang: str, ctx: _Baseline,
                full_scan_deleted: bool) -> list[CheckResult]:
    results: list[CheckResult] = []
    spec_sources: dict[str, set[Path]] = {}
    touched: dict[str, bool] = {}        # change -> its status file was named explicitly
    for path, explicit in files:
        where = scope.classify(path)
        if where is None:
            if explicit:
                results.append(_result("b1.scope", CheckStatus.ERROR, _out_of_scope(scope.root, path), str(path)))
            continue
        kind, change = where
        if kind == "change":     # a deleted or moved file counts too: the approval covers the directory
            touched[change] = touched.get(change, False) or (explicit and path == scope.status_file(change))
        if not path.is_file():
            if explicit:
                results.append(ctx.check_missing(path) or _result("b1.scope", CheckStatus.ERROR,
                                                                  "file not found", str(path)))
            continue
        if kind == "record":
            results += [r for r in _record_checks(ctx, path, lenient=not explicit)
                        if explicit or r.status is not CheckStatus.SKIPPED]
            _add_unique(results, _flag_rows(scope.root, path, explicit))
            continue
        if kind == "knowledge":
            if path.suffix != ".md":
                continue
            layer = path.parent == scope.knowledge and path.stem in LAYER_FILES
            found = _artifact_checks(ctx, path, layer=layer, lenient=not explicit)
            found = [r for r in found if explicit or r.status is not CheckStatus.SKIPPED]
            results += found
            if any(r.status is CheckStatus.ERROR for r in found):
                continue
            results += _rule_terms(path, lang)
            results += _new_flag_rows(results, _analysis_checks(scope.root, path, lang))
            if layer:
                from .reference_checks import layer_reference_rows  # late: hooks import gates without yaml
                results += layer_reference_rows(path, scope.root)
                results += _new_flag_rows(results, layer_legal_rows(path, scope.root))
            _add_unique(results, check_artifact_flags(scope.root, path))
        else:
            if path.name == "spec.md":
                spec_sources.setdefault(change, set()).add(path)
    for change, sources in spec_sources.items():
        results += _spec_checks(scope, change, sources, lang)
    for change, named in touched.items():
        status = scope.status_file(change)
        if status.is_file():
            results += _artifact_checks(ctx, status, layer=False, lenient=not named,
                                        change_dir=scope.directory_of(change))
            _add_unique(results, _flag_rows(scope.root, status, named))
    return results + (ctx.deleted(scope) if full_scan_deleted else [])


def run_b1(root: Path, targets: list[Path] | None, changed_from: str | None,
           today: date | None = None, run: Callable = run_bounded) -> list[CheckResult]:
    """Run gate B1.

    No targets and no `changed_from`: the whole knowledge/ directory and every change of the spec
    engine, with the cross-file knowledge checks. With targets and/or `changed_from` only those files
    are checked (per-file checks: metadata, sections, forbidden terms, version check, spec structure);
    a changed file in an OpenSpec change directory also checks that change's approval.
    The version baseline is HEAD, or the merge base of `changed_from` and HEAD.
    """
    root = Path(root)
    lang, engine_name, results = _settings(root)
    scope, notes = _scope(root, engine_name)
    results += notes
    if scope.engine is None:
        return results
    if targets is None and changed_from is None:
        return results + _full(scope, lang, today or date.today(), _Baseline(root, "HEAD", run))
    ctx = _Baseline(root, changed_from or "HEAD", run, merge=changed_from is not None)
    files: list[tuple[Path, bool]] = _expand(scope.root, targets) if targets is not None else []
    if changed_from is not None:
        if ctx.error:
            return results + [_result("b1.changed-files", CheckStatus.UNVERIFIED,
                                      f"cannot list files changed from '{changed_from}': {ctx.error}")]
        changed, reason = ctx.changed_files()
        if reason is not None:
            return results + [_result("b1.changed-files", CheckStatus.UNVERIFIED,
                                      f"cannot list files changed from '{changed_from}': {reason}")]
        if targets is None:
            files = [(p, False) for p in sorted(changed)]
        else:
            files = [(p, e) for p, e in files if p in changed]
    return results + _restricted(scope, files, lang, ctx, full_scan_deleted=changed_from is not None)


# --- gate B2 and gate runs ---------------------------------------------------------------------

def _approved_context(root: Path) -> list[Path]:
    files = sorted(p for p in (root / "knowledge").rglob("*.md") if p.is_file())
    return [p for p in files if isinstance(a := parse_artifact(p), Artifact) and a.meta.get("status") == "approved"]


def _b2_context(root: Path, target: Path) -> list[Path]:
    """Approved knowledge; plus every problem-frame draft when `target` is knowledge/product.md;
    plus the transcripts cited by a research synthesis under knowledge/analysis/research/."""
    paths = _approved_context(root)
    try:
        is_product = Path(target).resolve() == (root / "knowledge" / "product.md").resolve()
    except OSError:
        is_product = False
    if is_product:
        seen = {p.resolve() for p in paths}
        problems = root / "knowledge" / "analysis" / "problems"
        for p in sorted(problems.glob("*.md")) if problems.is_dir() else []:
            if p.is_file() and p.resolve() not in seen:
                paths.append(p)
    try:
        in_research = Path(target).resolve().parent == (root / "knowledge" / "analysis" / "research").resolve()
        cited = set(re.findall(r"INT-\d+", Path(target).read_text(encoding="utf-8"))) if in_research else set()
    except (OSError, UnicodeDecodeError):
        cited = set()
    if cited:  # a research synthesis is judged against the transcripts it cites
        seen = {p.resolve() for p in paths}
        for int_id in sorted(cited):
            for p in sorted((root / "knowledge").rglob(f"{int_id}-transcript.md")):
                if p.is_file() and p.resolve() not in seen:
                    seen.add(p.resolve())
                    paths.append(p)
    return paths


def _context_text(root: Path, paths: list[Path]) -> tuple[str, list[CheckResult]]:
    parts, notes = [], []
    for path in paths:
        try:
            text = path.read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError) as exc:
            notes.append(_result("b2.context", CheckStatus.UNVERIFIED, f"cannot read context file: {exc}", str(path)))
            continue
        try:
            label = path.resolve().relative_to(root.resolve()).as_posix()
        except ValueError:
            label = path.name
        art = parse_artifact(path)
        status = art.meta.get("status") if isinstance(art, Artifact) else None
        if status is not None and status != "approved":  # e.g. problem-frame drafts shown for product.md
            label += " (draft, not approved)"
        parts.append(f"--- FILE {label} ---\n{text}")
    return "\n\n".join(parts), notes


def _draft_count(root: Path) -> int:
    """Knowledge files that would be context once approved."""
    arts = (parse_artifact(p) for p in (root / "knowledge").rglob("*.md") if p.is_file())
    return sum(1 for a in arts if isinstance(a, Artifact) and a.meta.get("status") not in (None, "approved"))


def language_rule(language: str) -> str:
    """The judge instruction to write findings in the content language; "" for English or no language."""
    if not language or language.lower().startswith("en"):
        return ""
    name = "Polish" if language == "pl" else f"the language with the code '{language}'"
    return (f"\n\nWrite every `message` and `location` in {name}. Copy `quote` exactly as it appears, never "
            "translate it, and keep the JSON keys and the severity values in English.")


_SEVERITY_RANK = {severity: rank for rank, severity in enumerate(reversed(SEVERITIES))}


def _quote_key(finding: Finding) -> str:
    return " ".join(finding.quote.lower().split())


def merge_passes(first: list[Finding], second: list[Finding]) -> tuple[list[Finding], int]:
    """(joined findings, how many came only from `second`).

    Findings are matched by quote (case and whitespace ignored), only between the passes and one to one;
    an empty quote matches nothing. A matched finding of `first` takes the higher severity of the two.
    """
    unmatched = list(second)
    joined: list[Finding] = []
    for finding in first:
        key = _quote_key(finding)
        index = next((i for i, other in enumerate(unmatched) if key and _quote_key(other) == key), None)
        if index is not None:
            other = unmatched.pop(index)
            if _SEVERITY_RANK[other.severity] > _SEVERITY_RANK[finding.severity]:
                finding = replace(finding, severity=other.severity)
        joined.append(finding)
    return joined + unmatched, len(unmatched)


def run_b2(root: Path, target: Path, context: list[Path] | None = None, judge: Judge | None = None,
           instructions: str = "", findings_out: list[Finding] | None = None,
           artifact_bytes: bytes | None = None, passes: int = 1) -> list[CheckResult]:
    """Gate B2: ask the judge to review `target` against `context` (default: approved knowledge files).

    Appends the judge's findings to `findings_out` when given. Every technical problem is `unverified`.
    `artifact_bytes` (already read by the caller) is what the judge sees, so a report hash matches it.
    With `passes=2` the judge is asked twice and the findings are joined (`merge_passes`); a second pass
    without a verdict is `unverified`, never clean.
    """
    root = Path(root)
    try:
        cfg = load_config(root)
        results: list[CheckResult] = []
    except ConfigError as exc:  # fail closed (R11): the config may say sensitive_tasks: local; call no judge
        return [_result("b2.config", CheckStatus.UNVERIFIED,
                        f"config unusable, no judge was called: fix .zavisha/config.yml ({exc})")]
    unavailable = unavailable_reason(cfg)
    if unavailable:  # R41: never fall back to a cloud judge silently, not even an injected one
        return results + [UnavailableJudge(unavailable).review("", "", "")]
    try:
        if artifact_bytes is None:
            artifact_bytes = Path(target).read_bytes()
        artifact_text = artifact_bytes.decode("utf-8")
    except (OSError, UnicodeDecodeError) as exc:
        return results + [_result("b2.artifact", CheckStatus.ERROR, f"cannot read artifact: {exc}", str(target))]
    paths = list(context) if context else _b2_context(root, Path(target))
    context_text, notes = _context_text(root, paths)
    results += notes
    if not context_text:
        message = "no approved knowledge to judge against"
        drafts = 0 if context else _draft_count(root)
        if drafts:
            message += (f": {drafts} draft file(s) under knowledge/ are not used until approved with "
                        "/zavisha:approve")
        results.append(_result("b2.context", CheckStatus.UNVERIFIED, message))
    used = judge or get_judge(cfg)
    request = (artifact_text, context_text, instructions + language_rule(cfg.language))
    outcome = used.review(*request)
    if isinstance(outcome, CheckResult):
        return results + [outcome]
    findings, rows = outcome, []
    if passes == 2:
        second = used.review(*request)
        if isinstance(second, CheckResult):
            rows.append(_result("b2.judge", CheckStatus.UNVERIFIED,
                                f"second pass gave no verdict: {second.message}"))
        else:
            findings, added = merge_passes(outcome, second)
            rows.append(_result("gate.passes", CheckStatus.PASSED,
                                f"two judge passes: {len(findings)} findings, {added} only from the second"))
        if isinstance(second, CheckResult) and not findings:
            return results + rows    # no "no findings" row: B2 must read unverified
    if findings_out is not None:
        findings_out += findings
    return results + findings_to_results(findings) + rows


def run_gate(root: Path, target: Path, path_mode: str | None = None, context: list[Path] | None = None,
             judge: Judge | None = None, instructions: str = "",
             now: datetime | None = None, passes: int = 1) -> list[CheckResult]:
    """Run the short (B1) or full (B1 + B2) path on one artifact and always write the gate report."""
    root = Path(root)
    if path_mode is None:
        try:
            path_mode = load_config(root).gate_path_default
        except ConfigError:
            path_mode = "short"
    target = Path(target)
    target = target if target.is_absolute() else root / target
    results = run_b1(root, [target], None)
    findings: list[Finding] = []
    artifact_bytes: bytes | None = None
    if path_mode == "full":
        try:
            artifact_bytes = target.read_bytes()
        except OSError:
            pass  # run_b2 reports the unreadable artifact
        results += run_b2(root, target, context, judge, instructions, findings, artifact_bytes, passes)
    try:
        write_gate_report(root, target, results, findings, artifact_bytes, path_mode)
    except (OSError, ValueError) as exc:
        results.append(_result("gate.report", CheckStatus.ERROR, f"cannot write the gate report: {exc}", str(target)))
    results += record_finding_signals(root, target, findings, now, artifact_bytes)
    return results


def record_finding_signals(root: Path, target: Path, findings: list[Finding], now: datetime | None = None,
                           artifact_bytes: bytes | None = None) -> list[CheckResult]:
    """Record a `gate-finding` signal per critical/major finding; a failure is a warning, never an error.

    Each signal carries the artifact's `sha256` (of `artifact_bytes`, else of the file) so repeated
    findings on unchanged content can be told apart from new ones. A target outside the root is
    recorded by file name only, with `outside_root: true`.
    """
    if not any(f.severity in ("critical", "major") for f in findings):
        return []
    root = Path(root)
    target = Path(target)
    full = (target if target.is_absolute() else root / target).resolve()
    outside = False
    try:
        rel = full.relative_to(root.resolve()).as_posix()
    except ValueError:
        rel, outside = full.name, True
    try:
        sha = hashlib.sha256(full.read_bytes() if artifact_bytes is None else artifact_bytes).hexdigest()
    except OSError:
        sha = None
    try:
        record_gate_findings(root, rel, findings, now or datetime.now(timezone.utc), sha256=sha,
                             outside_root=outside)
    except (OSError, ValueError) as exc:
        return [_result("gate.signals", CheckStatus.UNVERIFIED, f"cannot record feedback signals: {exc}", rel)]
    return []
