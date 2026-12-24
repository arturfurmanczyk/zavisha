"""Demo debrief: register the demo notes as a source, keep a record of what was shown, and check the findings.

The record of a demo is `prototype/debrief/S-NNN/` on the feature branch: `findings.md`, `screens.yml` (the screen
map of the shown commit) and `screens/<id>.png`. It must stay readable after `proto/<slug>` is deleted, so nothing
in it points into that branch except the commit it names. Imported by `proto.py`, which puts `lib` on sys.path.
"""
from __future__ import annotations

import io
import re
import shutil
import subprocess
import tarfile
import tempfile
import threading
from contextlib import contextmanager
from datetime import datetime
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Callable, Iterator

import yaml

from zavisha_core import pii
from zavisha_core.anonymize import apply_level, never_result
from zavisha_core.config import load_config
from zavisha_core.knowledge_checks import table_rows
from zavisha_core.prototype import _is_risky, check_markers, find_browsers, load_screen_map
from zavisha_core.quotes import SOURCE_REF_RE, check_quotes, source_text
from zavisha_core.results import CheckResult, CheckStatus
from zavisha_core.sources import SourceError, next_id, register
from zavisha_core.spec_engine import run_bounded

APP_PATH = "prototype/app"
MAP_PATH = "prototype/screens.yml"
RECORDS = "prototype/debrief"
WHOLE = "-"  # a finding about the prototype as a whole, not one screen
KINDS = ("observed", "client-said", "open-question")
FROM_DEMO = ("observed", "client-said")
RESULTS = ("confirmed", "rejected", "open")
SHOT_TIMEOUT_S = 60

_SOURCE_RE = re.compile(r"S-\d{3,}")
_REF_RE = re.compile(r"proto/[a-z0-9][a-z0-9._-]*")
_FINDING_RE = re.compile(r"DF-\d{2,}")
_COMMIT_RE = re.compile(r"^Commit: `([0-9a-f]{40,64})`\s*$", re.MULTILINE)
_MARKER_RE = re.compile(r"<!--\s*(?:page|sheet|slide|time)\s*:|^\s*\[\d{1,2}:\d{2}:\d{2}\]", re.MULTILINE)


def _r(check_id: str, status: CheckStatus, message: str, location: str | None = None) -> CheckResult:
    return CheckResult(check_id, status, message, location)


def _verdict(check_id: str, problems: list[str], ok: str) -> CheckResult:
    if problems:
        return _r(check_id, CheckStatus.FAILED, "; ".join(problems))
    return _r(check_id, CheckStatus.PASSED, ok)


def record_dir(root: Path, source_id: str) -> Path:
    if not _SOURCE_RE.fullmatch(source_id):
        raise ValueError(f"'{source_id}' is not a source id (expected S-NNN)")
    return Path(root) / RECORDS / source_id


# --- the demo notes as a source -------------------------------------------------------------------------------

def _with_marker(text: str) -> str:
    """Notes without page or time markers are one page, so `S-NNN#page-1 "quote"` resolves."""
    return text if _MARKER_RE.search(text) else f"<!-- page: 1 -->\n\n{text}"


def import_notes(text: str, root: Path, now: datetime) -> tuple[str | None, list[CheckResult]]:
    """Anonymise notes given in the conversation at the project's level and register them. (id or None, results)"""
    if not text.strip():
        raise ValueError("the notes are empty")
    cfg = load_config(root)
    if cfg.privacy_mode == "never":
        return None, never_result()
    source_id = next_id(root)
    out = Path(root) / "sources" / source_id / f"{source_id}.md"
    if out.exists():
        raise SourceError(f"{out.relative_to(root).as_posix()} already exists but is not in sources/manifest.yml")
    with tempfile.TemporaryDirectory(prefix="zavisha-notes-") as tmp:
        original = Path(tmp) / "demo-notes.md"
        original.write_text(_with_marker(text), encoding="utf-8", newline="\n")
        results = apply_level(original, out, cfg.privacy_level, Path(root), cfg, quarantine=False)
        if not out.is_file():
            return None, results
        try:
            register(root, original, [out], cfg.privacy_level, now, source_id=source_id, kind="notes")
        except (OSError, SourceError):
            out.unlink()  # an unregistered file would block the next import
            raise
    return source_id, results


def register_file(path: Path, root: Path, now: datetime) -> str:
    """Register a Markdown file that is already anonymised and lies in sources/."""
    base = (Path(root) / "sources").resolve()
    path = path.resolve()
    if not path.is_relative_to(base):
        raise ValueError("only a file already in sources/ can be registered; anonymise it first (/privacy:anonymize)")
    if path.suffix != ".md" or not path.is_file():
        raise ValueError(f"{path.name} is not an existing .md file in sources/")
    name = path.relative_to(base).as_posix()
    manifest = base / "manifest.yml"
    entries = (yaml.safe_load(manifest.read_text(encoding="utf-8")) or {}).get("sources", []) if manifest.is_file() else []
    for entry in entries:
        if name in (entry.get("files") or []):
            raise ValueError(f"sources/{name} is already registered as {entry.get('id')}")
    text = path.read_text(encoding="utf-8")
    if not text.strip():
        raise ValueError(f"sources/{name} is empty")
    marked = _with_marker(text)
    if marked != text:
        path.write_text(marked, encoding="utf-8", newline="\n")
    return register(root, path, [path], load_config(root).privacy_level, now, kind="notes")


# --- what was shown -------------------------------------------------------------------------------------------

def _git(root: Path, *args: str) -> bytes:
    done = subprocess.run(["git", *args], cwd=root, capture_output=True, timeout=60)
    if done.returncode != 0:
        detail = done.stderr.decode("utf-8", "replace").strip().splitlines()
        raise ValueError(f"git {args[0]} failed: {detail[-1] if detail else 'no message'}")
    return done.stdout


def resolve_ref(root: Path, ref: str) -> str:
    """The commit behind a `proto/<slug>` branch (no other ref is a prototype)."""
    if not _REF_RE.fullmatch(ref) or ".." in ref:
        raise ValueError(f"'{ref}' is not a prototype branch (expected proto/<slug>)")
    try:
        return _git(root, "rev-parse", "--verify", "--quiet", f"refs/heads/{ref}^{{commit}}").decode().strip()
    except ValueError:
        raise ValueError(f"there is no branch {ref}") from None


@contextmanager
def exported_app(root: Path, commit: str) -> Iterator[Path]:
    """The app of `commit` in a temporary folder; the working tree and the current branch stay as they are."""
    data = _git(root, "archive", "--format=tar", commit, APP_PATH)
    with tempfile.TemporaryDirectory(prefix="zavisha-proto-", ignore_cleanup_errors=True) as tmp:
        with tarfile.open(fileobj=io.BytesIO(data)) as tar:
            tar.extractall(tmp, filter="data")
        yield Path(tmp) / APP_PATH


def new_record(root: Path, source_id: str, ref: str, template: Path, now: datetime) -> Path:
    """Create the record of one demo: the findings file and the screen map as it was shown."""
    directory = record_dir(root, source_id)
    text, problem = source_text(source_id, Path(root))
    if text is None:
        raise ValueError(f"{source_id}: {problem}")
    if directory.exists():
        raise ValueError(f"{directory.relative_to(root).as_posix()} already exists; edit it instead")
    commit = resolve_ref(root, ref)
    shown = _git(root, "show", f"{commit}:./{MAP_PATH}")
    directory.mkdir(parents=True)
    try:
        (directory / "screens.yml").write_bytes(shown)
        assumed = [s for s in load_screen_map(directory / "screens.yml") if s.assumption]
        rows = "\n".join(f"| {s.id} |  |  |" for s in assumed)
        body = template.read_text(encoding="utf-8")
        for key, value in {"source": source_id, "branch": ref, "commit": commit, "date": now.date().isoformat(),
                           "assumptions": rows}.items():
            body = body.replace("{{" + key + "}}", value)
        (directory / "findings.md").write_text(body.rstrip() + "\n", encoding="utf-8", newline="\n")
    except (ValueError, OSError, yaml.YAMLError):
        shutil.rmtree(directory)  # created a few lines above by this call
        raise
    return directory


# --- screenshots ---------------------------------------------------------------------------------------------

def shot_command(browser: Path, url: str, out: Path, profile: Path) -> list[str]:
    """A headless picture of one page; every host but 127.0.0.1 is unreachable for the page."""
    return [str(browser), "--headless=new", f"--screenshot={out}", f"--user-data-dir={profile}",
            "--window-size=1280,900", "--hide-scrollbars", "--virtual-time-budget=5000", "--no-first-run",
            "--no-default-browser-check", "--disable-extensions", "--disable-gpu", "--no-proxy-server",
            "--host-resolver-rules=MAP * ~NOTFOUND , EXCLUDE 127.0.0.1", url]


class _Quiet(SimpleHTTPRequestHandler):
    def log_message(self, *args) -> None:
        pass


@contextmanager
def _served(app: Path) -> Iterator[str]:
    with ThreadingHTTPServer(("127.0.0.1", 0), partial(_Quiet, directory=str(app))) as server:
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            yield f"http://127.0.0.1:{server.server_address[1]}/"
        finally:
            server.shutdown()


def recorded_commit(directory: Path) -> str:
    m = _COMMIT_RE.search((directory / "findings.md").read_text(encoding="utf-8"))
    if not m:
        raise ValueError(f"{directory.name}/findings.md has no 'Commit:' line")
    return m.group(1)


def _shoot(browser: Path, url: str, picture: Path, profile: Path, run: Callable) -> bool:
    try:
        run(shot_command(browser, url, picture, profile), timeout=SHOT_TIMEOUT_S)
    except (subprocess.TimeoutExpired, OSError):
        return False
    return picture.is_file() and picture.stat().st_size > 0


def take_shots(root: Path, source_id: str, screens: list[str], browsers: list[Path] | None = None,
               run: Callable = run_bounded) -> list[CheckResult]:
    """Pictures of the named screens as they open in the shown commit."""
    cid = "prototype.debrief.shot"
    directory = record_dir(root, source_id)
    known = {s.id for s in load_screen_map(directory / "screens.yml")}
    unknown = sorted(set(screens) - known)
    if unknown:
        raise ValueError(f"not in the shown screen map: {', '.join(unknown)}")
    browsers = find_browsers() if browsers is None else list(browsers)
    if not browsers:
        return [_r(cid, CheckStatus.UNVERIFIED, "no Edge or Chrome found; save the pictures by hand as "
                   f"{RECORDS}/{source_id}/screens/<screen-id>.png")]
    results = []
    with exported_app(root, recorded_commit(directory)) as app:
        failed = [r for r in check_markers(app) if r.status is not CheckStatus.PASSED]
        if failed:
            return failed
        page = (app / "index.html").read_text(encoding="utf-8", errors="replace")
        out_dir = directory / "screens"
        out_dir.mkdir(exist_ok=True)
        with _served(app) as base, tempfile.TemporaryDirectory(prefix="zavisha-shot-",
                                                               ignore_cleanup_errors=True) as tmp:
            for i, screen in enumerate(dict.fromkeys(screens)):
                # the router answers an unknown id with its "not found" screen, which would pass for evidence
                if not re.search(rf"""<template\b[^>]*\bdata-screen=["']{re.escape(screen)}["']""", page):
                    results.append(_r(cid, CheckStatus.FAILED, f"{screen}: the app has no such screen"))
                    continue
                picture = Path(tmp) / f"{screen}.png"
                while browsers and not _shoot(browsers[0], f"{base}#/{screen}", picture, Path(tmp) / f"profile-{i}", run):
                    browsers.pop(0)  # it writes nothing here; the next screens start with the next browser
                if not browsers:
                    results.append(_r(cid, CheckStatus.UNVERIFIED, f"{screen}: no browser wrote a picture; save it by "
                                      f"hand as {RECORDS}/{source_id}/screens/{screen}.png"))
                    continue
                shutil.copyfile(picture, out_dir / f"{screen}.png")
                results.append(_r(cid, CheckStatus.PASSED, f"screens/{screen}.png"))
    return results


# --- checks --------------------------------------------------------------------------------------------------

def _rows(path: Path, section: str, width: int) -> list[list[str]]:
    rows = [[re.sub(r"[`*]", "", c).strip() if i != width - 2 else c.strip() for i, c in enumerate(row.cells)]
            for row in table_rows(path, section)]
    return [cells + [""] * (width - len(cells)) for cells in rows if any(cells)]


def check_record(root: Path, source_id: str) -> list[CheckResult]:
    """Every check of one demo record. Findings never become facts here: the checks only keep the record honest."""
    directory = record_dir(root, source_id)
    path = directory / "findings.md"
    if not path.is_file():
        raise ValueError(f"{path.relative_to(root).as_posix()} does not exist; create it with `proto.py debrief`")
    screens = load_screen_map(directory / "screens.yml")
    known = {s.id for s in screens}
    findings = _rows(path, "findings", 5)

    problems = [] if findings else ["no findings yet"]
    by_id: dict[str, tuple[str, str]] = {}
    for fid, kind, screen, text, _ in findings:
        if not _FINDING_RE.fullmatch(fid):
            problems.append(f"'{fid}' is not a finding id (DF-01)")
        elif fid in by_id:
            problems.append(f"{fid} is used twice")
        by_id.setdefault(fid, (kind, screen))
        if kind not in KINDS:
            problems.append(f"{fid}: kind '{kind}' is not one of {', '.join(KINDS)}")
        if screen != WHOLE and screen not in known:
            problems.append(f"{fid}: screen '{screen}' is not in the shown screen map (use - for the whole prototype)")
        if not text:
            problems.append(f"{fid}: the finding is empty")
    results = [_verdict("prototype.debrief.findings", problems, f"{len(findings)} finding(s) with valid ids, kinds and screens")]

    problems = []
    for fid, kind, _, _, source in findings:
        refs = list(SOURCE_REF_RE.finditer(source))
        if any(m.group("id") != source_id for m in refs):
            problems.append(f"{fid}: cites another source than {source_id}")
        if kind in FROM_DEMO and not any(m.group("q1") or m.group("q2") or m.group("q3") for m in refs):
            problems.append(f"{fid}: needs {source_id} with a verbatim quote")
    problems += [f"line {str(r.location).rsplit(':', 1)[-1]}: {r.message}"
                 for r in check_quotes(path, root) if r.status is not CheckStatus.PASSED]
    results.append(_verdict("prototype.debrief.quotes", problems, "every finding from the demo quotes the source"))

    results.append(_check_assumptions(path, [s.id for s in screens if s.assumption], by_id))

    named = sorted({screen for _, _, screen, _, _ in findings if screen in known})
    missing = [s for s in named if not (directory / "screens" / f"{s}.png").is_file()]
    results.append(_verdict("prototype.debrief.screenshots",
                            [f"no screens/{s}.png" for s in missing], f"{len(named)} screen(s) with a picture"))

    counts: dict[str, int] = {}
    # a commit hash can hold nine digits in a row, which reads as a phone number
    for hit in pii.detect(_COMMIT_RE.sub("", path.read_text(encoding="utf-8")), [], [], []):
        if _is_risky(hit):
            counts[hit.type] = counts.get(hit.type, 0) + 1
    results.append(_verdict("prototype.debrief.personal-data",
                            ["looks like real personal data (values not shown): "
                             + ", ".join(f"{t}: {n}" for t, n in sorted(counts.items()))] if counts else [],
                            "no e-mail, phone or id number (names of people are not detected)"))
    return results


def _check_assumptions(path: Path, assumed: list[str], by_id: dict[str, tuple[str, str]]) -> CheckResult:
    problems = []
    seen: dict[str, int] = {}
    for screen, result, cited in _rows(path, "assumptions", 3):
        seen[screen] = seen.get(screen, 0) + 1
        if screen not in assumed:
            problems.append(f"{screen}: not an assumption of the shown screen map")
            continue
        if result not in RESULTS:
            problems.append(f"{screen}: result '{result}' is not one of {', '.join(RESULTS)}")
            continue
        wanted = ("open-question",) if result == "open" else FROM_DEMO
        ids = _FINDING_RE.findall(cited)
        if not any(by_id.get(i, ("", ""))[0] in wanted and by_id[i][1] == screen for i in ids):
            problems.append(f"{screen}: '{result}' needs a finding of kind {' or '.join(wanted)} on this screen")
        problems += [f"{screen}: {i} does not exist" for i in ids if i not in by_id]
    problems += [f"{s}: listed {n} times" for s, n in seen.items() if n > 1]
    problems += [f"{s}: no result (not shown or not discussed means open)" for s in assumed if s not in seen]
    return _verdict("prototype.debrief.assumptions", problems, f"{len(assumed)} assumption(s), each with a result")
