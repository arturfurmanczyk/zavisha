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


APPROVED_LINE_RE = re.compile(r"""^[^\S\n]*status:\s*["'“”‘’]?approved["'“”‘’]?\s*$""", re.MULTILINE)
APPROVAL_MARKERS = ("approve.py", "zavisha_core.approval", "from zavisha_core import approval")
# The release (skill attestation) is human-only like approval, but has no click route: always blocked.
RELEASE_MARKERS = ("skill_attest.py", "zavisha_core.eval.release", "from zavisha_core.eval import release")
BASH_MARKERS = APPROVAL_MARKERS + RELEASE_MARKERS
ATTESTATION_FILE = "attestation.yml"  # same name as eval.suite.ATTESTATION_FILE (no eval import here)
# Consequence flag decisions (flags.py decide/unlink) need the user's click (flag_click.py); the raw JSON quotes
# the script path as \" so both spellings count.
FLAG_MODULES = ("zavisha_core.flags", "from zavisha_core import flags")
FLAG_DECISION_MARKERS = ("flags.py decide", "flags.py unlink", 'flags.py\\" decide', 'flags.py\\" unlink',
                         "flags.py' decide", "flags.py' unlink")
FAIL_CLOSED_MARKERS = (BASH_MARKERS + (ATTESTATION_FILE,) + FLAG_DECISION_MARKERS
                       + FLAG_MODULES)  # the hook blocks unparseable input naming one
# The consequence flag register: written only by the plugin's scripts/flags.py.
FLAGS_REGISTER = "knowledge/analysis/flags.md"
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
    "them. Other files there, such as memory/, are not affected. To read the output of a background task "
    "(tasks/<id>.output) or a saved tool result (tool-results/<id>.txt), use the Read tool, or a command made only "
    "of plain reads (cat, head, tail, grep, sed -n) with no variable, loop, redirect or other program."
)
REASON_REGISTER = (
    "Blocked: knowledge/analysis/flags.md is the consequence flag register, and only the plugin's scripts/flags.py "
    "writes it (add, decide, unlink and the other subcommands); agents cannot write, edit, copy over or delete it "
    "directly. Reading it stays allowed. Run flags.py with the matching subcommand instead; decide and unlink need "
    "the user's click first."
)
REASON_MARKER = (
    "Blocked: .zavisha/config.yml marks this project as initialised with Zavisha, and the guards act only in "
    "such projects; agents cannot delete, move or rename it or the .zavisha folder. Editing config.yml stays "
    "allowed. If the user wants Zavisha removed from this project, they do it themselves: remove "
    ".zavisha/config.yml and run `git config --local --unset zavisha.initialised` by hand."
)
REASON_GIT_MARKER = (
    "Blocked: the local git config entry zavisha.initialised keeps this project in Zavisha's scope, so agents "
    "cannot unset, change or remove it, and cannot write .git/config directly (reading it stays allowed). To take "
    "a project out of Zavisha, a human removes .zavisha/config.yml and runs "
    "`git config --local --unset zavisha.initialised` by hand."
)
# A delete, move or rename verb in command position (at the start, after ; & | ( or a newline, or after find's
# -exec/-execdir, optionally after sudo, xargs or cmd /c), so a commit message such as "move .zavisha notes" does
# not count; Python and .NET calls count anywhere.
# A line break is a start of its own, so the space after a start stops at it: many empty lines would outlast the hook.
_REMOVE_RE = re.compile(
    r"(?:^|[;&|(\n{]|-exec(?:dir)?\s)[^\S\n]*(?:sudo\s+|xargs\s+(?:-\S+\s+)*|cmd(?:\.exe)?\s+/[ck]\s+|&\s*)?"
    r"(?:rm|rmdir|rd|del|erase|unlink|shred|mv|move|ren|rename|remove-item|move-item|rename-item|ri|mi|rni|"
    r"git(?:\s+-c\s+\S+)*\s+(?:rm|mv|clean))\b"
    r"|\bos\.(?:remove|unlink|rename|replace|rmdir|removedirs)\b|\bshutil\.(?:rmtree|move)\b"
    r"|\.(?:unlink|rename|replace|rmdir)\(|\[io\.(?:file|directory)\]::(?:delete|move)",
    re.IGNORECASE)
_ZAV_WORD_RE = re.compile(r"\.zav[a-z]*")
_PATH_REST_RE = re.compile(r"/*([^\s\"'`;|&),]*)")
_FIND_RE = re.compile(r"\bfind\b")
_FIND_DELETE_RE = re.compile(r"\s-delete\b|\s-exec(?:dir)?\s+(?:rm|del|shred|unlink)\b")
_GIT_MARKER_RE = re.compile(r"zavisha\.initiali[sz]ed")
# Removing or changing the git-config marker: --unset*, --remove-section/--rename-section of [zavisha], or a value.
_GIT_MARKER_DROP_RE = re.compile(r"--unset|--remove-section|--rename-section|--replace-all|--edit|\s-e\b"
                                 r"|\bconfig\s+(?:-\S+\s+)*(?:unset|remove-section|rename-section|edit)\b")
_GIT_MARKER_SECTION_RE = re.compile(r"(?:--|\bconfig\s+(?:-\S+\s+)*)(?:remove|rename)-section\s+[\"']?zavisha\b")
_GIT_MARKER_VALUE_RE = re.compile(r"zavisha\.initiali[sz]ed[\"']?\s+[\"']?([^\s\"';|&)]+)")
_DOT_GIT_RE = re.compile(r"(?<![\w.])\.git(?![\w.-])")
_GIT_CONFIG_FILE_RE = re.compile(r"\.git/+config(?![\w.-])")
_GIT_CONFIG_WRITE_RE = re.compile(
    r">{1,2}\s*[\"']?[^\s;|&\"']*\.git/+config|\bsed\b[^|;&]*\s-[a-z]*i|\b(?:set-content|add-content|out-file|remove-item|rm|del|erase|tee|cp|copy|"
    r"copy-item|mv|move|move-item|truncate|dd|ri|sc|ac)\b|\[io\.file\]|writealltext|\.write\(|open\([^)]*[\"'][wa+]",
    re.IGNORECASE)
STATE_DIR = Path(".zavisha/state")
UUID_RE = re.compile(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}", re.IGNORECASE)
DRIVE_RE = re.compile(r"^[a-z]:(?=/)")


@dataclass
class GuardDecision:
    block: bool
    reason: str = ""
    allow: bool = False  # explicit allow: the user's approval click was checked


def _find_deletes(text: str) -> bool:
    """`find ... -delete` or `find ... -exec rm` within one simple command."""
    for part in re.split("[;&|]", text):
        found = _FIND_RE.search(part)
        if found and _FIND_DELETE_RE.search(part, found.end()):
            return True
    return False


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
    a transcripts folder. Listing a projects folder or reading its memory/ files stays allowed, and so does a
    command made only of plain reads that names the session just in the path of a task output or a tool result."""
    text = command.lower().replace("\\", "/")
    if ".zavisha/state" in text:
        return True
    sid = _session_id(hook_input)
    if sid and sid in text:
        # A task output can be a link to a transcript, so nothing that could write there may run in the same command.
        rest = re.sub(re.escape(sid) + _OUTPUT_FILE, "", text)
        # In quotes a space or `;` does not end the path, so a quoted text naming the session must end with the file.
        quoted = [q.group(0)[1:-1].lower().replace("\\", "/") for q in _QUOTED_RE.finditer(command)]
        whole = all(re.fullmatch(r"[^\n]*" + re.escape(sid) + _OUTPUT_FILE, q) for q in quoted if sid in q)
        if sid not in rest and whole and _only_reads(command, sid):
            text = rest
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
    if _find_deletes(text) and (".zav" in text or "config.y" in text):
        return True  # find ... -delete / -exec rm naming .zavisha or config.yml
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


def changes_git_marker(command: str) -> bool:
    """Text check: a shell command that may unset, change or remove the `zavisha.initialised` entry in the local
    git config, or write .git/config directly. `git config --get zavisha.initialised`, setting it to true and
    reading .git/config stay allowed."""
    text = command.lower().replace("\\", "/")
    if _GIT_MARKER_SECTION_RE.search(text):
        return True
    if _GIT_MARKER_RE.search(text):
        if _GIT_MARKER_DROP_RE.search(text):
            return True
        for value in _GIT_MARKER_VALUE_RE.findall(text):
            if value != "true" and not value.startswith("-"):
                return True
    if _GIT_CONFIG_FILE_RE.search(text) and _GIT_CONFIG_WRITE_RE.search(text):
        return True
    if _REMOVE_RE.search(text):  # the whole .git folder (it holds the marker), not .gitignore or .github
        for m in _DOT_GIT_RE.finditer(text):
            segment = _PATH_REST_RE.match(text[m.end():]).group(1).split("/")[0]
            if segment in ("", ".", "config") or any(c in segment for c in "*?[{"):
                return True
    return False


def _is_git_config(target: Path) -> bool:
    parts = [p.lower() for p in target.parts]
    return len(parts) >= 2 and parts[-2] == ".git" and _real_name(parts[-1]) == "config"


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


_TOP_STATUS_RE = re.compile(r"^status[ \t]*:(?:[ \t]+(.*))?$")
_TAG_RE = re.compile(r"^(?:!!?[A-Za-z0-9_:./-]*|!<[^>]*>)(?:[ \t]+|$)")
_BLOCK_RE = re.compile(r"^[|>][+-]?[1-9]?[+-]?$")


def frontmatter_status(text: str) -> str | None:
    """The top-level `status` scalar of the YAML front matter, or None when there is no front matter or key.

    Standard library only, so the guard hooks run on plain `python` without PyYAML. It reads just the shape the
    guard needs: `status: value` at column 0 (last one wins, as in PyYAML), with an optional tag (`!!str`), quotes,
    a trailing `# comment`, a block scalar (`>-`, `|`) or a plain value continued on indented lines. Unlike
    yaml.safe_load it does not reject the rest of the front matter when it is malformed: a status line still counts,
    so the guard errs towards blocking."""
    lines = text.lstrip("\ufeff").splitlines()
    if not lines or lines[0].strip() != "---":
        return None
    end = next((i for i in range(1, len(lines)) if lines[i].strip() == "---"), None)
    if end is None:
        return None
    body = lines[1:end]
    found: str | None = None
    for i, line in enumerate(body):
        match = _TOP_STATUS_RE.match(line.rstrip())
        if not match:
            continue
        value = (match.group(1) or "").strip()
        value = _TAG_RE.sub("", value, count=1).strip()
        if value[:1] in ("'", '"'):
            close = value.find(value[0], 1)
            found = value[1:close] if close > 0 else value[1:]
            continue
        value = re.sub(r"(?:^|[ \t])#.*$", "", value).strip()
        if not value or _BLOCK_RE.match(value):
            more = []
            for nxt in body[i + 1:]:
                if nxt.strip() and not nxt[:1].isspace():
                    break
                more.append(nxt.strip())
            sep = "\n" if value.startswith("|") else " "
            found = sep.join(m for m in more if m).strip()
            continue
        found = value
    return found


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


def _is_flags_register(target: Path) -> bool:
    parts = [p.lower() for p in target.parts]
    return len(parts) >= 3 and parts[-3:-1] == ["knowledge", "analysis"] and _real_name(parts[-1]) == "flags.md"


def _names_register(command: str, cwd: object) -> bool:
    """The command names the register: by its path (also with // or /./), or by its bare name after a `cd` into
    knowledge/, next to the folder's path, or from a working directory there."""
    low = re.sub(r"/(?:\./|/)+", "/", command.lower().replace("\\", "/"))
    while (shorter := re.sub(r"(?<![^/\s\"'=>(])(?!\.\.?/)[^/\s\"'=>(]+/\.\./", "", low)) != low:  # a/../b is b
        low = shorter
    if FLAGS_REGISTER in low:
        return True
    here = cwd.lower().replace("\\", "/").rstrip("/") if isinstance(cwd, str) else ""
    if _BARE_REGISTER_RE.search(low):
        return ("knowledge/analysis" in low or bool(re.search(r"\banalysis\b", low) and _INTO_KNOWLEDGE_RE.search(low))
                or here.endswith("/knowledge/analysis"))
    return "analysis/flags.md" in low and (here.endswith("/knowledge") or bool(_INTO_KNOWLEDGE_RE.search(low)))


_BARE_REGISTER_RE = re.compile(r"(?:^|[\s\"'>=(])(?:\./)?flags\.md\b")
_TRUNCATE_RE = re.compile(r"\b(?:truncate|clear-content|clc)\b|\bsed\b[^|;&]*\s--in-place\b", re.IGNORECASE)
_GIT_DIR_WRITE_RE = re.compile(r"\bgit\s+(?:-\S+\s+(?:[^\s-]\S*\s+)?)+(?:mv|rm|checkout|restore|apply|stash|reset|clean)\b", re.IGNORECASE)
_INTO_KNOWLEDGE_RE = re.compile(r"\b(?:cd|chdir|pushd|sl|set-location|push-location)\b[^;&|\n]*\bknowledge\b")


def _writes_register(command: str, cwd: object = None) -> bool:
    """A shell command that names the flag register and may write or remove it. A simple run of flags.py, gate.py
    or approve.py may name it in a value; its own checks apply."""
    if not _names_register(command, cwd):
        return False
    if not (_WRITE_RE.search(command) or _REMOVE_RE.search(command) or _GIT_DIR_WRITE_RE.search(command)
            or _find_deletes(command.lower()) or _TRUNCATE_RE.search(command)):
        return False
    from . import flag_click  # late import: flag_click imports this module
    return not flag_click.runs_own_script(command)


# As a whole word only: `2>&1/../x` and, in PowerShell, `2>/dev/null/../x` write a file.
_HARMLESS_REDIRECT_RE = re.compile(r"(?<!\S)2>(?:&1| ?/dev/null|\$null)(?=$|[\s;|&)])")
# Below a session's folder: tasks/<id>.output (a background task) or tool-results/<id>.txt, and nothing after it.
_OUTPUT_FILE = r"/(?:tasks/[a-z0-9_-]+\.output|tool-results/[a-z0-9_-]+\.txt)(?=[\"']?(?:$|[\s;|&]))"
_GIT_READS = frozenset({"status", "log", "diff", "show", "rev-parse"})
_READ_COMMANDS = frozenset({"cd", "grep", "rg", "cat", "head", "tail", "cut", "ls", "wc", "echo", "sed", "get-content",
                            "select-string"})
_SED_PRINT_RE = re.compile(r"\d+(?:,\d+)?p")
# Text whose backslashes hide no quote and no separator, so Bash and PowerShell (where a backslash is literal) cut it
# into the same commands: `plugins\zavisha` and "a\|b" match, `x\; python` and "a\"; python" do not.
_SAME_BACKSLASHES_RE = re.compile(
    r"""(?:[^\\'"]|\\[^\s'";&|(){}<>]|'[^']*'|"(?:[^"\\]|\\[^"])*")*""")
_POWERSHELL_ONLY = ("@'", '@"', "--%")  # here-strings and stop-parsing: quotes after them mean something else


def _sed_only_prints(args: list[str]) -> bool:
    """The words after `sed` are `-n`, one line-print script (`5p`, `1,130p`) and file names, no other option."""
    if args[:1] != ["-n"]:
        return False
    rest = args[1:]
    if len(rest) > 1 and rest[0].isdigit():
        rest = [f"{rest[0]},{rest[1]}", *rest[2:]]  # merge_click._split cuts words at commas: put `1,130p` together
    return bool(rest) and _SED_PRINT_RE.fullmatch(rest[0]) is not None and not any(w.startswith("-") for w in rest[1:])


_QUOTED_RE = re.compile(r"""'[^']*'|"((?:[^"\\]|\\[^"])*)\"""")
# A hard space splits words in PowerShell, a backslash joins two lines, a lone CR ends a command only for the guard.
_ODD_SPACE_RE = re.compile(r"[^\S \t\r\n]|\\[\r\n]|\r(?!\n)")
_VARIABLE_RE = re.compile(r"\$[\w@*!{\[$^]")
# The next four look at the text with every quoted part replaced by ''.
_SHELL_WORD_RE = re.compile(r"\$['\"]|(?:^|[\s;|&()])#")  # $'...' and a comment
# PowerShell ends the word at a closing quote that started it (`"x"-i`, `."-i"` and `]-i` are two words); # after a quote starts a comment.
_GLUED_RE = re.compile(r"(?:^|[\s;|&(){},])''[^\s;|&(){},]|(?<!\w)#|(?:^|[\s;|&(){},])(?:\.''|\])")
# A command name that is not plain letters and hyphens: `cat,/../x` in Bash and `l\\s` in PowerShell run a file.
_BAD_NAME_RE = re.compile(r"(?:^|[;|&(){}\n])[^\S\n]*(?!$|[\s;|&(){}]|[A-Za-z-]+(?:$|[\s;|&(){}]))")
_GLOB_RE = re.compile(r"(?:^|[\s;|&()])[*?\[]")  # a pattern that may become an option
_OPTION_RUNS_RE = re.compile(r"\b(?:rg|sed)\b|\(", re.IGNORECASE)
# Outside quotes, next to a path of the session records: letters, digits and these signs only, so no variable, pattern,
# brace, comment, bracket or splat. Inside double quotes a `$` may only end a pattern.
_PLAIN_TEXT_RE = re.compile(r"[A-Za-z0-9_\s./:=,;|&+%^\\-]*")
_EXPANDED_RE = re.compile(r"\$(?![|)?]|$)")  # "$?" is a number


def _reads_differently(text: str, strict: bool) -> bool:
    """The shell may cut this text into other words or commands than `merge_click._split` does. `strict`: refuse all
    but plain text (used where a missed write would reach the session records)."""
    if _ODD_SPACE_RE.search(text):
        return True
    outside = _QUOTED_RE.sub("", text)
    bare = _QUOTED_RE.sub("''", text)
    if _SHELL_WORD_RE.search(bare) or _GLUED_RE.search(bare) or _BAD_NAME_RE.search(bare):
        return True
    if strict:
        inside = [m.group(1) or "" for m in _QUOTED_RE.finditer(text)]
        return not (outside.isascii() and _PLAIN_TEXT_RE.fullmatch(outside)) or any(map(_EXPANDED_RE.search, inside))
    if not _OPTION_RUNS_RE.search(bare):
        return False  # a hidden word can be an option, but only rg and sed have one that writes or runs a program
    return bool(_GLOB_RE.search(bare) or _VARIABLE_RE.search(_QUOTED_RE.sub(lambda m: m.group(1) or "", text)))


def _git_only_reads(args: list[str]) -> bool:
    """The words after `git` are a reading subcommand, optionally after one `-C <folder>`; `--output` (also cut
    short) writes a file and any other option before the subcommand can run a program."""
    if args[:1] == ["-C"]:
        args = args[2:]
    return bool(args) and args[0] in _GIT_READS and not any(
        w.startswith("--o") and w != "--oneline" for w in args[1:])


def _only_reads(command: str, sid: str | None = None) -> bool:
    """Every part of the shell command is a plain read (grep, cat, head, ...) that writes no file and runs no other
    program, so a script name in it is only text. Anything that cannot be told is False, and so is text that Bash and
    PowerShell would cut into different commands: the split below follows the Bash rules for both tools.
    `sid`: the command names this session's records, so only plain text passes; `git status`, `log`, `diff`, `show`
    and `rev-parse` count as reads too when they do not name the session (git can hand a path to a program)."""
    remaining = _HARMLESS_REDIRECT_RE.sub("", command)
    if any(x in remaining for x in (">", "<", "`", "$(", *_POWERSHELL_ONLY)):
        return False
    from . import merge_click  # late import: merge_click imports this module
    if not _SAME_BACKSLASHES_RE.fullmatch(remaining) or any(c in merge_click.TYPOGRAPHIC_QUOTES for c in remaining):
        return False  # PowerShell also ends a string at a typographic quote
    if _reads_differently(remaining, strict=sid is not None):
        return False
    try:
        parts = merge_click._split(remaining, False)
    except merge_click.ParseError:
        return False
    for words, _before, _after in parts:
        name = words[0].lower()
        if sid and name == "git" and "," not in command and _git_only_reads(words[1:]):  # _split cuts at commas
            if any(sid in w.lower() for w in words):
                return False
            continue
        if name not in _READ_COMMANDS:
            return False
        if name == "rg" and any(w.startswith(("--pre", "--hostname-bin")) for w in words):
            return False  # they run a program
        if name == "sed" and not _sed_only_prints(words[1:]):
            return False
    return bool(parts)


def _shell_markers(command: str, hook_input: dict, project_root: Path) -> GuardDecision | None:
    """The release, attestation and approval checks on a shell command; None when the command names none or only
    reads the approval script."""
    if any(m in command.lower() for m in RELEASE_MARKERS):
        return GuardDecision(True, REASON_RELEASE)
    if ATTESTATION_FILE in command.lower() and _WRITE_RE.search(command):
        return GuardDecision(True, REASON_RELEASE)
    if any(m in command.lower() for m in APPROVAL_MARKERS) and not _only_reads(command):
        from . import approval_click  # late import: approval_click imports this module
        return approval_click.check(command, hook_input.get("transcript_path"), Path(project_root))
    return None


# Outside an initialised project only Zavisha's own forms count: the plugin's scripts/approve.py,
# scripts/skill_attest.py or scripts/flags.py (decide and unlink only) under a path naming zavisha (plugin cache, plugin root, plugins/zavisha/) or under
# $CLAUDE_PLUGIN_ROOT, and the zavisha_core modules. A project's own approve.py or test_approve.py is not Zavisha's.
_ZAVISHA_SCRIPT_RE = re.compile(
    r"(?:zavisha[^\s\"'`;|&<>]*|claude_plugin_root\}?)[/\\]+scripts[/\\]+(approve|skill_attest|flags)\.py",
    re.IGNORECASE)
_DECISION_WORD_RE = re.compile(r"\b(?:decide|unlink)\b")
_ZAVISHA_APPROVAL_MODULES = ("zavisha_core.approval", "from zavisha_core import approval")
_ZAVISHA_RELEASE_MODULES = RELEASE_MARKERS[1:]  # the zavisha_core release module, imported either way
_ATTESTATION_WORD_RE = re.compile(r"[^\s\"'`;|&<>]*attestation\.yml", re.IGNORECASE)
_EVALS_ATTESTATION_RE = re.compile(r"evals[/\\]+[^/\\\s\"']+[/\\]+attestation\.yml", re.IGNORECASE)


_ABS_PATH_RE = re.compile(r"(?:[a-z]:/|/)[^\s\"'`;|&<>]+", re.IGNORECASE)


def _approves_project_file(text: str) -> bool:
    """A bare `approve.py` with an absolute path argument that lies in an initialised project (for example a session
    started outside the project that runs the plugin's script from its own folder)."""
    if "approve.py" not in text.lower():
        return False
    from .project import path_in_project  # late import keeps this module's import light
    flat = text.replace("\\\\", "/").replace("\\", "/")
    return any(path_in_project(word) for word in _ABS_PATH_RE.findall(flat))


def names_zavisha(text: str) -> bool:
    """Loose check on raw hook input (fail-closed basis outside an initialised project): Zavisha's own approval or
    release script, its modules, an attestation.yml under evals/<skill>/, a bare approve.py run on a file in an
    initialised project, or Zavisha's own scripts/flags.py with the word decide or unlink (or its module)."""
    low = text.lower()
    scripts = {m.group(1) for m in _ZAVISHA_SCRIPT_RE.finditer(low)}
    return bool(scripts & {"approve", "skill_attest"} or ("flags" in scripts and _DECISION_WORD_RE.search(low))
                or _EVALS_ATTESTATION_RE.search(low)
                or any(m in low for m in _ZAVISHA_APPROVAL_MODULES + _ZAVISHA_RELEASE_MODULES + FLAG_MODULES)
                or _approves_project_file(text))


def _in_zavisha_plugin(target: Path) -> bool:
    """An evals/<skill>/attestation.yml inside a Zavisha plugin tree: the plugin folder has .claude-plugin/ and the
    vendored lib/zavisha_core/."""
    plugin = target.parent.parent.parent
    return (plugin / ".claude-plugin").is_dir() and (plugin / "lib" / "zavisha_core").is_dir()


def decide_zavisha_markers(hook_input: dict, project_root: Path) -> GuardDecision:
    """The checks that act outside initialised projects too: Zavisha's own approval script, its release script
    and an attestation.yml under evals/ in a Zavisha plugin tree. They match only Zavisha's own forms (not any file
    called approve.py), so they do not fire on other work, and removing .zavisha/config.yml cannot switch them off.
    Inside an initialised project `decide` applies the 1.1.0 checks, which match the bare names."""
    if not isinstance(hook_input, dict):
        return GuardDecision(False)
    tool = hook_input.get("tool_name")
    tool_input = hook_input.get("tool_input")
    if not isinstance(tool_input, dict):
        return GuardDecision(False)
    cwd = hook_input.get("cwd")
    base = Path(cwd) if isinstance(cwd, str) and cwd else Path(project_root)
    if tool in SHELL_TOOLS:
        command = tool_input.get("command")
        if not isinstance(command, str):
            return GuardDecision(False)
        low = command.lower()
        scripts = {m.group(1) for m in _ZAVISHA_SCRIPT_RE.finditer(low)}
        if "skill_attest" in scripts or any(m in low for m in _ZAVISHA_RELEASE_MODULES):
            return GuardDecision(True, REASON_RELEASE)
        if ATTESTATION_FILE in low and _WRITE_RE.search(command):
            for word in _ATTESTATION_WORD_RE.findall(command):
                target = _resolve(word.replace("\\", "/"), base)
                if _is_attestation(target) and _in_zavisha_plugin(target):
                    return GuardDecision(True, REASON_RELEASE)
        if ("approve" in scripts or any(m in low for m in _ZAVISHA_APPROVAL_MODULES)
                or _approves_project_file(command)):
            from . import approval_click  # late import: approval_click imports this module
            return approval_click.check(command, hook_input.get("transcript_path"), Path(project_root))
        if "flags" in scripts or any(m in low for m in FLAG_MODULES):
            from . import flag_click  # late import: flag_click imports this module
            if flag_click.is_decision(command):
                return flag_click.check(command, hook_input.get("transcript_path"), Path(project_root))
        return GuardDecision(False)
    if tool in FILE_TOOLS:
        raw = next((tool_input[k] for k in PATH_KEYS if isinstance(tool_input.get(k), str) and tool_input[k]), None)
        if raw is not None:
            target = _resolve(raw, base)
            if _is_attestation(target) and _in_zavisha_plugin(target):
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
        if changes_git_marker(command):
            return GuardDecision(True, REASON_GIT_MARKER)
        if _writes_register(command, hook_input.get("cwd")):
            return GuardDecision(True, REASON_REGISTER)
        from . import flag_click  # late import: flag_click imports this module
        if flag_click.parse_command(command) is not None:  # exactly one flag decision; its reason may name any script
            return flag_click.check(command, hook_input.get("transcript_path"), Path(project_root))
        marked = _shell_markers(command, hook_input, project_root)
        if marked is not None:
            return marked
        if flag_click.is_decision(command):
            return flag_click.check(command, hook_input.get("transcript_path"), Path(project_root))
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
    if _is_git_config(target):
        return GuardDecision(True, REASON_GIT_MARKER)
    if _is_flags_register(target):
        return GuardDecision(True, REASON_REGISTER)

    current_text = _read(target) if target.is_file() else None
    if current_text is not None:
        if frontmatter_status(current_text) == "approved":
            return GuardDecision(True, REASON_APPROVED_FILE)

    if _is_markdown(target):
        if any(APPROVED_LINE_RE.search(t) for t in _new_contents(tool, tool_input)):
            return GuardDecision(True, REASON_SETS_APPROVED)
        result = _resulting_text(tool, tool_input, current_text)
        if result is not None:
            if str(frontmatter_status(result)).strip().lower() == "approved":
                return GuardDecision(True, REASON_SETS_APPROVED)
    return GuardDecision(False)
