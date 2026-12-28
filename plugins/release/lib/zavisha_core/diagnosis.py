"""Read-only project diagnosis: git history, docs, stack, tools, maturity."""
from __future__ import annotations

import json
import re
import shutil
import subprocess
from collections import Counter
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Callable

CONVENTIONAL_RE = re.compile(r"^(feat|fix|chore|docs|refactor|test|perf|build|ci|style)(\(.+\))?!?: ")
TOOL_NAMES = ("git", "gh", "uv", "node", "npx", "openspec", "specify", "codex", "gemini", "ollama", "jq")
LOG_LIMIT = 200


@dataclass
class Diagnosis:
    root: Path
    is_git: bool = False
    branch: str | None = None
    dirty: bool = False
    commits: int = 0
    last_commit: str | None = None
    has_remote: bool = False
    authors: int = 0
    hot_paths: list[tuple[str, int]] = field(default_factory=list)
    conventional_ratio: float = 0.0
    docs: dict[str, bool] = field(default_factory=dict)
    stack: list[str] = field(default_factory=list)
    tests: bool = False
    ci: bool = False
    tools: dict[str, bool] = field(default_factory=dict)
    maturity: int = 0
    gaps: list[str] = field(default_factory=list)
    risks: list[str] = field(default_factory=list)


def _git(root: Path, run: Callable, *args: str) -> str | None:
    try:
        proc = run(
            ["git", "--no-optional-locks", "-C", str(root), "-c", "core.quotepath=false", *args],
            capture_output=True, text=True, encoding="utf-8", errors="replace",
        )
    except (OSError, ValueError):
        return None
    if proc.returncode != 0:
        return None
    return proc.stdout


def _history(root: Path, run: Callable) -> tuple[list[str], Counter]:
    out = _git(root, run, "log", f"-{LOG_LIMIT}", "--name-only", "--pretty=format:%x00%s")
    subjects: list[str] = []
    hot: Counter = Counter()
    if not out:
        return subjects, hot
    for block in out.split("\x00")[1:]:
        lines = block.split("\n")
        subjects.append(lines[0])
        tops = set()
        for name in lines[1:]:
            name = name.strip()
            if not name:
                continue
            tops.add(name.split("/", 1)[0] if "/" in name else ".")
        hot.update(tops)
    return subjects, hot


SKIP_DIRS = {"node_modules", ".venv", "venv", "vendor", ".git", "__pycache__", "site-packages"}


def _has_glob(root: Path, pattern: str, depth: int = 2, skip: bool = True) -> bool:
    """Match pattern in root and up to `depth` levels below, skipping vendor/hidden dirs."""
    try:
        if next(root.glob(pattern), None) is not None:
            return True
        if depth <= 0:
            return False
        for child in root.iterdir():
            if child.is_dir() and not (skip and (child.name in SKIP_DIRS or child.name.startswith("."))):
                if _has_glob(child, pattern, depth - 1, skip):
                    return True
    except OSError:
        return False
    return False


def _detect_stack(root: Path) -> list[str]:
    def f(*names: str) -> bool:
        return any((root / n).exists() for n in names)

    stack = []
    if f("package.json"):
        stack.append("node")
    if f("pyproject.toml", "requirements.txt"):
        stack.append("python")
    if f("composer.json"):
        stack.append("php")
    if f("app/etc/env.php", "bin/magento"):
        stack.append("magento")
    if f("go.mod"):
        stack.append("go")
    if f("Cargo.toml"):
        stack.append("rust")
    if f("pom.xml", "build.gradle"):
        stack.append("java")
    if _has_glob(root, "*.csproj", 1):
        stack.append("dotnet")
    return stack


def _detect_adr(root: Path) -> bool:
    for base in (root, root / "docs"):
        if not base.is_dir():
            continue
        for p in base.rglob("*") if base == root / "docs" else base.iterdir():
            if p.is_dir() and p.name in ("adr", "decisions"):
                return True
            if p.is_file() and re.match(r"(?i)^adr-.*\.md$", p.name):
                return True
    return False


def _detect_tests(root: Path) -> bool:
    for name in ("tests", "test", "__tests__", "spec"):
        if (root / name).is_dir():
            return True
    return any(_has_glob(root, pat, 2) for pat in ("test_*.py", "*_test.py", "*.test.*", "*.spec.*", "*_test.go"))


def _detect_ci(root: Path) -> bool:
    return (
        (root / ".github" / "workflows").is_dir()
        or any((root / n).exists() for n in (".gitlab-ci.yml", "Jenkinsfile", ".circleci", "azure-pipelines.yml", "bitbucket-pipelines.yml"))
    )


def diagnose(
    root: Path,
    which: Callable[[str], str | None] = shutil.which,
    run: Callable = subprocess.run,
) -> Diagnosis:
    root = Path(root)
    d = Diagnosis(root=root)

    inside = _git(root, run, "rev-parse", "--is-inside-work-tree")
    d.is_git = bool(inside and inside.strip() == "true")
    if d.is_git:
        branch = _git(root, run, "symbolic-ref", "--short", "HEAD")
        d.branch = branch.strip() if branch and branch.strip() else None
        status = _git(root, run, "status", "--porcelain")
        d.dirty = bool(status and status.strip())
        remotes = _git(root, run, "remote")
        d.has_remote = bool(remotes and remotes.strip())
        count = _git(root, run, "rev-list", "--count", "HEAD")
        d.commits = int(count.strip()) if count and count.strip().isdigit() else 0
        if d.commits:
            emails = _git(root, run, "log", f"-{LOG_LIMIT}", "--format=%ae")
            d.authors = len({e.strip().lower() for e in (emails or "").splitlines() if e.strip()})
            last = _git(root, run, "log", "-1", "--format=%cs")
            d.last_commit = last.strip() if last and last.strip() else None
            subjects, hot = _history(root, run)
            if subjects:
                d.conventional_ratio = sum(1 for s in subjects if CONVENTIONAL_RE.match(s)) / len(subjects)
            d.hot_paths = sorted(hot.items(), key=lambda kv: (-kv[1], kv[0]))[:5]

    exists = lambda *names: any((root / n).exists() for n in names)  # noqa: E731
    d.docs = {
        "readme": any(p.is_file() and p.name.lower().startswith("readme") for p in root.iterdir()) if root.is_dir() else False,
        "claude_md": exists("CLAUDE.md"),
        "agents_md": exists("AGENTS.md"),
        "docs_dir": (root / "docs").is_dir(),
        "adr": _detect_adr(root) if root.is_dir() else False,
        "speckit": (root / ".specify").is_dir(),
        "openspec": (root / "openspec").is_dir(),
        "claude_dir": (root / ".claude").is_dir(),
        "knowledge": (root / "knowledge").is_dir(),
        "zavisha": (root / ".zavisha" / "config.yml").is_file(),
    }
    d.stack = _detect_stack(root) if root.is_dir() else []
    d.tests = _detect_tests(root) if root.is_dir() else False
    d.ci = _detect_ci(root)
    d.tools = {name: which(name) is not None for name in TOOL_NAMES}

    arch = d.docs["adr"] or exists("ARCHITECTURE.md", "docs/architecture.md", "docs/architecture")
    criteria = [
        ("README", d.docs["readme"]),
        ("tests", d.tests),
        ("CI", d.ci),
        ("conventional commits (>= 50%)", d.conventional_ratio >= 0.5),
        ("architecture docs or ADR", bool(arch)),
    ]
    d.maturity = sum(1 for _, ok in criteria if ok)
    d.gaps = [f"missing {name}" for name, ok in criteria if not ok]

    if d.docs["speckit"] and d.docs["openspec"]:
        d.risks.append("both Spec Kit and OpenSpec present")
    if d.dirty:
        d.risks.append("uncommitted changes")
    if not d.tests:
        d.risks.append("no tests")
    if not d.is_git:
        d.risks.append("not a git repository")
    return d


def to_json(d: Diagnosis) -> str:
    data = asdict(d)
    data["root"] = str(d.root)
    data["hot_paths"] = [list(x) for x in d.hot_paths]
    return json.dumps(data, ensure_ascii=False, indent=2)


def _yn(v: bool) -> str:
    return "yes" if v else "no"


def to_markdown(d: Diagnosis) -> str:
    lines = [
        "# Project diagnosis",
        "",
        f"- Root: `{d.root}`",
        f"- Git: {_yn(d.is_git)}"
        + (f" (branch `{d.branch}`, {'dirty' if d.dirty else 'clean'}, {d.commits} commits, last {d.last_commit})" if d.is_git else ""),
        f"- Shared: {_yn(d.has_remote or d.authors > 1)} (remote: {_yn(d.has_remote)}, "
        f"{d.authors} commit authors in the last {LOG_LIMIT} commits)",
        f"- Stack: {', '.join(d.stack) or 'unknown'}",
        f"- Tests: {_yn(d.tests)}; CI: {_yn(d.ci)}",
        f"- Conventional commits: {d.conventional_ratio:.0%}",
        f"- Maturity: {d.maturity}/5",
        "",
        "## Hot paths (last 200 commits)",
    ]
    lines += [f"- `{p}`: {n}" for p, n in d.hot_paths] or ["- none"]
    lines += ["", "## Docs"]
    lines += [f"- {k}: {_yn(v)}" for k, v in d.docs.items()]
    lines += ["", "## Tools"]
    lines += [f"- {k}: {_yn(v)}" for k, v in d.tools.items()]
    lines += ["", "## Gaps"]
    lines += [f"- {g}" for g in d.gaps] or ["- none"]
    lines += ["", "## Risks"]
    lines += [f"- {r}" for r in d.risks] or ["- none"]
    return "\n".join(lines) + "\n"
