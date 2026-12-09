"""PreToolUse guard: agents write drafts only; approval is a human decision, given by running
approve.py or by clicking "Approve <path>" right before the agent's bare approval call.

The skill attestation (skill_attest.py, zavisha_core.eval.release) is human-only too and has no click route:
agents are always blocked from the script and from writing an evals/<skill>/attestation.yml, by a file tool or
by a shell command that names the file and writes (over-blocking is accepted; reading with cat or Get-Content
stays allowed). An approval command whose path or note names a release marker is blocked as a release.
A git or gh command that may change main/master is blocked unless clearly safe; right after the user's click on
"Merge into main" or "Merge into master" only a short list of plain merge and push shapes runs (R36b, R44,
merge_click.py).
Like approval, these are text checks: a deliberately disguised command (quotes inside the name, wildcards,
variables, a helper script) or a tool outside the hook matcher is not caught."""
from __future__ import annotations

import os
import re
from dataclasses import dataclass
from pathlib import Path

from .artifact import Artifact, parse_artifact, parse_text

APPROVED_LINE_RE = re.compile(r"""^\s*status:\s*["'“”‘’]?approved["'“”‘’]?\s*$""", re.MULTILINE)
APPROVAL_MARKERS = ("approve.py", "zavisha_core.approval", "from zavisha_core import approval")
# The release (skill attestation) is human-only like approval, but has no click route: always blocked.
RELEASE_MARKERS = ("skill_attest.py", "zavisha_core.eval.release", "from zavisha_core.eval import release")
BASH_MARKERS = APPROVAL_MARKERS + RELEASE_MARKERS
ATTESTATION_FILE = "attestation.yml"  # same name as eval.suite.ATTESTATION_FILE (no eval import here)
FAIL_CLOSED_MARKERS = BASH_MARKERS + (ATTESTATION_FILE,)  # the hook blocks unparseable input naming one
# A shell command naming attestation.yml is blocked when it can write: redirection, copy/move, write cmdlets,
# in-place sed, or an interpreter (python, uv run, node, ...) that could write the file.
_WRITE_RE = re.compile(
    r">|\b(?:cp|mv|tee|install|rsync|ln|dd|touch|copy|move|ren|rename|copy-item|move-item|rename-item|"
    r"set-content|add-content|out-file|new-item|cpi|mi|rni|sc|ac|ni|python\d*(?:\.\d+)?|py|uv|uvx|pip|node|"
    r"perl|ruby|pwsh|powershell|bash|sh|cmd|git\s+(?:mv|checkout|restore|apply|stash|reset))\b|"
    r"\bsed\b[^|;&]*\s-[a-z]*i|\[io\.file\]|writealltext",
    re.IGNORECASE)
MARKDOWN_SUFFIXES = (".md", ".markdown")
SHELL_TOOLS = {"Bash", "PowerShell"}
FILE_TOOLS = {"Write", "Edit", "MultiEdit", "NotebookEdit"}
PATH_KEYS = ("file_path", "notebook_path")

REASON_APPROVED_FILE = (
    "Blocked: this artifact is approved. Approved artifacts change only through a new draft; "
    "create a draft copy and ask the human to approve it."
)
REASON_SETS_APPROVED = (
    "Blocked: agents cannot set 'status: approved'. Only a human approves, by running "
    "approve.py themselves (CLI: '!' prefix; desktop app or IDE: in a terminal)."
)
REASON_RELEASE = (
    "Blocked: the release script (skill attestation) is human-only, like approve.py, and agents never run "
    "it, not even after a click. The human types the command themselves (CLI: '!' prefix; desktop app or "
    "IDE: in a terminal); /zavisha:skill-release shows which command to type. Agents also never write "
    "or copy an attestation.yml under evals/."
)
REASON_PROTECTED = (
    "Blocked: the session records (.jsonl transcripts and session folders under the Claude projects "
    "folder) and .zavisha/state/ hold the user's approval clicks; agents cannot write, change or name "
    "them. Other files there, such as memory/, are not affected."
)
REASON_MARKER = (
    "Blocked: .zavisha/config.yml marks this project as initialised with Zavisha, and the guards act only in "
    "such projects; agents cannot delete, move or rename it or the .zavisha folder. Editing config.yml stays "
    "allowed. If the user wants Zavisha removed from this project, they do it themselves."
)
# A delete, move or rename verb in a shell command (shell, PowerShell, git, Python one-liners).
_REMOVE_RE = re.compile(
    r"\b(?:rm|rmdir|rd|del|erase|unlink|shred|mv|move|ren|rename|remove-item|move-item|rename-item|ri|mi|rni|"
    r"git\s+(?:rm|mv|clean))\b|\bos\.(?:remove|unlink|rename|replace|rmdir|removedirs)\b|"
    r"\bshutil\.(?:rmtree|move)\b|\.(?:unlink|rename|replace|rmdir)\(|\[io\.(?:file|directory)\]::(?:delete|move)",
    re.IGNORECASE)
_ZAV_WORD_RE = re.compile(r"\.zav[a-z]*")
_PATH_REST_RE = re.compile(r"/*([^\s\"'`;|&),]*)")
STATE_DIR = Path(".zavisha/state")
UUID_RE = re.compile(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}", re.IGNORECASE)
DRIVE_RE = re.compile(r"^[a-z]:(?=/)")


@dataclass
class GuardDecision:
    block: bool
    reason: str = ""
    allow: bool = False  # explicit allow: the user's approval click was checked


def _session_id(hook_input: dict) -> str | None:
    """The current session id (from the hook input, else the transcript's name), lower case."""
    sid = hook_input.get("session_id")
    if isinstance(sid, str) and (UUID_RE.fullmatch(sid.strip()) or len(sid.strip()) >= 16):
        return sid.strip().lower()
    transcript = hook_input.get("transcript_path")
    if isinstance(transcript, str) and transcript and UUID_RE.fullmatch(Path(transcript).stem):
        return Path(transcript).stem.lower()
    return None


def _transcript_dirs(hook_input: dict) -> list[Path]:
    """Folders that hold session transcripts: ~/.claude/projects, $CLAUDE_CONFIG_DIR/projects and the
    projects folder of the transcript the hook received (its own folder when the layout is unknown)."""
    dirs: list[Path] = []
    try:
        dirs.append(Path.home() / ".claude" / "projects")
    except RuntimeError:  # no home directory known; the text check still covers the name
        pass
    config = os.environ.get("CLAUDE_CONFIG_DIR")
    if config:
        dirs.append(Path(config) / "projects")
    transcript = hook_input.get("transcript_path")
    if isinstance(transcript, str) and transcript:
        parents = Path(transcript).parents
        # <projects>/<project>/<session>.jsonl, or <projects>/<project>/<session>/subagents/<agent>.jsonl
        found = [parents[i] for i in (1, 3) if i < len(parents) and parents[i].name.lower() == "projects"]
        dirs.append(found[0] if found else parents[0])
    return dirs


def _norm(p: Path) -> str:
    try:
        p = p.resolve()
    except OSError:
        pass
    return os.path.normcase(str(p))


def _real_name(name: str) -> str:
    """The name the filesystem will really create (Windows drops trailing dots/spaces and ignores
    NTFS stream suffixes such as '::$DATA')."""
    name = name.split(":", 1)[0]
    while True:
        stripped = name.rstrip(". ")
        if stripped == name:
            return name
        name = stripped


def _is_session_record(parts: list[str], sid: str | None) -> bool:
    """`parts`: the path below a transcripts folder. Transcripts are .jsonl files; a session's folder
    (named by its id) holds its subagents' transcripts and tool results. Other files, such as the
    auto-memory in <project>/memory/, are not session records."""
    if not parts:
        return True  # the transcripts folder itself
    if _real_name(parts[-1]).lower().endswith(".jsonl"):
        return True
    return any(UUID_RE.fullmatch(p) or (sid is not None and p.lower() == sid) for p in parts[:-1])


def _under_protected(target: Path, hook_input: dict, project_root: Path) -> bool:
    t = _norm(target)
    parts = [p.lower() for p in Path(t).parts]
    if any(a == ".zavisha" and b == "state" for a, b in zip(parts, parts[1:])):
        return True
    state = _norm(Path(project_root) / STATE_DIR)
    if t == state or t.startswith(state.rstrip(os.sep) + os.sep):
        return True
    sid = _session_id(hook_input)
    for d in _transcript_dirs(hook_input):
        n = _norm(d)
        if t == n:
            return True
        if t.startswith(n.rstrip(os.sep) + os.sep):
            if _is_session_record([p for p in t[len(n.rstrip(os.sep)) + 1:].split(os.sep) if p], sid):
                return True
    return False


def _folder_spellings(folder: Path) -> list[str]:
    """Lower-case spellings of an absolute folder that match it as Windows (C:\\...), forward-slash
    (C:/...) and Git Bash (/c/...) text, once backslashes are turned into '/': the path without its
    drive, and the part below the home folder (for ~/..., $HOME/... and $env:USERPROFILE\\...)."""
    text = str(folder).lower().replace("\\", "/").rstrip("/")
    out = [DRIVE_RE.sub("", text)]
    try:
        home = str(Path.home()).lower().replace("\\", "/").rstrip("/")
    except RuntimeError:
        home = ""
    if home and text.startswith(home + "/"):
        out.append(text[len(home):])
    return [s for s in out if s.strip("/")]


def _names_protected(command: str, hook_input: dict) -> bool:
    """Text check on a shell command: .zavisha/state, the current session id, or a .jsonl path after
    a transcripts folder. Listing a projects folder or reading its memory/ files stays allowed."""
    text = command.lower().replace("\\", "/")
    if ".zavisha/state" in text:
        return True
    sid = _session_id(hook_input)
    if sid and sid in text:
        return True
    needles = {".claude/projects", "claude_config_dir"}
    for d in _transcript_dirs(hook_input):
        needles.update(_folder_spellings(d))
    for needle in needles:
        at = text.find(needle)
        if at != -1 and ".jsonl" in text[at:]:
            return True
    return False


def removes_marker(command: str) -> bool:
    """Text check: a shell command that may delete, move or rename .zavisha/config.yml or the .zavisha folder.

    Counts when a delete or move verb appears together with `.zavisha` and `config.y...`, with `.zavisha` as a
    whole folder, its config or a wildcard over it, or with a wildcard over the name (`.zav*`). A deeper path such
    as `.zavisha/changes/x` alone does not count. Best effort, like the other text checks."""
    text = command.lower().replace("\\", "/")
    if ".zav" not in text or not _REMOVE_RE.search(text):
        return False
    if ".zavisha" in text and "config.y" in text:
        return True
    for m in _ZAV_WORD_RE.finditer(text):
        rest = text[m.end():]
        if m.group(0) != ".zavisha":
            if rest[:1] in ("*", "?", "["):
                return True
            continue
        segment = _PATH_REST_RE.match(rest).group(1).split("/")[0]
        if segment in ("", ".") or segment.startswith("config") or any(c in segment for c in "*?[{"):
            return True
    return False


def _new_contents(tool: str, tool_input: dict) -> list[str]:
    values: list[object] = []
    if tool == "Write":
        values.append(tool_input.get("content"))
    elif tool == "Edit":
        values.append(tool_input.get("new_string"))
    elif tool == "NotebookEdit":
        values.append(tool_input.get("new_source"))
    elif tool == "MultiEdit":
        edits = tool_input.get("edits")
        if isinstance(edits, list):
            values.extend(e.get("new_string") for e in edits if isinstance(e, dict))
    return [v for v in values if isinstance(v, str)]


def _is_markdown(path: Path) -> bool:
    """Markdown test on the name the filesystem will really create (Windows drops
    trailing dots/spaces and ignores NTFS stream suffixes such as '::$DATA')."""
    return _real_name(path.name).lower().endswith(MARKDOWN_SUFFIXES)


def _resolve(raw: str, base: Path) -> Path:
    p = Path(raw)
    if not p.is_absolute():
        p = Path(base) / p
    try:
        return p.resolve()
    except OSError:
        return p


def _read(target: Path) -> str | None:
    try:
        return target.read_bytes().decode("utf-8")
    except (OSError, UnicodeDecodeError):
        return None


def _apply(text: str, old: object, new: object, replace_all: bool) -> str | None:
    if not isinstance(old, str) or not isinstance(new, str):
        return None
    # Simulation only: normalise line endings so CRLF files cannot dodge the check.
    text, old, new = (x.replace("\r\n", "\n") for x in (text, old, new))
    if old not in text:
        return None
    return text.replace(old, new) if replace_all else text.replace(old, new, 1)


def _resulting_text(tool: str, tool_input: dict, current: str | None) -> str | None:
    """Content the file would have after the tool call; None if it cannot be computed."""
    if tool == "Write":
        content = tool_input.get("content")
        return content if isinstance(content, str) else None
    if current is None:
        return None
    if tool == "Edit":
        return _apply(current, tool_input.get("old_string"), tool_input.get("new_string"),
                      bool(tool_input.get("replace_all")))
    if tool == "MultiEdit":
        edits = tool_input.get("edits")
        if not isinstance(edits, list):
            return None
        text = current
        for e in edits:
            if not isinstance(e, dict):
                return None
            text = _apply(text, e.get("old_string"), e.get("new_string"), bool(e.get("replace_all")))
            if text is None:
                return None
        return text
    return None


def _is_attestation(target: Path) -> bool:
    return _real_name(target.name).lower() == ATTESTATION_FILE and target.parent.parent.name.lower() == "evals"


def _shell_markers(command: str, hook_input: dict, project_root: Path) -> GuardDecision | None:
    """The release, attestation and approval checks on a shell command; None when the command names none."""
    if any(m in command.lower() for m in RELEASE_MARKERS):
        return GuardDecision(True, REASON_RELEASE)
    if ATTESTATION_FILE in command.lower() and _WRITE_RE.search(command):
        return GuardDecision(True, REASON_RELEASE)
    if any(m in command.lower() for m in APPROVAL_MARKERS):
        from . import approval_click  # late import: approval_click imports this module
        return approval_click.check(command, hook_input.get("transcript_path"), Path(project_root))
    return None


def decide_zavisha_markers(hook_input: dict, project_root: Path) -> GuardDecision:
    """The checks that act in every project, initialised or not: the approval script, the release script and
    attestation.yml under evals/. They match only Zavisha's own names, so they never fire on other work, and
    removing .zavisha/config.yml cannot switch them off."""
    if not isinstance(hook_input, dict):
        return GuardDecision(False)
    tool = hook_input.get("tool_name")
    tool_input = hook_input.get("tool_input")
    if not isinstance(tool_input, dict):
        return GuardDecision(False)
    if tool in SHELL_TOOLS:
        command = tool_input.get("command")
        if not isinstance(command, str):
            return GuardDecision(False)
        return _shell_markers(command, hook_input, project_root) or GuardDecision(False)
    if tool in FILE_TOOLS:
        raw = next((tool_input[k] for k in PATH_KEYS if isinstance(tool_input.get(k), str) and tool_input[k]), None)
        if raw is not None:
            cwd = hook_input.get("cwd")
            if _is_attestation(_resolve(raw, Path(cwd) if isinstance(cwd, str) and cwd else Path(project_root))):
                return GuardDecision(True, REASON_RELEASE)
    return GuardDecision(False)


def decide(hook_input: dict, project_root: Path) -> GuardDecision:
    if not isinstance(hook_input, dict):
        return GuardDecision(False, "hook input is not a JSON object; allowing")
    tool = hook_input.get("tool_name")
    tool_input = hook_input.get("tool_input")
    if not isinstance(tool_input, dict):
        return GuardDecision(False, "no tool_input; allowing")

    if tool in SHELL_TOOLS:
        command = tool_input.get("command")
        if not isinstance(command, str):
            return GuardDecision(False)
        if _names_protected(command, hook_input):
            return GuardDecision(True, REASON_PROTECTED)
        if removes_marker(command):
            return GuardDecision(True, REASON_MARKER)
        marked = _shell_markers(command, hook_input, project_root)
        if marked is not None:
            return marked
        from . import merge_click  # late import: merge_click imports this module
        cwd = hook_input.get("cwd")
        merge = merge_click.check(command, hook_input.get("transcript_path"), Path(project_root),
                                  Path(cwd) if isinstance(cwd, str) and cwd else Path(project_root), tool)
        if merge is not None:
            return merge
        return GuardDecision(False)

    if tool not in FILE_TOOLS:
        return GuardDecision(False)
    raw = next((tool_input[k] for k in PATH_KEYS if isinstance(tool_input.get(k), str) and tool_input[k]), None)
    if raw is None:
        return GuardDecision(False, "no file path; allowing")
    cwd = hook_input.get("cwd")
    base = Path(cwd) if isinstance(cwd, str) and cwd else Path(project_root)
    target = _resolve(raw, base)
    if _under_protected(target, hook_input, project_root):
        return GuardDecision(True, REASON_PROTECTED)
    if _is_attestation(target):
        return GuardDecision(True, REASON_RELEASE)

    current_text = _read(target) if target.is_file() else None
    if current_text is not None:
        current = parse_text(current_text, target)
        if isinstance(current, Artifact) and current.meta.get("status") == "approved":
            return GuardDecision(True, REASON_APPROVED_FILE)

    if _is_markdown(target):
        if any(APPROVED_LINE_RE.search(t) for t in _new_contents(tool, tool_input)):
            return GuardDecision(True, REASON_SETS_APPROVED)
        result = _resulting_text(tool, tool_input, current_text)
        if result is not None:
            after = parse_text(result, target)
            if isinstance(after, Artifact) and str(after.meta.get("status")).strip().lower() == "approved":
                return GuardDecision(True, REASON_SETS_APPROVED)
    return GuardDecision(False)
