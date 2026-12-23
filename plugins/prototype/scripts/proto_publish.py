"""Publish a prototype at a password-protected Cloudflare Pages address, record it, and take it down.

What leaves the machine is one folder with two files: `_worker.js`, which holds every file of the app and checks the
password first, and an empty "not available" page. Pages may serve static files without running the worker, so no
file of the prototype may ever be one. `wrangler` runs only from that folder: when an AI agent starts it for a new
project in a folder without a `_worker.js`, it deploys the folder it stands in as a public site instead.

The password is a Cloudflare secret the user types into `wrangler` in their own terminal; nothing here reads, takes
or prints it. Imported by `proto.py`, which puts `lib` on sys.path.
"""
from __future__ import annotations

import base64
import gzip
import json
import mimetypes
import re
import shutil
import subprocess
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path
from typing import Callable, Iterator

import yaml

from proto_debrief import MAP_PATH, _git, exported_app, resolve_ref
from zavisha_core.child_env import scrubbed_env
from zavisha_core.prototype import check_app
from zavisha_core.results import CheckResult, CheckStatus
from zavisha_core.spec_engine import run_bounded

WRANGLER = "wrangler@4.171.1"
SECRET = "PROTOTYPE_PASSWORD"
BRANCH = "production"  # the Pages environment the secret belongs to; not a git branch of the project
COMPATIBILITY_DATE = "2026-11-01"
RECORD = "prototype/deployments.yml"
MAX_WORKER = 3_000_000  # compressed size limit of a worker on the free plan, with a margin
WRANGLER_TIMEOUT_S = 300
VERIFY_WAIT_S = 60

_PROJECT_RE = re.compile(r"[a-z0-9](?:[a-z0-9-]{0,50}[a-z0-9])?")
_URL_RE = re.compile(r"https://[a-z0-9-]+\.([a-z0-9-]+\.pages\.dev)/?")
_TYPES = {".html": "text/html; charset=utf-8", ".css": "text/css; charset=utf-8", ".js": "text/javascript; charset=utf-8",
          ".mjs": "text/javascript; charset=utf-8", ".json": "application/json; charset=utf-8", ".svg": "image/svg+xml",
          ".woff2": "font/woff2", ".webp": "image/webp"}


CONTROL_URL = "https://pages.dev/"  # tells "this address is silent" from "this computer is offline"
_NOT_FOUND_RE = re.compile(r"8000007|project not found|could not find (?:the )?project", re.IGNORECASE)


class PublishError(RuntimeError):
    """A step that needs the user; the message says what to do."""


def _r(check_id: str, status: CheckStatus, message: str, location: str | None = None) -> CheckResult:
    return CheckResult(check_id, status, message, location)


def check_project_name(name: str) -> str:
    if not _PROJECT_RE.fullmatch(name):
        raise ValueError(f"'{name}' is not a project name (a-z, 0-9 and hyphens, at most 52 characters)")
    return name


# --- the bundle ----------------------------------------------------------------------------------------------

def app_files(app: Path) -> dict[str, Path]:
    """What a browser may ask for: every file of the app but notes for people (*.md) and dot files."""
    out = {}
    for f in sorted(app.rglob("*")):
        rel = f.relative_to(app)
        if f.is_file() and f.suffix.lower() != ".md" and not any(p.startswith(".") for p in rel.parts):
            out[rel.as_posix()] = f
    return out


def build_bundle(app: Path, out: Path, templates: Path) -> list[str]:
    """Write `_worker.js` and the neutral page into the empty folder `out`; returns the paths of the app."""
    files = {}
    for name, path in app_files(app).items():
        kind = _TYPES.get(path.suffix.lower()) or mimetypes.guess_type(name)[0] or "application/octet-stream"
        files[name] = [kind, base64.b64encode(path.read_bytes()).decode("ascii")]
    if "index.html" not in files:
        raise ValueError("the app has no index.html")
    literal = json.dumps(json.dumps(files))  # a JavaScript string holding JSON
    template = (templates / "worker.js").read_text(encoding="utf-8")
    if template.count('"__FILES__"') != 1:
        raise ValueError("templates/worker.js must hold one \"__FILES__\" placeholder")
    worker = template.replace('"__FILES__"', literal)
    size = len(gzip.compress(worker.encode("utf-8")))
    if size > MAX_WORKER:
        raise ValueError(f"the prototype is too big to publish ({size / 1e6:.1f} MB compressed, limit "
                         f"{MAX_WORKER / 1e6:.0f} MB); use smaller pictures")
    out.mkdir(parents=True, exist_ok=True)
    if any(out.iterdir()):
        raise ValueError("the bundle folder is not empty")
    (out / "_worker.js").write_text(worker, encoding="utf-8", newline="\n")
    shutil.copyfile(templates / "unavailable.html", out / "index.html")
    return list(files)


@contextmanager
def _bundle(root: Path, commit: str, templates: Path) -> Iterator[tuple[Path, list[str]]]:
    with exported_app(root, commit) as app, tempfile.TemporaryDirectory(prefix="zavisha-publish-",
                                                                        ignore_cleanup_errors=True) as tmp:
        out = Path(tmp) / "bundle"
        yield out, build_bundle(app, out, templates)


def check_shown(root: Path, commit: str) -> list[CheckResult]:
    """The checks of `proto.py check` on the committed app; the sources of the map are looked up in the commit."""
    with tempfile.TemporaryDirectory(prefix="zavisha-check-", ignore_cleanup_errors=True) as tmp, \
            exported_app(root, commit) as app:
        base = Path(tmp)
        screens = base / "screens.yml"
        screens.write_bytes(_git(root, "show", f"{commit}:./{MAP_PATH}"))
        doc = yaml.safe_load(screens.read_text(encoding="utf-8"))
        for entry in (doc or {}).get("screens") or []:
            source = entry.get("source") if isinstance(entry, dict) else None
            if source and (base / source).resolve().is_relative_to(base.resolve()):
                try:
                    kind = _git(root, "cat-file", "-t", f"{commit}:./{source}").strip()
                except ValueError:
                    continue
                folder = base / source if kind == b"tree" else (base / source).parent
                folder.mkdir(parents=True, exist_ok=True)
                if kind != b"tree":
                    (base / source).touch()
        return check_app(app, screens, base)


# --- wrangler ------------------------------------------------------------------------------------------------

class Wrangler:
    """The pinned wrangler through npx. Without `allow_download` npx may only use a copy it already has."""

    def __init__(self, allow_download: bool = False, run: Callable = run_bounded, which: Callable = shutil.which) -> None:
        self.npx = which("npx")
        if not self.npx:
            raise PublishError("Node.js is needed to publish: install Node.js LTS (https://nodejs.org/)")
        self.allow_download, self._run = allow_download, run

    def __call__(self, cwd: Path, *args: str, env: dict[str, str] | None = None) -> subprocess.CompletedProcess:
        full = {**scrubbed_env(prefixes=("CLOUDFLARE_",)), "WRANGLER_SEND_METRICS": "false", "NO_COLOR": "1", "CI": "1",
                **(env or {})}
        # `--yes=false`, never `--no`: npx would take the package for the value of `--no` and drop it
        return self._run([self.npx, "--yes" if self.allow_download else "--yes=false", WRANGLER, *args], cwd=cwd, env=full,
                         timeout=WRANGLER_TIMEOUT_S)

    def ready(self, cwd: Path) -> None:
        version = self(cwd, "--version")
        if version.returncode != 0 or WRANGLER.split("@")[1] not in (version.stdout or ""):
            raise PublishError(f"{WRANGLER} (Cloudflare's tool, from npm) is not on this computer yet; after the user "
                               "agreed to the download, run the command again with --allow-wrangler-download")
        if self(cwd, "whoami", "--json").returncode != 0:
            raise PublishError(f"not signed in to Cloudflare; the user runs in their own terminal: npx {WRANGLER} login")


def _failure(step: str, done: subprocess.CompletedProcess) -> PublishError:
    tail = " ".join((done.stderr or done.stdout or "").split())[-400:]
    return PublishError(f"{step} failed: " + re.sub(r"\S+@\S+", "<e-mail>", tail))


def secret_command(project: str) -> str:
    return f"npx {WRANGLER} pages secret put {SECRET} --project-name {project}"


# --- the record ----------------------------------------------------------------------------------------------

def load_record(root: Path) -> list[dict]:
    path = Path(root) / RECORD
    if not path.is_file():
        return []
    doc = yaml.safe_load(path.read_text(encoding="utf-8"))
    entries = doc.get("projects") if isinstance(doc, dict) else None
    if not isinstance(entries, list) or not all(isinstance(e, dict) and e.get("project") for e in entries):
        raise ValueError(f"{RECORD} must hold a `projects:` list")
    return entries


def _save(root: Path, entries: list[dict]) -> None:
    path = Path(root) / RECORD
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("# Published prototypes, written by proto.py. `live` means the address still answers.\n"
                    + yaml.safe_dump({"projects": entries}, allow_unicode=True, sort_keys=False),
                    encoding="utf-8", newline="\n")


def _entry(entries: list[dict], project: str) -> dict:
    for entry in entries:
        if entry["project"] == project and entry.get("state") != "taken-down":
            return entry
    raise ValueError(f"{project} is not an open project in {RECORD}")


# --- commands ------------------------------------------------------------------------------------------------

def setup(root: Path, ref: str, project: str, templates: Path, now: datetime, wrangler: Wrangler) -> list[CheckResult]:
    """Create the empty Pages project, so that the user can set the password before anything is published."""
    check_project_name(project)
    entries = load_record(root)
    if any(e["project"] == project and e.get("state") != "taken-down" for e in entries):
        raise ValueError(f"{project} is already in {RECORD}")
    commit = resolve_ref(root, ref)
    failed = [r for r in check_shown(root, commit) if r.status is not CheckStatus.PASSED]
    if failed:
        return failed
    with _bundle(root, commit, templates) as (folder, _):
        wrangler.ready(folder)
        done = wrangler(folder, "pages", "project", "create", project, "--production-branch", BRANCH,
                        "--compatibility-date", COMPATIBILITY_DATE)
        if done.returncode != 0:
            raise _failure("creating the project", done)
    # recorded before anything is published, so an interrupted run leaves no project nobody knows about
    entries.append({"project": project, "state": "created", "created": now.date().isoformat(), "url": None,
                    "deployments": []})
    _save(root, entries)
    return [_r("prototype.publish.project", CheckStatus.PASSED, f"{project} is created and empty", RECORD),
            _r("prototype.publish.password", CheckStatus.UNVERIFIED,
               f"the user sets the password (at least 12 characters) in their own terminal: {secret_command(project)}")]


def publish(root: Path, ref: str, project: str, templates: Path, now: datetime, wrangler: Wrangler,
            fetch: Callable | None = None, wait: float = VERIFY_WAIT_S) -> list[CheckResult]:
    """Deploy the committed prototype to its project, record the address and check that it asks for the password."""
    entries = load_record(root)
    entry = _entry(entries, check_project_name(project))
    commit = resolve_ref(root, ref)
    failed = [r for r in check_shown(root, commit) if r.status is not CheckStatus.PASSED]
    if failed:
        return failed
    with _bundle(root, commit, templates) as (folder, files):
        wrangler.ready(folder)
        # recorded before the upload: an interrupted run may have published a copy under an address nobody was told
        entry["deployments"] = [d for d in entry["deployments"] if d["url"]]
        entry["deployments"].append({"url": None, "date": now.date().isoformat(), "branch": ref, "commit": commit,
                                     "files": files})
        entry["state"] = "deploying"
        _save(root, entries)
        report = folder.parent / "wrangler.ndjson"
        done = wrangler(folder, "pages", "deploy", str(folder), "--project-name", project, "--branch", BRANCH,
                        "--commit-hash", commit, "--commit-message", "prototype", "--commit-dirty=false", "--no-bundle",
                        env={"WRANGLER_OUTPUT_FILE_PATH": str(report)})
        url = _deployed_url(report, done.stdout or "")
        if done.returncode != 0 and url is None:
            raise _failure("the deployment", done)
    if url is None:
        raise PublishError(f"wrangler named no address; look at the project {project} in the Cloudflare dashboard, and "
                           "take it down if it is there")
    entry["url"] = "https://" + _URL_RE.fullmatch(url).group(1)
    entry["state"] = "live"
    entry["deployments"][-1]["url"] = url
    _save(root, entries)
    return [_r("prototype.publish.deployed", CheckStatus.PASSED, entry["url"], RECORD),
            *verify([entry["url"], url], files, fetch=fetch, wait=wait)]


def _deployed_url(report: Path, stdout: str) -> str | None:
    lines = report.read_text(encoding="utf-8").splitlines() if report.is_file() else []
    for line in reversed(lines):
        try:
            event = json.loads(line)
        except ValueError:
            continue
        if isinstance(event, dict) and str(event.get("type", "")).startswith("pages-deploy") and event.get("url"):
            m = _URL_RE.fullmatch(str(event["url"]))
            return m.group(0).rstrip("/") if m else None
    m = _URL_RE.search(stdout)
    return m.group(0).rstrip("/") if m else None


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


def _fetch(url: str) -> tuple[int | None, dict[str, str]]:
    """(status, lower-case headers) of a request without a password; status None when nothing answers."""
    request = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0", "Cache-Control": "no-cache"})
    try:
        with urllib.request.build_opener(_NoRedirect).open(request, timeout=20) as response:
            return response.status, {k.lower(): v for k, v in response.headers.items()}
    except urllib.error.HTTPError as exc:
        with exc:
            return exc.code, {k.lower(): v for k, v in exc.headers.items()}
    except (urllib.error.URLError, OSError):
        return None, {}


def _is_ours(status: int | None, headers: dict[str, str]) -> bool:
    return status == 401 and 'realm="Prototype"' in headers.get("www-authenticate", "")


def verify(addresses: list[str], files: list[str], fetch: Callable | None = None, wait: float = VERIFY_WAIT_S,
           sleep: Callable = time.sleep) -> list[CheckResult]:
    """Ask for the start page and every file without a password: only 401 with noindex is a pass."""
    fetch = fetch or _fetch
    cid = "prototype.publish.locked"
    results = []
    for address in dict.fromkeys(addresses):
        deadline = time.monotonic() + wait
        status, headers = fetch(address + "/")
        # a new address needs a moment; an answer of 200 is never waited out
        while status not in (200, 401, 503) and time.monotonic() < deadline:
            sleep(5)
            status, headers = fetch(address + "/")
        if status == 503:
            results.append(_r(cid, CheckStatus.UNVERIFIED, "no password of at least 12 characters is set, so nobody can "
                              "open the prototype; set it and publish again (it counts from the next deployment)", address))
            continue
        if status not in (200, 401):
            results.append(_r(cid, CheckStatus.UNVERIFIED, f"no usable answer yet (status {status}); check again", address))
            continue
        open_paths, unclear, unindexed = [], [], False
        for path in ["", *files]:
            status, headers = (status, headers) if path == "" else fetch(f"{address}/{urllib.parse.quote(path)}")
            if status is None or status >= 500 or status == 429:
                unclear.append(path or "/")
            elif not _is_ours(status, headers):
                open_paths.append(f"{path or '/'} ({status})")
            elif "noindex" not in headers.get("x-robots-tag", ""):
                unindexed = True
        if open_paths:
            results.append(_r(cid, CheckStatus.FAILED, "answered without a password: " + ", ".join(open_paths)
                              + "; take it down now", address))
        elif unindexed:
            results.append(_r(cid, CheckStatus.FAILED, "no noindex header; take it down", address))
        elif unclear:
            results.append(_r(cid, CheckStatus.UNVERIFIED, "no usable answer for: " + ", ".join(unclear), address))
        else:
            results.append(_r(cid, CheckStatus.PASSED, f"the start page and {len(files)} file(s) ask for the password", address))
    return results


def verify_recorded(root: Path, project: str, fetch: Callable | None = None, wait: float = 0) -> list[CheckResult]:
    entry = _entry(load_record(root), project)
    if not entry.get("deployments"):
        return [_r("prototype.publish.locked", CheckStatus.SKIPPED, f"nothing is published in {project} yet")]
    results, main_checked = [], False
    for deployment in reversed(entry["deployments"]):  # every old deployment keeps its own address
        if not deployment["url"]:
            results.append(_r("prototype.publish.locked", CheckStatus.UNVERIFIED, "a publication was interrupted and its "
                              "address is unknown; publish again or take the project down", RECORD))
            continue
        addresses = [deployment["url"]]
        if entry["url"] and not main_checked:
            addresses, main_checked = [entry["url"], *addresses], True
        results += verify(addresses, deployment["files"], fetch=fetch, wait=wait)
    return results


def _gone(status: int | None) -> bool:
    """What an address without a project answers: not found, or Cloudflare's own "no origin" codes."""
    return status in (404, 410, 522, 530)


def take_down(root: Path, project: str, now: datetime, wrangler: Wrangler, fetch: Callable | None = None,
              wait: float = VERIFY_WAIT_S, sleep: Callable = time.sleep) -> list[CheckResult]:
    """Delete a recorded Pages project with all its deployments, then check that its addresses stopped answering.

    The project stays open in the record, as `deleting`, until every address is seen to be gone; running it again
    after that is safe."""
    fetch = fetch or _fetch
    entries = load_record(root)
    entry = _entry(entries, check_project_name(project))
    addresses = list(dict.fromkeys(a for a in [entry.get("url"), *(d["url"] for d in entry["deployments"])] if a))
    with tempfile.TemporaryDirectory(prefix="zavisha-takedown-", ignore_cleanup_errors=True) as tmp:
        wrangler.ready(Path(tmp))
        done = wrangler(Path(tmp), "pages", "project", "delete", project, "--yes")
    missing = done.returncode != 0 and bool(_NOT_FOUND_RE.search(f"{done.stderr}\n{done.stdout}"))
    if done.returncode != 0 and not missing:
        raise _failure("deleting the project", done)
    if missing and not addresses:
        raise PublishError(f"the signed-in Cloudflare account has no project {project}, and no address is recorded to "
                           "check; look in the Cloudflare dashboard, also of other accounts")
    entry["state"] = "deleting"
    _save(root, entries)
    results = [_r("prototype.publish.deleted", CheckStatus.UNVERIFIED if missing else CheckStatus.PASSED,
                  f"the signed-in account has no project {project}; it may be deleted already or stand in another account"
                  if missing else f"{project} is deleted at Cloudflare", RECORD)]
    deadline = time.monotonic() + wait
    left = {a: None for a in addresses}
    while True:
        left = {a: answer[0] for a in left if not _gone((answer := fetch(a + "/"))[0])}
        if left and all(s is None for s in left.values()) and fetch(CONTROL_URL)[0] is not None:
            left = {a: s for a in left if (s := fetch(a + "/")[0]) is not None and not _gone(s)}  # only they are silent
        if not left or time.monotonic() >= deadline:
            break
        sleep(5)
    results += [_r("prototype.publish.gone", CheckStatus.UNVERIFIED, "not seen to be gone (" + ("no answer" if s is None
                   else f"status {s}") + "); run take-down again in a few minutes", a) for a, s in left.items()]
    if not left:
        entry.update(state="taken-down", taken_down=now.date().isoformat())
        _save(root, entries)
        if addresses:
            results.append(_r("prototype.publish.gone", CheckStatus.PASSED,
                              f"{len(addresses)} address(es) no longer answer"))
    return results


def list_recorded(root: Path) -> list[CheckResult]:
    entries = load_record(root)
    return [_r("prototype.publish.recorded", CheckStatus.PASSED,
               f"{e['project']}: {e.get('state')}, {e.get('url') or 'nothing published'}, "
               f"{len(e.get('deployments') or [])} deployment(s)") for e in entries] or \
        [_r("prototype.publish.recorded", CheckStatus.PASSED, "no published prototype is recorded on this branch")]
