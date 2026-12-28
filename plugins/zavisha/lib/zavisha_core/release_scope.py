"""What one release holds (commits, files, migrations, changes, cards) and which tests cover it.

Only git and the specs, never a change of the repository. `root` is the top folder of the working tree."""
from __future__ import annotations

import fnmatch
import re
import subprocess
import tempfile
from pathlib import Path

from . import trace as traces
from .config import ConfigError, load_config
from .knowledge_checks import collect_ids
from .release_spec import COMMIT_RE, Profile, ReleaseError, Scope, TraceRow
from .spec_engine import SpecReadError, get_engine, run_bounded

GIT_TIMEOUT_S = 120
NOT_CODE = ("knowledge/", ".zavisha/")  # written after the commit: they do not make the tree another code
ENGINE_DIRS = ("openspec", "specs")     # the folders both spec engines read
CHANGE_DIRS = (*ENGINE_DIRS, ".zavisha/changes")
_CHANGE_PATTERNS = (
    re.compile(r"openspec/changes/archive/(?:\d{4}-\d{2}-\d{2}-)?([^/]+)/"),
    re.compile(r"openspec/changes/(?!archive/)([^/]+)/"),
    re.compile(r"specs/(\d{3}-[^/]+)/"),
    re.compile(r"\.zavisha/changes/([^/]+)/"),
)
_SPEC_FILE_RE = re.compile(r"(?:openspec/(?:specs|changes/(?!archive/)[^/]+/specs)|specs/\d{3}-[^/]+)/(?:.+/)?spec\.md")
_ARCHIVED_RE = re.compile(r"openspec/changes/archive/([^/]+)/(specs/(?:.+/)?spec\.md)")
_CARD_RE = re.compile(r"^[A-Z][A-Za-z]*-Card:[ \t]*(\S.*?)[ \t]*$", re.MULTILINE)
_ID_RE = re.compile(r"(?<![\w-])(?:REQ|NFR)-\d{3,}(?![\w-])")


def _git(root: Path, run, *args: str, ok: tuple[int, ...] = (0,),
         check_id: str = "release.scope") -> subprocess.CompletedProcess:
    """`git <args>` in `root`; an exit code outside `ok` is a refusal. The output of git is never repeated."""
    try:
        done = run(["git", "-C", str(root), *args], timeout=GIT_TIMEOUT_S)
    except (OSError, ValueError, subprocess.SubprocessError):
        raise ReleaseError(check_id, f"git {args[0]} could not run") from None
    if done.returncode not in ok:
        raise ReleaseError(check_id, f"git {args[0]} failed with exit code {done.returncode}")
    return done


def _names(output: str) -> list[str]:
    return [name for name in output.split("\0") if name]


def resolve_commit(root: Path, ref: str, run=run_bounded) -> str:
    """The full commit a ref names."""
    refused = ReleaseError("release.target", f"'{ref}' is not a commit of this repository")
    if ref.startswith("-"):
        raise refused
    try:
        done = _git(root, run, "rev-parse", "--verify", "--quiet", "--end-of-options", f"{ref}^{{commit}}")
    except ReleaseError:
        raise refused from None
    commit = done.stdout.strip()
    if not COMMIT_RE.fullmatch(commit):
        raise refused
    return commit


def _is_ancestor(root: Path, older: str, newer: str, run) -> bool:
    return _git(root, run, "merge-base", "--is-ancestor", older, newer, ok=(0, 1)).returncode == 0


def contains(root: Path, source_ref: str, target: str, run=run_bounded) -> bool:
    """True when `target` is in `source_ref`."""
    source = resolve_commit(root, source_ref, run)
    return _is_ancestor(root, resolve_commit(root, target, run), source, run)


def holds(root: Path, target: str, commit: str, run=run_bounded) -> bool:
    """`contains`, but a commit this repository does not know is not in `target`."""
    try:
        return contains(root, target, commit, run)
    except ReleaseError:
        return False


def _glob(pattern: str) -> re.Pattern:
    """`*` and `?` stay within one folder, `**` crosses any number of them (also none)."""
    parts = []
    for token in re.split(r"(\*\*/|\*\*|\*|\?)", pattern):
        parts.append({"**/": "(?:[^/]+/)*", "**": ".*", "*": "[^/]*", "?": "[^/]"}.get(token, re.escape(token)))
    return re.compile("".join(parts))


def check_root(root: Path, run=run_bounded) -> None:
    """Paths of git start at the top folder of the repository, so the project has to be that folder."""
    done = _git(root, run, "rev-parse", "--show-prefix", ok=(0, 128), check_id="release.target")
    if done.returncode:
        raise ReleaseError("release.target", "the project is not a git repository, or git refuses to read it")
    if done.stdout.strip():
        raise ReleaseError("release.target", "the project is a subfolder of a git repository; a release works only "
                                             "from the top folder of the repository")


def later_code(root: Path, source_ref: str, target: str, run=run_bounded) -> bool:
    """True when the end of `source_ref` holds other code than `target`: a step may deploy the branch, not a commit."""
    names = _names(_git(root, run, "diff", "--name-only", "-z", "--no-renames", "--no-relative",
                        "--ignore-submodules=none", resolve_commit(root, target, run),
                        resolve_commit(root, source_ref, run), "--").stdout)
    return any(not name.startswith(NOT_CODE) for name in names)


def resolve(root: Path, base: str, target: str, profile: Profile, run=run_bounded) -> Scope:
    """The commits after `base` up to `target`; `base` has to be an earlier commit of the same line."""
    check_root(root, run)
    old, new = resolve_commit(root, base, run), resolve_commit(root, target, run)
    if old == new:
        raise ReleaseError("release.target", "the base and the target are the same commit: nothing to release")
    if not _is_ancestor(root, old, new, run):
        raise ReleaseError("release.target", f"the base {old[:12]} is not an ancestor of the target {new[:12]}")
    commits = int(_git(root, run, "rev-list", "--count", f"{old}..{new}").stdout.strip())
    files = sorted(_names(_git(root, run, "diff", "--name-only", "-z", "--no-renames", "--no-relative",
                               "--ignore-submodules=none", old, new, "--").stdout))
    globs = [_glob(p) for p in profile.migrations]
    log = _git(root, run, "log", "--no-show-signature", "--encoding=UTF-8", "--format=%B", f"{old}..{new}").stdout
    changes = {m.group(1) for name in files for p in _CHANGE_PATTERNS if (m := p.match(name))}
    return Scope(old, new, commits, tuple(files),
                 tuple(f for f in files if any(g.fullmatch(f) for g in globs)),
                 tuple(sorted(changes)), tuple(sorted(set(_CARD_RE.findall(log)))))


def same_code(root: Path, target: str, run=run_bounded) -> bool:
    """True when the working tree and the index equal `target` outside `knowledge/` and `.zavisha/`."""
    return not other_files(root, target, run)


def other_files(root: Path, target: str, run=run_bounded) -> list[str]:
    """The files that make the project folder other code than `target`."""
    commit = resolve_commit(root, target, run)
    diff = ("diff", "--name-only", "-z", "--no-renames", "--no-relative", "--ignore-submodules=none")
    changed = _names(_git(root, run, *diff, commit, "--").stdout)
    changed += _names(_git(root, run, *diff, "--cached", commit, "--").stdout)
    changed += _names(_git(root, run, "ls-files", "--others", "--exclude-standard", "-z").stdout)
    # assume-unchanged (lower case) and skip-worktree (`S`) files are invisible to the commands above
    changed += [entry[2:] for entry in _names(_git(root, run, "ls-files", "-v", "-z").stdout)
                if entry[0] == "S" or entry[0].islower()]
    return sorted({name for name in changed if not name.startswith(NOT_CODE)})


# --- traceability ---

def _grep(root: Path, target: str, run) -> list[tuple[str, int, str]]:
    """(path, line number, line) of every line of `target` that may hold a tag or an id."""
    specs = [f":(glob)**/{pattern}" for pattern in traces.TEST_FILE_PATTERNS]
    done = _git(root, run, "grep", "-n", "-I", "-z", "-F", "--full-name", "--no-column", "--color=never",
                "--no-textconv", "--no-recurse-submodules", "-e", "scenario:", "-e", "REQ-", "-e", "NFR-",
                target, "--", *specs, *CHANGE_DIRS, ok=(0, 1))
    found = []
    for record in done.stdout.split("\n"):
        parts = record.split("\0", 2)
        if len(parts) == 3:
            found.append((parts[0].removeprefix(f"{target}:"), int(parts[1]), parts[2]))
    return found


def _is_test(path: str) -> bool:
    *folders, name = path.split("/")
    return (not traces.WALK_SKIP_DIRS.intersection(folders)
            and any(fnmatch.fnmatch(name, pattern) for pattern in traces.TEST_FILE_PATTERNS))


def _tags(line: str) -> list[str]:
    """Scenario slugs tagged on a test line, by the rule of `trace`: bracket form or after a comment marker."""
    found = []
    for match in traces.TEST_TAG_RE.finditer(line):
        before = line[:match.start()]
        if before.rstrip().endswith("[") or any(marker in before for marker in traces.COMMENT_MARKERS):
            found.append(match.group(1))
    return found


def _scenarios(root: Path, engine, scope: Scope, run) -> dict[str, str]:
    """Scenario slug -> `<path>:<line>` of its requirement, for the specs changed in the scope, as at the target."""
    listed = set(_names(_git(root, run, "ls-tree", "-r", "-z", "--name-only", "--full-tree", scope.target,
                             "--", *ENGINE_DIRS).stdout))
    wanted: dict[str, str] = {}  # path in the temporary copy -> path in the repository
    for path in scope.files:
        if path not in listed:
            continue  # deleted by this release, or not a spec
        if archived := _ARCHIVED_RE.fullmatch(path):
            # engines do not list archived changes: the copy shows each one as an open change
            wanted[f"openspec/changes/{archived[1]}/{archived[2]}"] = path
        elif _SPEC_FILE_RE.fullmatch(path):
            wanted[path] = path
    if not wanted:
        return {}
    found: dict[str, str] = {}
    try:
        with tempfile.TemporaryDirectory() as folder:
            copy = Path(folder).resolve()
            for place, path in wanted.items():
                file = copy / place
                file.parent.mkdir(parents=True, exist_ok=True)
                text = _git(root, run, "cat-file", "blob", f"{scope.target}:{path}").stdout
                file.write_text(text, encoding="utf-8", newline="")
            for change in (None, *engine.changes(copy)):
                for requirement in engine.requirements(copy, change):
                    path = wanted[requirement.source.relative_to(copy).as_posix()]
                    for scenario in requirement.scenarios:
                        found.setdefault(scenario.slug or scenario.name, f"{path}:{requirement.line}")
    except (OSError, SpecReadError):
        raise ReleaseError("release.trace", "the specs of the release could not be read") from None
    return found


def _engine(root: Path):
    """The spec engine of the project, or None when the project has none."""
    try:
        engine = get_engine(load_config(root).spec_engine)
    except NotImplementedError:
        return None
    except (ConfigError, OSError, ValueError):
        raise ReleaseError("release.trace", ".zavisha/config.yml cannot be read") from None
    return engine if engine.detect(root) else None


def _definitions(root: Path) -> dict[str, str]:
    """Id -> `<path>:<line>` of the table row under `knowledge/` that defines it."""
    return {id_: f"{places[0][0].relative_to(root).as_posix()}:{places[0][1]}"
            for id_, places in collect_ids(root / "knowledge").items()}


def trace(root: Path, scope: Scope, run=run_bounded) -> list[TraceRow]:
    """Requirement ids first, then the scenarios of the changed specs. Specs and tests are read at the target."""
    root = Path(root)
    engine = _engine(root)
    if engine is None:
        return []
    scenarios = _scenarios(root, engine, scope, run)
    changed = set(scope.files)
    named: set[str] = set()
    tests: dict[str, set[tuple[str, int]]] = {}  # id or slug -> (path, line)
    for path, number, line in _grep(root, scope.target, run):
        is_test = _is_test(path)
        ids = _ID_RE.findall(line)
        if path in changed and (is_test or path.startswith(tuple(f"{d}/" for d in CHANGE_DIRS))):
            named.update(ids)
        if is_test:
            for key in (*ids, *_tags(line)):
                tests.setdefault(key, set()).add((path, number))

    defined = _definitions(root) if named else {}

    def row(key: str, source: str, state: str | None = None) -> TraceRow:
        places = tuple(f"{path}:{number}" for path, number in sorted(tests.get(key, ())))
        return TraceRow(key, source, places, state or ("tested" if places else "no-test"))

    ordered = sorted(named, key=lambda i: (i.split("-")[0], int(i.split("-")[1])))
    return ([row(i, defined.get(i, ""), None if i in defined else "unknown-id") for i in ordered]
            + [row(slug, source) for slug, source in scenarios.items()])
