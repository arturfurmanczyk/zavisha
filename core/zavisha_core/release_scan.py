"""The secret scan, the dependency scan and the test commands of a release.

Both scans look at a clean copy of the target commit, made without network, so a scanner never sees an untracked
file of the user. A scanner is a local program, else a Docker image pinned by digest, else the scan is skipped;
nothing is ever pulled or installed. Notes and findings never hold output of a command or a found secret.

Gitleaks: `git` and `dir` commands, https://github.com/gitleaks/gitleaks/tree/v8.30.1#usage
OSV-Scanner: `scan source`, https://google.github.io/osv-scanner/usage/scan-source/ ; exit codes in
https://github.com/google/osv-scanner/blob/v2.8.1/cmd/osv-scanner/internal/cmd/run.go
"""
from __future__ import annotations

import json
import os
import shutil
import stat
import subprocess
import tempfile
import uuid
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path
from urllib.parse import quote

from . import release_spec as spec
from .child_env import scrubbed_env
from .spec_engine import run_bounded

# Index digests of the tags v8.30.1 and v2.8.1, read from the ghcr.io registry on 2026-12-28.
GITLEAKS_IMAGE = "ghcr.io/gitleaks/gitleaks@sha256:c00b6bd0aeb3071cbcb79009cb16a60dd9e0a7c60e2be9ab65d25e6bc8abbb7f"
OSV_IMAGE = "ghcr.io/google/osv-scanner@sha256:d643fe87a1690564aad3675d994a2b602b03ac8284f54ee832b2222d0c0c2612"

FOUND = 42                 # gitleaks exit code for "found": its own default, 1, also means a crash
OSV_DONE = (0, 1)          # nothing found / vulnerabilities found
OSV_NO_PACKAGES = 128
GIT_TIMEOUT_S = 300
SCAN_TIMEOUT_S = 900
DOCKER_TIMEOUT_S = 60
_LEAK_FIELDS = ("RuleID", "File", "StartLine", "Commit")   # no field that could hold the match or the line
_NOT_RUN = {"secrets": "the secret scan was not run", "dependencies": "the dependency scan was not run"}


# --- the clean copy ---

def _git_env() -> dict[str, str]:
    """No configuration of the user or the machine: it could change what `git log -p` prints or run a filter."""
    env = scrubbed_env()
    env.update(GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_NOSYSTEM="1", GIT_LFS_SKIP_SMUDGE="1",
               GIT_TERMINAL_PROMPT="0")
    return env


def _make_copy(root: Path, target: str, copy: Path, run: Callable) -> bool:
    hooks_off = ["-c", f"core.hooksPath={os.devnull}"]
    here = ["git", "-C", str(copy), *hooks_off]
    steps = (
        (["git", "init", "--quiet", "--template=", str(copy)], _git_env()),
        # the user's configuration stays for this one step: `safe.directory` is read only from there
        ([*here, "-c", "protocol.allow=never", "-c", "protocol.file.allow=always", "fetch", "--quiet", "--no-tags",
          "--no-recurse-submodules", str(Path(root).resolve()), target], scrubbed_env()),
        # no symlinks: a committed link must not lead a scanner out of the copy
        ([*here, "-c", "core.autocrlf=false", "-c", "core.symlinks=false", "-c", "core.longpaths=true",
          "checkout", "--quiet", "--detach", target], _git_env()),
    )
    try:
        return all(run(cmd, timeout=GIT_TIMEOUT_S, env=env).returncode == 0 for cmd, env in steps)
    except (OSError, subprocess.SubprocessError):
        return False


def _remove(folder: Path) -> None:
    """Git makes its objects read-only, which stops a plain removal on Windows."""
    for parent, _, names in os.walk(folder):
        for name in names:
            path = os.path.join(parent, name)
            if not os.path.islink(path):
                try:
                    os.chmod(path, stat.S_IREAD | stat.S_IWRITE)
                except OSError:
                    pass
    shutil.rmtree(folder, ignore_errors=True)


@contextmanager
def _workspace(root: Path, target: str, run: Callable) -> Iterator[tuple[Path, Path] | None]:
    """(clean copy, folder for reports), or None when the copy cannot be made. Both are removed afterwards."""
    work = Path(tempfile.mkdtemp(prefix="zavisha-scan-")).resolve()
    try:
        copy, reports = work / "repo", work / "report"
        reports.mkdir()
        yield (copy, reports) if _make_copy(root, target, copy, run) else None
    finally:
        _remove(work)


# --- the scanner: local program, else Docker, else nothing ---

class _Scanner:
    def __init__(self, program: str, image: str, run: Callable, which: Callable, network: bool):
        self.run, self.image, self.network = run, image, network
        self.local = which(program)
        self.docker = None if self.local else which("docker")
        self.why_not = ""
        if self.local:
            self.source = f"local {program}"
        elif not self.docker:
            self.why_not = f"{program} is not installed and Docker was not found"
        elif not self._has_image():
            self.why_not = (f"{program} is not installed, and its image is not on this computer or Docker is not "
                            f"running; to get it: docker pull {image}")
        else:
            self.source = f"{program} in Docker"

    def _has_image(self) -> bool:
        try:
            done = self.run([self.docker, "image", "inspect", self.image], timeout=DOCKER_TIMEOUT_S,
                            env=scrubbed_env(prefixes=("DOCKER_",)))
        except (OSError, subprocess.SubprocessError):
            return False
        return done.returncode == 0

    def scan(self, args: Callable[[str], list[str]], report: str, copy: Path, reports: Path) -> int | None:
        """The exit code; None when the program did not finish. `args` gets the path of the report."""
        if self.local:
            return self._call([self.local, *args(str(reports / report))], copy, _git_env())
        name = f"zavisha-scan-{uuid.uuid4().hex[:12]}"
        cmd = [self.docker, "run", "--rm", "--pull=never", "--name", name,
               *([] if self.network else ["--network=none"]),
               "--mount", f"type=bind,source={copy},target=/repo,readonly",
               "--mount", f"type=bind,source={reports},target=/report",
               "--workdir", "/repo", self.image, *args(f"/report/{report}")]
        env = scrubbed_env(prefixes=("DOCKER_",))
        code = self._call(cmd, copy, env)
        if code is None:   # killing the client leaves the container running
            self._call([self.docker, "rm", "--force", name], copy, env)
        return code

    def _call(self, cmd: list[str], cwd: Path, env: dict[str, str]) -> int | None:
        try:
            return self.run(cmd, timeout=SCAN_TIMEOUT_S, cwd=cwd, env=env).returncode
        except (OSError, subprocess.SubprocessError):
            return None


def _result(scan_id: str, state: str, scope: spec.Scope, now: datetime, note: str,
            findings: tuple[spec.ScanFinding, ...] = (), minor: int = 0) -> spec.ScanResult:
    return spec.ScanResult(spec.RunResult(scan_id, state, scope.target, spec.now_text(now), note), findings, minor)


def _skipped(scan_id: str, scope: spec.Scope, now: datetime, why: str) -> spec.ScanResult:
    """A scan that did not run is a finding of its own, so that a person decides about it."""
    finding = spec.ScanFinding(f"scan:{scan_id}", f"{_NOT_RUN[scan_id]}: {why}", "", "unknown")
    return _result(scan_id, spec.SKIPPED, scope, now, why, (finding,))


def _check_commits(scope: spec.Scope) -> None:
    if not (spec.COMMIT_RE.fullmatch(scope.base) and spec.COMMIT_RE.fullmatch(scope.target)):
        raise spec.ReleaseError("release.target", "the scope needs full commit ids")


def _word(text: str) -> str:
    """A key is the first word of a table cell, so it holds no space and nothing the table changes."""
    return "".join(quote(c, safe="") if c.isspace() or c in "%|<>" else c for c in text)


def _relative(path: str, copy: Path | None = None) -> str:
    """A path of a report, as a path inside the project."""
    path = path.replace("\\", "/")
    for top in ([copy.as_posix()] if copy else []) + ["/repo"]:
        if os.path.normcase(path).startswith(os.path.normcase(top + "/")):
            return path[len(top) + 1:]
    return path.removeprefix("./")


def _read(path: Path) -> str | None:
    try:
        return path.read_text(encoding="utf-8")
    except (OSError, ValueError):
        return None


# --- secrets ---

def _read_leaks_json(text: str) -> list | None:
    """The report with every other field dropped while it is parsed: the secret is never kept."""
    try:
        data = json.loads(text, object_pairs_hook=lambda pairs: {k: v for k, v in pairs if k in _LEAK_FIELDS})
    except (ValueError, RecursionError):
        return None
    return data if isinstance(data, list) else None


def _leaks(text: str | None) -> list[tuple[str, str, int, str]] | None:
    """(rule, path, line, commit) rows; None when the report cannot be read."""
    data = None if text is None else _read_leaks_json(text)
    if data is None:
        return None
    rows = []
    for item in data:
        if not isinstance(item, dict):
            return None
        rule, path, line, commit = (item.get(field) for field in _LEAK_FIELDS)
        if not (isinstance(rule, str) and isinstance(path, str) and type(line) is int
                and isinstance(commit or "", str)):
            return None
        rows.append((rule, _relative(path), line, (commit or "")[:12]))
    return rows


def secrets(root: Path, scope: spec.Scope, mode: str, now: datetime, run: Callable = run_bounded,
            which: Callable = shutil.which) -> spec.ScanResult:
    """Gitleaks over the commits `base..target` and over the files of `target`."""
    _check_commits(scope)
    if mode != "auto":
        return _skipped("secrets", scope, now, "it is turned off in the release profile")
    scanner = _Scanner("gitleaks", GITLEAKS_IMAGE, run, which, network=False)
    if scanner.why_not:
        return _skipped("secrets", scope, now, scanner.why_not)
    # a merge has no diff of its own by default, and a secret can be added while a conflict is solved
    history = f"--log-opts=--full-history --diff-merges=first-parent --no-ext-diff --no-textconv {scope.base}..{scope.target}"
    found: dict[tuple[str, str, int], list[str]] = {}   # place -> the commits, "" for the files of the target
    broken, own_rules = [], ""
    with _workspace(root, scope.target, run) as folders:
        if folders is None:
            return _result("secrets", spec.UNVERIFIED, scope, now, "the clean copy of the target could not be made")
        if (folders[0] / ".gitleaks.toml").is_file():
            own_rules = ", with the project's own rules from .gitleaks.toml"
        for command, extra, label in (("git", [history], "commits"), ("dir", [], "files")):
            report = f"{command}.json"
            code = scanner.scan(lambda out: [command, "--no-banner", "--redact=100", "--ignore-gitleaks-allow", f"--exit-code={FOUND}",
                                             "--report-format=json", f"--report-path={out}", *extra, "."],
                                report, *folders)
            rows = _leaks(_read(folders[1] / report))
            for rule, path, line, commit in rows or ():
                commits = found.setdefault((rule, path, line), [])
                # a line found in a commit is not listed again for the files of the target
                if commit not in commits and (command == "git" or not commits):
                    commits.append(commit)
            # "found" must come with findings and "nothing found" without: anything else is a failed run
            if rows is None or code not in (0, FOUND) or (code == FOUND) != bool(rows):
                broken.append(label)
    findings = []
    for (rule, path, line), commits in found.items():
        for commit in commits:
            where = f"in commit {commit}" if commit else "in the files of the target"
            findings.append(spec.ScanFinding(_word(f"{rule}:{path}:{line}:{commit or 'files'}"),
                                             f"secret matched by the rule {rule} {where}; line for .gitleaksignore "
                                             f"if it is a false alarm: {path}:{rule}:{line}", f"{path}:{line}",
                                             "critical"))
    if broken:
        state = spec.UNVERIFIED
        note = f"{scanner.source} failed on the {' and the '.join(broken)}; {len(findings)} finding(s) read"
    else:
        state = spec.FAILED if findings else spec.PASSED
        note = f"{scanner.source} scanned the commits and the files{own_rules}; {len(findings)} finding(s)"
    return _result("secrets", state, scope, now, note, tuple(findings))


# --- dependencies ---

def _severity(score: object) -> str:
    try:
        value = float(score)
    except (TypeError, ValueError):
        return "unknown"
    if value >= 9.0:
        return "critical"
    if value >= 7.0:
        return "high"
    if value >= 4.0:
        return "medium"
    return "low" if value > 0 else "unknown"


def _rank(severity: str) -> int:
    """Higher is worse. Without a score the worst can not be ruled out, so only `critical` is above `unknown`."""
    return ("low", "medium", "high", "unknown", "critical").index(severity)


def _vulnerabilities(text: str | None, copy: Path) -> dict[str, dict] | None:
    """key -> severity, package, versions and lockfiles; None when the report cannot be read."""
    found: dict[str, dict] = {}
    try:
        results = json.loads(text)["results"]
        for result in results if results is not None else []:
            source = _relative(str(result["source"]["path"]), copy)
            for package in result["packages"]:
                info = package["package"]
                name, ecosystem, version = str(info["name"]), str(info["ecosystem"]), str(info.get("version", ""))
                groups = package.get("groups") or []
                if package.get("vulnerabilities") and not groups:
                    return None
                for group in groups:
                    key = _word(f"{sorted(group['ids'])[0]}:{ecosystem}/{name}")
                    severity = _severity(group.get("max_severity"))
                    entry = found.setdefault(key, {"severity": severity, "name": name, "versions": set(),
                                                   "sources": set()})
                    entry["severity"] = max(entry["severity"], severity, key=_rank)
                    entry["versions"].add(version)
                    entry["sources"].add(source)
    except (ValueError, KeyError, TypeError, IndexError, AttributeError, RecursionError):
        return None
    return found


def dependencies(root: Path, scope: spec.Scope, mode: str, now: datetime, run: Callable = run_bounded,
                 which: Callable = shutil.which) -> spec.ScanResult:
    """OSV-Scanner over the lockfiles of `target`. It sends names and versions of libraries to the OSV database."""
    _check_commits(scope)
    if mode != "auto":
        return _skipped("dependencies", scope, now, "it is turned off in the release profile")
    scanner = _Scanner("osv-scanner", OSV_IMAGE, run, which, network=True)
    if scanner.why_not:
        return _skipped("dependencies", scope, now, scanner.why_not)
    # no resolving and no call analysis: they ask other services or build the project's code
    args = lambda out: ["scan", "source", "--recursive", "--no-ignore", "--no-resolve", "--no-call-analysis=all",
                        "--format=json", f"--output-file={out}", "."]
    with _workspace(root, scope.target, run) as folders:
        if folders is None:
            return _result("dependencies", spec.UNVERIFIED, scope, now,
                           "the clean copy of the target could not be made")
        code = scanner.scan(args, "osv.json", *folders)
        if code == OSV_NO_PACKAGES:
            return _skipped("dependencies", scope, now, "no lockfile or manifest that can be read was found")
        found = _vulnerabilities(_read(folders[1] / "osv.json"), folders[0]) if code in OSV_DONE else None
    if found is None or (code == 1 and not found):
        why = "did not finish" if code is None else f"ended with exit code {code}"
        return _result("dependencies", spec.UNVERIFIED, scope, now,
                       f"{scanner.source} {why}, or its report cannot be read")
    findings = tuple(
        spec.ScanFinding(key, f"{entry['name']} {', '.join(sorted(entry['versions']))} has a known vulnerability",
                         ", ".join(sorted(entry["sources"])), entry["severity"])
        for key, entry in sorted(found.items()) if entry["severity"] in spec.NEEDS_DECISION)
    minor = len(found) - len(findings)
    note = f"{scanner.source} checked the lockfiles; {len(findings)} to decide, {minor} minor"
    return _result("dependencies", spec.FAILED if findings else spec.PASSED, scope, now, note, findings, minor)


# --- the test commands ---

def tests(root: Path, profile: spec.Profile, target: str, now: Callable[[], datetime], run: Callable = run_bounded,
          which: Callable = shutil.which) -> list[spec.RunResult]:
    """Every command of `profile.tests` in the project folder, in order, without a shell. Output is not kept."""
    results = []
    for command in profile.tests:
        program = command.run[0]
        # a program given as a path is relative to the project, not to the folder this process runs in
        found = which(str(Path(root) / program) if os.path.dirname(program) else program)
        if not found:
            state, note = spec.UNVERIFIED, f"the program '{program}' was not found"
            end = now()
        else:
            start = now()
            try:
                code = run([found, *command.run[1:]], cwd=root, timeout=command.timeout_min * 60).returncode
                state = spec.PASSED if code == 0 else spec.FAILED
                note = f"exit code {code}"
            except subprocess.TimeoutExpired:
                state, note = spec.FAILED, f"stopped at the time limit of {command.timeout_min} min"
            except OSError:
                state, note = spec.UNVERIFIED, "the program could not be started"
            end = now()
            if state != spec.UNVERIFIED:
                note += f" after {round((end - start).total_seconds())} s"
        results.append(spec.RunResult(f"tests.{command.id}", state, target, spec.now_text(end), note))
    return results
