"""The contract of the `release` plugin: types, states, table columns, ids and paths.

Every other release module imports its types from here and nothing from another release module; only
`release_checks` and the script `release.py` put the parts together. No I/O except the result files at the end."""
from __future__ import annotations

import hashlib
import json
import re
from dataclasses import asdict, dataclass
from datetime import datetime
from pathlib import Path

ARTIFACT = "release-plan"
PROFILE_PATH = Path(".zavisha/release.yml")
RELEASES_DIR = Path("knowledge/releases")
STATE_DIR = Path(".zavisha/state/releases")  # not in git; the guard keeps shell commands away from it
SCHEMA_PATH = Path(__file__).with_name("release_schema.json")

# States of a test or scan result. Only `passed` is a good result: `skipped` and `unverified` never read as clean.
PASSED, FAILED, SKIPPED, UNVERIFIED = "passed", "failed", "skipped", "unverified"
RESULT_STATES = (PASSED, FAILED, SKIPPED, UNVERIFIED)

DAYS = ("mon", "tue", "wed", "thu", "fri", "sat", "sun")
STEP_KINDS = ("command", "manual")
STEP_WHEN = ("always", "migrations")
SCAN_MODES = ("auto", "off")
# `tests[].run` never starts one of these: tests must not become a way to production
FORBIDDEN_PROGRAMS = ("git", "gh", "ssh", "scp", "sftp", "rsync", "curl", "wget", "kubectl", "helm")

SEVERITIES = ("critical", "high", "medium", "low", "unknown")
NEEDS_DECISION = ("critical", "high", "unknown")  # a vulnerability of these needs a row in `findings`
FINDING_DECISIONS = ("", "fix", "accept")         # "" is undecided; `fix` blocks until a new scan no longer has it
ACCEPTANCE_RESULTS = ("", "pass", "fail", "not-checked")
TRACE_STATES = ("tested", "no-test", "unknown-id")
STEP_RESULTS = ("done", "failed", "skipped")
EVENTS = ("started", "step", "health", "rollback-step", "finished")
OUTCOMES = ("released", "rolled-back", "stopped")

# Sections of the plan with a table -> its columns, in order (English, as in the template).
COLUMNS: dict[str, tuple[str, ...]] = {
    "scope": ("What", "Value"),
    "trace": ("Requirement or scenario", "Source", "Tests", "State"),
    "checks": ("Check", "State", "Commit", "Date", "Note"),
    "findings": ("ID", "Finding", "Place", "Severity", "Decision", "Reason", "By"),
    "threats": ("ID", "Entry point", "What could go wrong", "Protection", "Place in code", "Test", "Flag"),
    "acceptance": ("ID", "Criterion", "Requirement", "How to check", "Result", "Note", "By", "Date"),
    "deployment": ("Step", "Title", "Kind", "Reversible"),
    "rollback": ("Step", "Title", "Kind", "Reversible"),
}
# Sections `refresh` writes anew. In `findings` and `acceptance` it keeps what people decided (same finding, criterion).
SCRIPT_SECTIONS = ("scope", "trace", "checks", "findings", "acceptance", "deployment", "rollback")

RELEASE_ID_RE = re.compile(r"REL-\d{3,}")
FINDING_ID_RE = re.compile(r"SEC-\d{3,}")
THREAT_ID_RE = re.compile(r"THR-\d{3,}")
ACCEPTANCE_ID_RE = re.compile(r"ACC-\d{3,}")
COMMIT_RE = re.compile(r"[0-9a-f]{40}")


class ReleaseError(Exception):
    """A refusal with a check id and a message for the user. The message never holds a secret or a command's output."""

    def __init__(self, check_id: str, message: str):
        super().__init__(message)
        self.check_id = check_id
        self.message = message


# --- the profile: how this project is deployed (.zavisha/release.yml) ---

@dataclass(frozen=True)
class TestCommand:
    __test__ = False  # not a pytest class

    id: str
    run: tuple[str, ...]
    timeout_min: int = 30


@dataclass(frozen=True)
class Window:
    days: tuple[str, ...]
    start: str  # HH:MM, inclusive
    end: str    # HH:MM, exclusive; never before `start`
    zone: str   # IANA name


@dataclass(frozen=True)
class Backup:
    step: str                       # id of a step in `steps`
    last_restore_test: str | None   # ISO date; None: never
    max_age_days: int = 90


@dataclass(frozen=True)
class Step:
    id: str
    title: str
    how: str
    text: str
    done_when: str
    source: str
    only: str = "always"
    reversible: bool = True


@dataclass(frozen=True)
class Health:
    id: str
    url: str
    status: int = 200
    contains: str | None = None


@dataclass(frozen=True)
class Profile:
    source_ref: str
    tests: tuple[TestCommand, ...]
    steps: tuple[Step, ...]
    rollback: tuple[Step, ...]
    health: tuple[Health, ...]
    migrations: tuple[str, ...] = ()
    window: Window | None = None
    backup: Backup | None = None
    scan_secrets: str = "auto"
    scan_dependencies: str = "auto"


# --- what a release holds ---

@dataclass(frozen=True)
class Scope:
    base: str                          # full commit of the last release (or the one the user named)
    target: str                        # full commit to release
    commits: int
    files: tuple[str, ...]             # changed paths, POSIX, sorted
    migrations: tuple[str, ...]        # the changed paths that match `Profile.migrations`
    changes: tuple[str, ...]           # OpenSpec, Spec Kit and .zavisha/changes names touched in the range
    cards: tuple[str, ...] = ()        # `<Tool>-Card:` values of the commit messages


@dataclass(frozen=True)
class TraceRow:
    id: str                            # REQ-NNN, NFR-NNN or a scenario slug
    source: str                        # where it is defined: `<path>:<line>`; empty when unknown
    tests: tuple[str, ...]             # `<path>:<line>` of every test that names it
    state: str                         # one of TRACE_STATES


@dataclass(frozen=True)
class RunResult:
    """One test command or one scan, for exactly one commit."""
    id: str                            # tests: `tests.<id>`; scans: `secrets`, `dependencies`
    state: str                         # one of RESULT_STATES
    commit: str
    at: str                            # ISO time with zone
    note: str                          # one line; never output of the command, never a secret


@dataclass(frozen=True)
class ScanFinding:
    # A plan row holds `release_plan.finding_key(key)`: a path may have spaces.
    key: str                           # stable between scans: secrets `<rule>:<path>:<line>:<commit12>`, dependencies
    #                                    `<vulnerability>:<ecosystem>/<package>`
    what: str
    place: str
    severity: str                      # secrets are always `critical`


@dataclass(frozen=True)
class ScanResult:
    run: RunResult
    findings: tuple[ScanFinding, ...] = ()
    minor: int = 0                     # findings that need no decision, only counted


@dataclass(frozen=True)
class FindingRow:
    id: str
    finding: str                       # `<key> <what>`: the key is the first word
    place: str
    severity: str
    decision: str
    reason: str
    by: str


@dataclass(frozen=True)
class ThreatRow:
    id: str
    entry: str
    wrong: str
    protection: str
    place: str
    test: str
    flag: str


@dataclass(frozen=True)
class AcceptanceRow:
    id: str
    criterion: str
    requirement: str
    how: str
    result: str
    note: str
    by: str
    date: str


@dataclass(frozen=True)
class Plan:
    id: str
    path: Path
    status: str                        # draft | in-review | approved | superseded, from the frontmatter
    target: str
    base: str
    release_version: str
    profile_hash: str
    approved_body: str                 # empty until approved
    checks: tuple[RunResult, ...]
    findings: tuple[FindingRow, ...]
    threats: tuple[ThreatRow, ...]
    acceptance: tuple[AcceptanceRow, ...]
    trace: tuple[TraceRow, ...]
    migrations: tuple[str, ...]
    scope: tuple[tuple[str, str], ...] = ()   # the rows of the scope table, as text
    replaces: str = ""                 # last released commit that is not in the target; a person named the base


@dataclass(frozen=True)
class LogEntry:
    at: str                            # ISO time with zone
    event: str                         # one of EVENTS
    id: str                            # step or health id; the commit for `started`; the outcome for `finished`
    result: str                        # STEP_RESULTS, RESULT_STATES or an outcome; `ok` for `started`
    note: str = ""


# --- paths and results ---

def plan_path(root: Path, release_id: str) -> Path:
    return Path(root) / RELEASES_DIR / f"{_release_id(release_id)}.md"


def log_path(root: Path, release_id: str) -> Path:
    return Path(root) / RELEASES_DIR / f"{_release_id(release_id)}-log.yml"


def state_dir(root: Path, release_id: str) -> Path:
    return Path(root) / STATE_DIR / _release_id(release_id)


def _release_id(value: str) -> str:
    if not RELEASE_ID_RE.fullmatch(value):
        raise ReleaseError("release.id", f"'{value}' is not a release id (expected REL-NNN)")
    return value


def release_ids(root: Path) -> list[str]:
    """Ids of the plans of the project, oldest first."""
    folder = Path(root) / RELEASES_DIR
    found = [p.stem for p in folder.glob("REL-*.md") if RELEASE_ID_RE.fullmatch(p.stem)] if folder.is_dir() else []
    return sorted(found, key=lambda rid: int(rid.split("-")[1]))


def next_release_id(root: Path) -> str:
    ids = release_ids(root)
    return f"REL-{int(ids[-1].split('-')[1]) + 1 if ids else 1:03d}"


def one_line(text: object) -> str:
    """Text for a table cell or a log note: one line, `|` escaped, no comment that could pass for a section mark."""
    joined = " ".join(str(text).replace("<!--", " ").replace("-->", " ").split())
    return joined.replace("\\|", "|").replace("|", "\\|")


def now_text(now: datetime) -> str:
    if now.tzinfo is None:
        raise ValueError("the time needs a zone")
    return now.isoformat(timespec="seconds")


def save_scan(root: Path, release_id: str, result: ScanResult) -> Path:
    return _save(root, release_id, result.run.id, asdict(result))


def load_scan(root: Path, release_id: str, scan_id: str) -> ScanResult | None:
    data = _load(root, release_id, scan_id)
    if data is None:
        return None
    try:
        return ScanResult(RunResult(**data["run"]), tuple(ScanFinding(**f) for f in data["findings"]),
                          int(data["minor"]))
    except (KeyError, TypeError, ValueError):
        raise _damaged(scan_id) from None


def tests_digest(commands: tuple[TestCommand, ...]) -> str:
    """What the stored results belong to: another command under the same id is another test."""
    return hashlib.sha256(json.dumps([asdict(c) for c in commands], sort_keys=True).encode("utf-8")).hexdigest()


def save_tests(root: Path, release_id: str, results: list[RunResult], commands: tuple[TestCommand, ...]) -> Path:
    return _save(root, release_id, "tests", {"commands": tests_digest(commands),
                                             "results": [asdict(r) for r in results]})


def tests_belong_to(root: Path, release_id: str, commands: tuple[TestCommand, ...]) -> bool:
    data = _load(root, release_id, "tests")
    return data is not None and data.get("commands") == tests_digest(commands)


def load_tests(root: Path, release_id: str) -> list[RunResult] | None:
    data = _load(root, release_id, "tests")
    if data is None:
        return None
    try:
        return [RunResult(**r) for r in data["results"]]
    except (KeyError, TypeError):
        raise _damaged("tests") from None


def _damaged(name: str) -> ReleaseError:
    return ReleaseError("release.state", f"the stored result '{name}' cannot be read; run it again")


def _save(root: Path, release_id: str, name: str, data: dict) -> Path:
    path = state_dir(root, release_id) / f"{name}.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    draft = path.with_suffix(".tmp")
    draft.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    draft.replace(path)
    return path


def _load(root: Path, release_id: str, name: str) -> dict | None:
    path = state_dir(root, release_id) / f"{name}.json"
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return None
    except (OSError, ValueError):
        raise _damaged(name) from None
    if not isinstance(data, dict):
        raise _damaged(name)
    return data
