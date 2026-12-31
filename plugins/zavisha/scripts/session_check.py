"""SessionStart hook: prints environment warnings as session context. Standard library only.

In an initialised project it prints only the two hints about reading outputs and writing commands when everything
is fine. Always exits 0. Outside a project initialised with /zavisha:init (no .zavisha/config.yml in the project
directory, the input cwd or a parent of either) it prints nothing at all.
"""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Callable

UV_HINT = (
    "WARNING: 'uv' not found on PATH; Zavisha checks and skill scripts need it. "
    "Install: winget install astral-sh.uv (see https://docs.astral.sh/uv/)."
)
SAC_WARNING = (
    "WARNING: Windows Smart App Control is on and uv would run Zavisha scripts on its own unsigned Python "
    "({path}); Windows blocks that interpreter, so every 'uv run --script' command fails. Fix: set the user "
    "environment variable UV_PYTHON_PREFERENCE=only-system (PowerShell: "
    "[Environment]::SetEnvironmentVariable('UV_PYTHON_PREFERENCE','only-system','User')) with a signed Python 3.11+ "
    "from python.org on PATH, then restart Claude; or remove uv's managed Python (uv python uninstall --all). "
    "See Troubleshooting in the Zavisha README."
)
SAC_KEY = r"SYSTEM\CurrentControlSet\Control\CI\Policy"
SAC_VALUE = "VerifiedAndReputablePolicyState"  # 0 off, 1 on (enforcing), 2 evaluation (not blocking)
OPTIONAL = {
    "codex": "info: 'codex' not found; optional cross-model review is unavailable.",
    "ollama": "info: 'ollama' not found; optional local-model privacy checks are unavailable.",
}
GUARD_MISSING = (
    "WARNING: approval guard cannot run: vendored library missing "
    "- run scripts/sync_core.py / reinstall."
)


def environment_warnings(which: Callable[[str], str | None]) -> list[str]:
    lines: list[str] = []
    if not which("uv"):
        lines.append(UV_HINT)
    for tool, message in OPTIONAL.items():
        if not which(tool):
            lines.append(message)
    return lines


def smart_app_control_on() -> bool:
    """True when Windows Smart App Control is enforcing (registry state 1). False elsewhere or on any error."""
    if sys.platform != "win32":
        return False
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, SAC_KEY) as key:
            value, _ = winreg.QueryValueEx(key, SAC_VALUE)
        return value == 1
    except (OSError, ImportError):
        return False


def uv_managed_python(run: Callable = subprocess.run, which: Callable[[str], str | None] = shutil.which) -> str | None:
    """The uv-managed interpreter uv would pick for `uv run --script` (honours UV_PYTHON_PREFERENCE), else None.

    uv's managed builds (python-build-standalone) are not Authenticode-signed, which Smart App Control blocks."""
    if not which("uv"):
        return None
    try:
        kwargs = dict(capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=5,
                      stdin=subprocess.DEVNULL)
        found = run(["uv", "python", "find", "--system", ">=3.11"], **kwargs)
        managed = run(["uv", "python", "dir"], **kwargs)
    except (OSError, subprocess.SubprocessError):
        return None
    if found.returncode != 0 or managed.returncode != 0:
        return None
    path, root = (found.stdout or "").strip(), (managed.stdout or "").strip()
    if not path or not root:
        return None
    norm = lambda p: os.path.normcase(os.path.abspath(p)).rstrip("\\/")  # noqa: E731
    return path if norm(path).startswith(norm(root) + os.sep) else None


def smart_app_control_warning(sac_on: Callable[[], bool] | None = None,
                              managed: Callable[[], str | None] | None = None) -> str | None:
    """A warning when Smart App Control is on and uv would start an unsigned managed Python, else None."""
    if not (sac_on or smart_app_control_on)():
        return None
    path = (managed or uv_managed_python)()
    return SAC_WARNING.format(path=path) if path else None


# Inline copy of zavisha_core.project.zavisha_active (this hook runs with plain python and does not import
# zavisha_core for it); tests/test_hook_scope.py keeps the two equal.
def zavisha_active(hook_input: object) -> bool:
    """True when the project directory or the hook input `cwd` lies in a project initialised with Zavisha.

    The project directory is $CLAUDE_PROJECT_DIR, else the hook input `cwd`. Both are checked, so an agent that
    changes directory out of an initialised project is still guarded. A folder counts when it or a parent holds
    `.zavisha/config.yml`, or when it lies in a git repository whose local git config sets `zavisha.initialised`
    (the lasting marker the hooks write in an initialised project) or where HEAD or a branch (local or
    remote-tracking) holds `.zavisha/config.yml`. Git runs only in a repository without the file (at most three
    calls, 5 s timeout each; a timeout counts as initialised). Other errors count as not initialised.
    """
    try:
        cwd = hook_input.get("cwd") if isinstance(hook_input, dict) else None
        cwd = cwd if isinstance(cwd, str) and cwd else None
        project = os.environ.get("CLAUDE_PROJECT_DIR") or cwd
        repos: list[Path] = []
        for start in dict.fromkeys(s for s in (project, cwd) if s):
            try:
                here = Path(start).resolve()
                nearest = None  # the nearest repository; its branches decide below
                for folder in (here, *here.parents):
                    if (folder / ".zavisha" / "config.yml").is_file():
                        return True
                    if nearest is None and (folder / ".git").exists():
                        nearest = folder
                if nearest is not None and nearest not in repos:
                    repos.append(nearest)
            except (OSError, ValueError, RuntimeError):
                continue
        for repo in repos:
            try:
                mark = subprocess.run(["git", "-C", str(repo), "config", "--local", "--get", "zavisha.initialised"],
                                      capture_output=True, text=True, timeout=5, stdin=subprocess.DEVNULL)
                if mark.returncode == 0 and mark.stdout.strip().lower() in ("true", "yes", "on", "1"):
                    return True
                refs = subprocess.run(["git", "-C", str(repo), "for-each-ref", "--format=%(refname)",
                                       "refs/heads", "refs/remotes"], capture_output=True, text=True,
                                      timeout=5, stdin=subprocess.DEVNULL)
                if refs.returncode != 0:
                    continue
                names = ["HEAD"] + [r for r in refs.stdout.split() if r and not r.endswith("/HEAD")]
                batch = subprocess.run(["git", "-C", str(repo), "cat-file", "--batch-check"],
                                       input="".join(f"{r}:.zavisha/config.yml\n" for r in names),
                                       capture_output=True, text=True, timeout=5)
                if any(line.split()[1:2] == ["blob"] for line in batch.stdout.splitlines()):
                    return True
            except subprocess.TimeoutExpired:
                return True
            except (OSError, ValueError, subprocess.SubprocessError):
                continue
    except Exception:
        return False
    return False


CONVERSATION_RE = re.compile(r"""^conversation_language:[ \t]*["']?([a-z]{2,3}(?:-[A-Za-z]+)?)["']?[ \t]*(?:#.*)?$""",
                             re.MULTILINE)
CONVERSATION_HINT = ("Zavisha: talk to the user in '{lang}' (conversation_language in .zavisha/config.yml): "
                     "messages, task lists, questions and progress notes. Commands, file names and config "
                     "values stay in English.")
OUTPUT_HINT = ("Zavisha: read a background task output (tasks/<id>.output) or a saved tool result "
               "(tool-results/<id>.txt) with the Read tool; a shell command that names one together with another "
               "program, a variable or a pattern is blocked.")
COMMAND_HINT = ("Zavisha: the merge guard can block a command it cannot read. Change files with the Edit and Write "
                "tools, not with sed -i, python -c or printf; run a git commit that has a multi-line message as its "
                "own command; do not start a program or script through a variable ($PY x, bash $F).")


def conversation_hint(project_dir: Path) -> str | None:
    """The language instruction when .zavisha/config.yml sets conversation_language to a code, else None.

    Standard library only, so the top-level key is read with a regex; `auto` and anything else give None.
    """
    path = Path(project_dir) / ".zavisha" / "config.yml"
    if not path.is_file():
        return None
    match = CONVERSATION_RE.search(path.read_text(encoding="utf-8", errors="replace"))
    return CONVERSATION_HINT.format(lang=match.group(1)) if match else None


SELF_TEST_INPUT = json.dumps({
    "tool_name": "Bash",
    "tool_input": {"command": "uv run --script approve.py x.md --by test"},
    "cwd": ".",
})
NOT_ACTIVE = "WARNING: approval guard is NOT active: {reason}."
# Must stay well below the SessionStart hook "timeout" in hooks/hooks.json,
# so a slow self-test produces a warning instead of being killed silently.
SELF_TEST_TIMEOUT = 20


def guard_self_test(plugin_root: Path, run: Callable = subprocess.run, python: str | None = None) -> str | None:
    """None if the guard hook demonstrably blocks an approve.py command, else a warning.

    The hook runs on the same interpreter as this hook (plain `python` in hooks/hooks.json), standard library
    only, so the self-test needs neither uv nor network access."""
    plugin_root = Path(plugin_root)
    if not (plugin_root / "lib" / "zavisha_core" / "guard.py").is_file():
        return GUARD_MISSING
    hook = plugin_root / "scripts" / "guard_hook.py"
    try:
        proc = run([python or sys.executable, str(hook)], input=SELF_TEST_INPUT, capture_output=True,
                   text=True, encoding="utf-8", errors="replace", timeout=SELF_TEST_TIMEOUT)
    except subprocess.TimeoutExpired:
        return NOT_ACTIVE.format(reason=f"self-test timed out after {SELF_TEST_TIMEOUT} s "
                                 "(start a new session to recheck)")
    except (OSError, subprocess.SubprocessError) as exc:
        return NOT_ACTIVE.format(reason=f"self-test could not run ({exc})")
    if proc.returncode != 2:
        detail = (proc.stderr or "").strip().splitlines()[-1:] or [""]
        return NOT_ACTIVE.format(reason=f"self-test exit code {proc.returncode}, expected 2 {detail[0]}".strip())
    return None


def _hook_input() -> object:
    try:
        return json.loads(sys.stdin.buffer.read().decode("utf-8"))
    except Exception:
        return None


def mark_project(hook_input: object) -> None:
    """Write the lasting git-config marker (zavisha_core.project.mark_initialised) in an initialised project.
    The vendored library is imported here only; any failure is ignored, so this hook stays standard-library safe."""
    try:
        lib = str(Path(__file__).resolve().parents[1] / "lib")
        if lib not in sys.path:
            sys.path.insert(0, lib)
        from zavisha_core.project import mark_initialised
        mark_initialised(hook_input)
    except Exception:
        pass


def main() -> int:
    hook_input = _hook_input()
    if not zavisha_active(hook_input):
        return 0
    mark_project(hook_input)
    lines = environment_warnings(shutil.which)
    try:
        sac = smart_app_control_warning()
    except Exception:  # never let an environment probe break the session start
        sac = None
    if sac:
        lines.append(sac)
    problem = guard_self_test(Path(__file__).resolve().parents[1])
    if problem:
        lines.append(problem)
    project_dir = Path(os.environ.get("CLAUDE_PROJECT_DIR") or Path.cwd())
    try:
        hint = conversation_hint(project_dir)
    except OSError:
        hint = None
    if hint:
        lines.append(hint)
    lines.append(OUTPUT_HINT)
    lines.append(COMMAND_HINT)
    sys.stdout.write("\n".join(lines) + "\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
