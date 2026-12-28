"""Summary of the git history and the uncommitted files of a project.

Only reading git commands run, as lists of arguments. Subjects and file names are data: the output of git is split
on NUL and read by position, and everything shown is cleaned of control characters and e-mail addresses. No author
is read. Apart from the folders of estimates, work logs and exports the module knows nothing about them.
"""
from __future__ import annotations

import functools
import os
import re
import unicodedata
from dataclasses import dataclass
from datetime import date
from pathlib import Path, PureWindowsPath
from typing import Callable, Collection

from .gates import _git
from .results import CheckResult, CheckStatus
from .spec_engine import run_bounded

MAX_SCAN = 5000
MAX_GROUPS = 30
MAX_SUBJECTS = 15
MAX_FILES = 10
MAX_LIST = 50
MAX_TEXT = 120

CHECK_ID = "estimate.traces"
_ATTR_BATCH = 200
_ATTRS = ("linguist-generated", "linguist-vendored")
_LOCK_NAMES = frozenset({"package-lock.json", "yarn.lock", "pnpm-lock.yaml", "go.sum"})
_ENDINGS = (".lock", ".min.js", ".min.css", ".map", ".pyc")
_FOLDERS = frozenset({"node_modules", "vendor", "dist", "build", "__pycache__", ".venv", "venv"})
_PREFIXES = ("knowledge/estimates/", "knowledge/work-log/", "knowledge/offers/", "exports/")
_EMPTY_BLOBS = frozenset({"e69de29bb2d1d6434b8b29ae775ad8c2e48c5391",
                          "473a0f4c3be8a93681a267e3b1e9a7dcda1185436fe141f7749120a303721813"})
_HASH_RE = re.compile(r"[0-9a-fA-F]{4,40}")
_DATE_RE = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}")
_STATUS_RE = re.compile(r"[AMDTUXB]|[RC][0-9]*")
_EMAIL_RE = re.compile(r"[\w.%+-]+@[\w-]+(?:\.[\w-]+)+")


@dataclass(frozen=True)
class CommitGroup:
    folder: str
    commits: tuple[tuple[str, str], ...]   # (short hash, subject), newest first
    total_commits: int
    files: tuple[str, ...]
    total_files: int
    days: tuple[str, ...]


@dataclass(frozen=True)
class Traces:
    head: str | None
    groups: tuple[CommitGroup, ...]
    total_groups: int
    reverts: tuple[str, ...]
    gone: tuple[str, ...]
    uncommitted: tuple[str, ...]
    totals: dict[str, int]
    excluded: int
    notes: tuple[str, ...]


@dataclass(frozen=True)
class _Commit:
    full: str
    short: str
    day: str
    subject: str
    files: tuple[str, ...]      # paths after the commit
    old: tuple[str, ...]        # former paths of renamed files


class _Failure(Exception):
    """git could not answer; the message never holds an argument value."""


def _call(root: Path, run: Callable, *args: str, data: str | None = None):
    if data is not None:
        run = functools.partial(run, input=data)
    proc, reason = _git(root, run, "-c", "core.fsmonitor=false", "-c", "log.follow=false", *args)
    if proc is None:
        # the reason of a start failure may quote the command, so it is not passed on
        raise _Failure("git could not run" if reason.startswith("git could not run") else reason)
    return proc


def _out(root: Path, run: Callable, *args: str, data: str | None = None) -> str:
    proc = _call(root, run, *args, data=data)
    if proc.returncode != 0:
        command = next(a for a in args if not a.startswith("-"))
        raise _Failure(f"git {command} failed")
    return proc.stdout


def _ancestor(root: Path, rev: str, run: Callable) -> str | None:
    known = _call(root, run, "rev-parse", "--verify", "--quiet", f"{rev}^{{commit}}")
    full = known.stdout.strip()
    # a branch whose name looks like a hash must not stand in for a commit
    if known.returncode != 0 or not full.startswith(rev.lower()):
        return None
    found = _call(root, run, "merge-base", "--is-ancestor", full, "HEAD")
    return full if found.returncode == 0 else None


def resolve_commit(root, rev: str, run: Callable = run_bounded) -> str | None:
    """Full hash of the commit `rev` when it is HEAD or its ancestor, else None."""
    if not isinstance(rev, str) or not _HASH_RE.fullmatch(rev):
        return None
    try:
        return _ancestor(Path(root), rev, run)
    except _Failure:
        return None


def _is_date(value: str) -> bool:
    if not isinstance(value, str) or not _DATE_RE.fullmatch(value):
        return False
    try:
        date.fromisoformat(value)
    except ValueError:
        return False
    return True


def _argument_problem(since_commit: str | None, start: str | None, end: str | None, path: str | None) -> str | None:
    if since_commit is not None and not (isinstance(since_commit, str) and _HASH_RE.fullmatch(since_commit)):
        return "since_commit must be a commit hash of 4 to 40 hex digits"
    for name, value in (("start", start), ("end", end)):
        if value is not None and not _is_date(value):
            return f"{name} must be a date YYYY-MM-DD"
    if start is not None and end is not None and start > end:
        return "start is later than end"
    if since_commit is not None and start is not None:
        return "since_commit cannot be combined with start"
    if path is not None and (
            not path or path.startswith(("/", "\\", "-")) or PureWindowsPath(path).drive
            or ".." in path.replace("\\", "/").split("/")
            or any(unicodedata.category(c).startswith("C") for c in path)):
        return "path must be relative to the project, without '..', a drive, a leading '/' or '-', or control characters"
    return None


def _parse_log(output: str) -> list[_Commit]:
    """Read `log -z --name-status` by position: a subject or a file name is never looked at as a header."""
    tokens = output.split("\0")
    commits: list[_Commit] = []
    header: tuple[str, str, str, str] | None = None
    files: list[str] = []
    old: list[str] = []

    def close() -> None:
        if header is not None:
            commits.append(_Commit(*header, tuple(files), tuple(old)))

    i = 0
    while i < len(tokens):
        token = tokens[i].lstrip("\n")
        if token.startswith("\x01"):
            close()
            header, files, old = (token[1:], tokens[i + 1], tokens[i + 2], tokens[i + 3]), [], []
            i += 4
        elif _STATUS_RE.fullmatch(token):
            if token[0] in "RC":
                if token[0] == "R":
                    old.append(tokens[i + 1])
                files.append(tokens[i + 2])
                i += 3
            else:
                files.append(tokens[i + 1])
                i += 2
        else:
            i += 1
    close()
    return commits


def _excluded_by_name(path: str) -> bool:
    parts = path.split("/")
    name = parts[-1]
    return (name in _LOCK_NAMES or name.endswith(_ENDINGS) or not _FOLDERS.isdisjoint(parts[:-1])
            or (len(parts) > 3 and parts[0] == "plugins" and parts[2] == "lib") or path.startswith(_PREFIXES))


def _marked(root: Path, run: Callable, paths: list[str]) -> set[str]:
    """Paths that git attributes mark as generated or vendored."""
    found: set[str] = set()
    for first in range(0, len(paths), _ATTR_BATCH):
        data = "".join(f"{p}\0" for p in paths[first:first + _ATTR_BATCH])
        tokens = _out(root, run, "check-attr", "-z", "--stdin", *_ATTRS, data=data).split("\0")
        found.update(tokens[i] for i in range(0, len(tokens) - 2, 3) if tokens[i + 2] in ("set", "true"))
    return found


def _excluded_paths(root: Path, run: Callable, paths: set[str]) -> set[str]:
    """The members of `paths` that do not count: by name, by attribute, or as a copy of a tracked file."""
    blobs: dict[str, list[str]] = {}
    for entry in _out(root, run, "ls-files", "-s", "-z", "--", ".").split("\0"):
        info, tab, name = entry.partition("\t")
        fields = info.split()
        if tab and fields[0].startswith("100") and fields[1] not in _EMPTY_BLOBS:
            blobs.setdefault(fields[1], []).append(name)
    copies = [sorted(set(names), key=lambda p: (len(p), p)) for names in blobs.values() if len(set(names)) > 1]
    asked = sorted(p for p in paths.union(*copies) if not _excluded_by_name(p))
    marked = _marked(root, run, asked)
    excluded = {p for p in paths if _excluded_by_name(p) or p in marked}
    for names in copies:
        originals = [p for p in names if not _excluded_by_name(p) and p not in marked]
        excluded.update(p for p in originals[1:] if p in paths)
    return excluded


def _status(root: Path, run: Callable, prefix: str, spec: str) -> list[str]:
    tokens = _out(root, run, "status", "--porcelain=v1", "-z", "--untracked-files=all", "--", spec).split("\0")
    names: list[str] = []
    i = 0
    while i < len(tokens):
        entry = tokens[i]
        i += 1
        if len(entry) < 4:
            continue
        if "R" in entry[:2] or "C" in entry[:2]:
            i += 1                     # the former path follows
        name = entry[3:]               # relative to the repository, not to the project
        if name.startswith(prefix):
            names.append(name[len(prefix):])
    return names


def _clean(text: str) -> str:
    plain = "".join(" " if unicodedata.category(c).startswith("C") else c for c in text)
    return _EMAIL_RE.sub("[email]", plain)[:MAX_TEXT]


def _folder(path: str) -> str:
    return "/".join(path.split("/")[:-1][:2]) or "."


def _main_folder(files: list[str]) -> str:
    counts: dict[str, int] = {}
    for name in files:
        counts[_folder(name)] = counts.get(_folder(name), 0) + 1
    return min(counts, key=lambda f: (-counts[f], f))


def _groups(commits: list[_Commit]) -> tuple[tuple[CommitGroup, ...], int]:
    by_folder: dict[str, list[_Commit]] = {}
    for commit in commits:
        by_folder.setdefault(_main_folder(list(commit.files)), []).append(commit)
    ordered = sorted(by_folder.items(), key=lambda item: (-len(item[1]), item[0]))
    groups = []
    for folder, members in ordered[:MAX_GROUPS]:
        files = sorted({f for c in members for f in c.files})
        groups.append(CommitGroup(
            _clean(folder), tuple((c.short, _clean(c.subject)) for c in members[:MAX_SUBJECTS]), len(members),
            tuple(_clean(f) for f in files[:MAX_FILES]), len(files), tuple(sorted({c.day for c in members}))))
    return tuple(groups), len(ordered)


def _collect(root: Path, since_commit: str | None, start: str | None, end: str | None, path: str | None,
             run: Callable, skip: Collection[str]) -> Traces | CheckResult:
    inside = _call(root, run, "rev-parse", "--is-inside-work-tree", "--show-prefix")
    lines = inside.stdout.split("\n")
    if inside.returncode != 0 or lines[0] != "true":
        return CheckResult(CHECK_ID, CheckStatus.ERROR, "not a git repository")
    prefix = lines[1] if len(lines) > 1 else ""
    spec = "." if path is None else f":(literal){path.replace(os.sep, '/')}"
    notes: list[str] = []
    known = _call(root, run, "rev-parse", "--verify", "--quiet", "HEAD^{commit}")
    head = known.stdout.strip() if known.returncode == 0 else None

    since = None
    if since_commit is not None:
        since = _ancestor(root, since_commit, run) if head else None
        if since is None:
            return CheckResult(CHECK_ID, CheckStatus.UNVERIFIED,
                               "the last commit covered is not in this history; ask from which day to look")

    commits: list[_Commit] = []
    in_head: set[str] = set()
    if head is None:
        notes.append("no commits yet: use documents and files")
    else:
        if _out(root, run, "rev-parse", "--is-shallow-repository").strip() == "true":
            notes.append("shallow clone: older commits are missing")
        output = _out(root, run, "log", "--root", "--no-merges", "--full-history", "--no-ext-diff", "--no-textconv",
                      "--no-show-signature", "--encoding=UTF-8", "--name-status", "-M", "-z", "--relative",
                      "--format=%x01%H%x00%h%x00%cs%x00%s%x00", f"--max-count={MAX_SCAN + 1}",
                      f"{since}..{head}" if since else head, "--", spec)
        commits = _parse_log(output)
        if len(commits) > MAX_SCAN:
            notes.append(f"only the newest {MAX_SCAN} commits were read")
            commits = commits[:MAX_SCAN]
        skipped = tuple(value.lower() for value in skip if value)
        commits = [c for c in commits if (start is None or c.day >= start) and (end is None or c.day <= end)
                   and not c.full.startswith(skipped)]
        in_head = set(_out(root, run, "ls-tree", "-r", "-z", "--name-only", head).split("\0"))

    status = _status(root, run, prefix, spec)
    touched = {f for c in commits for f in (*c.files, *c.old)}
    excluded = _excluded_paths(root, run, touched.union(status))

    kept: list[_Commit] = []
    for c in commits:
        files = tuple(f for f in c.files if f not in excluded)
        if files:
            kept.append(_Commit(c.full, c.short, c.day, c.subject, files,
                                tuple(f for f in c.old if f not in excluded)))
    groups, total_groups = _groups(kept)
    lists = {
        "reverts": [f"{c.short} {_clean(c.subject)}"[:MAX_TEXT] for c in kept
                    if c.subject.lower().startswith("revert")],
        "gone": [_clean(f) for f in sorted({f for c in kept for f in (*c.files, *c.old)} - in_head)],
        "uncommitted": [_clean(f) for f in sorted(set(status) - excluded)],
    }
    return Traces(head, groups, total_groups, tuple(lists["reverts"][:MAX_LIST]), tuple(lists["gone"][:MAX_LIST]),
                  tuple(lists["uncommitted"][:MAX_LIST]), {name: len(items) for name, items in lists.items()},
                  len(excluded), tuple(notes))


def collect(root, *, since_commit: str | None = None, start: str | None = None, end: str | None = None,
            path: str | None = None, run: Callable = run_bounded,
            skip: Collection[str] = ()) -> Traces | CheckResult:
    """Traces of the work under `root`, or an `estimate.traces` result that says why there are none.

    `since_commit` leaves out that commit and what led to it; `start` and `end` limit the committer date, both
    included; `path` limits commits and uncommitted files to a file or folder of the project; a commit whose full
    hash starts with a value of `skip` is not counted.
    """
    problem = _argument_problem(since_commit, start, end, path)
    if problem:
        return CheckResult(CHECK_ID, CheckStatus.ERROR, problem)
    try:
        return _collect(Path(root), since_commit, start, end, path, run, skip)
    except _Failure as exc:
        return CheckResult(CHECK_ID, CheckStatus.ERROR, str(exc))


def _more(total: int, shown: int, indent: str = "") -> list[str]:
    return [f"{indent}... {total - shown} more not shown"] if total > shown else []


def format_traces(traces: Traces, days: bool = False) -> list[str]:
    """Lines to show; dates appear only with `days=True`, so that nobody derives hours from them by accident."""
    lines = [f"head: {traces.head or 'none'}"]
    lines += [f"note: {note}" for note in traces.notes]
    for group in traces.groups:
        lines.append(f"{group.folder}: {group.total_commits} commits, showing {len(group.commits)}")
        if days:
            lines.append(f"  days: {', '.join(group.days)}")
        lines += [f"  {short} {subject}" for short, subject in group.commits]
        lines += _more(group.total_commits, len(group.commits), "  ")
        lines.append("  files:")
        lines += [f"    {name}" for name in group.files]
        lines += _more(group.total_files, len(group.files), "    ")
    lines += _more(traces.total_groups, len(traces.groups))
    for title, name, items in (("reverts", "reverts", traces.reverts), ("gone", "gone", traces.gone),
                               ("not covered until committed", "uncommitted", traces.uncommitted)):
        lines.append(f"{title}:")
        lines += [f"  {item}" for item in items]
        lines += _more(traces.totals[name], len(items), "  ")
    lines.append(f"left out: {traces.excluded} generated, vendored or lock files")
    return lines
