"""PreToolUse hook: blocks agent routes to approval and writes to the session records.

Exit 2 with the reason on stderr = block. Exit 0 with a PreToolUse JSON on stdout holding
`permissionDecision: "allow"` = an approval call checked against the user's click, let through without
a second permission dialog. Exit 0 with no JSON = no objection (the normal permission flow applies).
Fail closed for approvals, releases and merges into main/master: when the input mentions one and cannot be
parsed, or the check raises, the hook blocks; for any other input those errors allow, so a broken hook does not
stop ordinary work.
Scope (1.1.1): everything acts only in a project initialised with /zavisha:init: .zavisha/config.yml in the project
directory, the input cwd, or a parent of either, or a branch of their git repository holding that file; for a file
tool also the target file's folders. Elsewhere only Zavisha's own approval script, release script and plugin
attestation files are checked (decide_zavisha_markers); for anything else the hook exits 0 at once and prints
nothing.

Runs on plain `python` (standard library only), not `uv run`, so a blocked or missing uv-managed interpreter
cannot lock the session out of every tool (uv exits 2 when it cannot start Python, which Claude Code reads as a
block). If the vendored library cannot be loaded (missing, or Python older than 3.11), the hook falls back to a
standard-library check: it blocks only input naming approval, release or a merge into main/master, and allows
everything else with a warning on stderr that names the fix."""
from __future__ import annotations

import json
import os
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))

# Kept equal to zavisha_core.guard.FAIL_CLOSED_MARKERS by tests/test_hook_fallback.py; used only when the library
# cannot be loaded.
FALLBACK_MARKERS = ("approve.py", "zavisha_core.approval", "from zavisha_core import approval", "skill_attest.py",
                    "zavisha_core.eval.release", "from zavisha_core.eval import release", "attestation.yml",
                    "flags.py decide", "flags.py unlink", 'flags.py\\" decide', 'flags.py\\" unlink',
                    "flags.py' decide", "flags.py' unlink",
                    "zavisha_core.flags", "from zavisha_core import flags")
FALLBACK_MERGE_RE = re.compile(r"\b(?:git|gh)\b.*\b(?:merge|push)\b.*\b(?:main|master)\b", re.DOTALL)
FIX_HINT = ("Fix: make `python` on PATH a Python 3.11+ from python.org, then reinstall the plugin "
            "(see docs: Troubleshooting).")

LIB_ERROR: str | None = None
if sys.version_info < (3, 11):
    LIB_ERROR = f"Python {sys.version_info.major}.{sys.version_info.minor} is older than 3.11"
else:
    try:
        from zavisha_core.guard import FAIL_CLOSED_MARKERS, decide, decide_zavisha_markers, names_zavisha
        from zavisha_core.merge_click import mentions_merge
        from zavisha_core.project import mark_initialised, target_in_project, zavisha_active
    except Exception as exc:  # noqa: BLE001 - any load failure takes the standard-library fallback below
        LIB_ERROR = f"cannot load the vendored library ({exc!r})"


def fallback(raw_bytes: bytes) -> int:
    """Library unavailable: block only input naming approval or release, or a git/gh shell command that merges or
    pushes to main/master (fail closed for the human-only steps); allow anything else, Write/Edit included (fail
    open, so ordinary work goes on). Never raises."""
    text = raw_bytes.decode("utf-8", errors="replace").lower()
    command = ""
    try:
        data = json.loads(raw_bytes.decode("utf-8"))
        tool_input = data.get("tool_input") if isinstance(data, dict) else None
        if isinstance(tool_input, dict) and isinstance(tool_input.get("command"), str):
            command = tool_input["command"].lower()
    except ValueError:
        command = text
    if any(m in text for m in FALLBACK_MARKERS) or FALLBACK_MERGE_RE.search(command):
        sys.stderr.write(f"zavisha guard: {LIB_ERROR}; blocking an approval, release or merge command until it "
                         f"is fixed. {FIX_HINT}\n")
        return 2
    sys.stderr.write(f"zavisha guard: {LIB_ERROR}; guard checks skipped, allowing. {FIX_HINT}\n")
    return 0


def _fail_closed(text: str, scoped: bool) -> bool:
    """Fail-closed basis on the lower-cased raw input. In an initialised project: an approval or release marker, or
    text that looks like a merge into main (R36b). Elsewhere: only Zavisha's own forms (names_zavisha)."""
    if scoped:
        return any(m in text for m in FAIL_CLOSED_MARKERS) or mentions_merge(text)
    return names_zavisha(text)


def main() -> int:
    if hasattr(sys.stderr, "reconfigure"):  # reasons quote Polish option texts the agent must copy exactly
        sys.stderr.reconfigure(encoding="utf-8", errors="replace")
    if LIB_ERROR is not None:
        try:
            return fallback(sys.stdin.buffer.read())
        except OSError:
            return 0
    try:
        raw_bytes = sys.stdin.buffer.read()
    except OSError as exc:
        if not zavisha_active(None):
            return 0
        sys.stderr.write(f"zavisha guard: cannot read hook input ({exc}); allowing\n")
        return 0
    text = raw_bytes.decode("utf-8", errors="replace").lower()
    try:
        data = json.loads(raw_bytes.decode("utf-8"))
        if not isinstance(data, dict):
            raise ValueError("hook input is not a JSON object")
    except ValueError as exc:  # includes UnicodeDecodeError and JSONDecodeError
        scoped = zavisha_active(None)
        approval = _fail_closed(text, scoped)
        if not (scoped or approval):
            return 0
        if approval:
            sys.stderr.write(f"zavisha guard: cannot parse hook input that mentions approval, release or a merge ({exc}); blocking\n")
            return 2
        sys.stderr.write(f"zavisha guard: cannot parse hook input ({exc}); allowing\n")
        return 0
    scoped = zavisha_active(data) or target_in_project(data)
    if scoped:
        mark_initialised(data)  # the lasting git-config marker; reads first, writes only if missing, never raises
    approval = _fail_closed(text, scoped)
    if not (scoped or approval):
        return 0
    cwd = data.get("cwd")
    env_root = os.environ.get("CLAUDE_PROJECT_DIR")
    root = Path(env_root) if env_root else (Path(cwd) if isinstance(cwd, str) and cwd else Path.cwd())
    try:
        decision = decide(data, root) if scoped else decide_zavisha_markers(data, root)
    except Exception as exc:  # visible fail-open for ordinary commands; approvals fail closed
        if approval:
            sys.stderr.write(f"zavisha guard: internal error ({exc!r}); blocking an approval, release or merge command\n")
            return 2
        sys.stderr.write(f"zavisha guard: internal error ({exc!r}); allowing\n")
        return 0
    if decision.block:
        sys.stderr.write("zavisha guard: deliberate block, not a hook failure.\n" + decision.reason + "\n")
        return 2
    if decision.allow:
        sys.stdout.write(json.dumps({"hookSpecificOutput": {
            "hookEventName": "PreToolUse",
            "permissionDecision": "allow",
            "permissionDecisionReason": " ".join(decision.reason.split()),
        }}) + "\n")
        return 0
    if decision.reason:
        sys.stderr.write(f"zavisha guard: {decision.reason}\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
