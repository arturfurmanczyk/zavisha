"""Approval by click: the guard lets one bare approval call through only right after the
user's click on "Approve <path>" (or "Zatwierdź <path>") in the question tool.

The click is read from the session transcript (JSON lines written by the app, which agent
tools cannot write: the guard protects its folder). Every error blocks (fail closed).
"""
from __future__ import annotations

import json
import os
import re
import unicodedata
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path

from .approval import find_project_root
from .guard import BASH_MARKERS, GuardDecision

APPROVE_PREFIXES = ("Approve ", "Zatwierdź ")
CLICKS_FILE = Path(".zavisha/state/approval-clicks.jsonl")
QUESTION_TOOL = "AskUserQuestion"

FORBIDDEN = (";", "&", "|", "<", ">", "`", "$(", "\n", "\r")
# PowerShell treats these as string delimiters too, so a value could end early and run code.
TYPOGRAPHIC_QUOTES = frozenset(chr(c) for c in range(0x2018, 0x2020))
TOKEN_RE = re.compile(r"""\s*(?:"([^"]*)"|'([^']*)'|([^\s"']+))(?=\s|$)""")
RUN_LINE = 'uv run --script "<plugin root>/scripts/approve.py" "<absolute file path>" --by "<name>"'
EDIT_TOOLS = frozenset({"Write", "Edit", "MultiEdit", "NotebookEdit"})

REASON_SHAPE = (
    "Blocked: this command is not in the allowed shape for an approval, so the user's click was not "
    "used and still counts. Retry with exactly " + RUN_LINE + ' (optionally ending with --note "<text>"): '
    "one command, every value in double quotes, the real plugin path, no $, nothing chained, piped or "
    "redirected. Only if that cannot work, give the user the same line to run with the Run button."
)
REASON_NO_CLICK = (
    "Blocked: approval needs the user's click on 'Approve {path}' as the latest answer, with no "
    "message typed after it. Ask the approval question for this file, or give the user this line "
    "to run with the Run button: {line}"
)
REASON_OTHER_FILE = (
    "Blocked: the user's click approved '{clicked}', not this file. Ask the approval question for "
    "this file, or give the user this line to run with the Run button: {line}"
)
REASON_CHANGED = (
    "Blocked: a background task ended after the user's click, and {detail}, so the click was not used. Ask the "
    "approval question for this file again, or give the user this line to run with the Run button: {line}"
)
REASON_USED = (
    "Blocked: the user's click was already used for an approval. Ask the approval question again, "
    "or give the user this line to run with the Run button: {line}"
)
REASON_RELATIVE = (
    "Blocked: give the file to approve as an absolute path, not '{file}'. The approval runs in the "
    "shell's working folder, which may not be the project root."
)
REASON_UNCHECKED = (
    "Blocked: the user's click could not be checked ({detail}). Give the user this line to run with "
    "the Run button instead: {line}"
)


class ClickError(Exception):
    """The transcript cannot be read or a record cannot be understood."""


@dataclass(frozen=True)
class ApprovalCall:
    file: str
    by: str
    note: str | None


@dataclass(frozen=True)
class Click:
    tool_use_id: str
    answers: list[str]
    # option label -> its description, from the offered options; a label offered twice with two different
    # descriptions gets "" (so no exact description check can pass on it)
    descriptions: dict[str, str] = field(default_factory=dict, compare=False)
    asked_at: str | None = field(default=None, compare=False)  # timestamp of the question's record
    notified: bool = field(default=False, compare=False)  # background work ended after the click


def _tokens(command: str) -> list[tuple[str, str]] | None:
    """Shell words as (text, kind), kind being "double", "single" or "bare"; None when quoting
    is unbalanced or a quote is glued to a word."""
    out: list[tuple[str, str]] = []
    pos = 0
    command = command.rstrip()
    while pos < len(command):
        m = TOKEN_RE.match(command, pos)
        if m is None:
            return None
        if m.group(1) is not None:
            out.append((m.group(1), "double"))
        elif m.group(2) is not None:
            out.append((m.group(2), "single"))
        else:
            out.append((m.group(3), "bare"))
        pos = m.end()
    return out


KEYWORD_POSITIONS = {0: "uv", 1: "run", 2: "--script", 5: "--by", 7: "--note"}
VALUE_POSITIONS = (3, 4, 6, 8)


def parse_command(command: str) -> ApprovalCall | None:
    """The single allowed shape: uv run --script "<...>/scripts/approve.py" "<file>" --by "<name>"
    [--note "<text>"]. Keywords are bare words; every value is double-quoted, because PowerShell
    evaluates a bare word starting with '(' or '$' as code. No value may hold '$' (both shells
    expand it inside double quotes) or end with a backslash (Bash reads '\\"' as a literal quote).
    The command may hold no typographic quote (U+2018-U+201F, string delimiters in PowerShell)
    and no control character. Non-ASCII letters are fine. Other backslashes are literal."""
    if not isinstance(command, str) or any(f in command for f in FORBIDDEN):
        return None
    if any(c in TYPOGRAPHIC_QUOTES or unicodedata.category(c) == "Cc" for c in command):
        return None
    lowered = command.lower()
    if sum(lowered.count(m) for m in BASH_MARKERS) != 1:
        return None
    tokens = _tokens(command)
    if tokens is None or len(tokens) not in (7, 9):
        return None
    for i, (text, kind) in enumerate(tokens):
        if i in KEYWORD_POSITIONS:
            if kind != "bare" or text != KEYWORD_POSITIONS[i]:
                return None
        elif kind != "double" or "$" in text or text.endswith("\\"):
            return None
    script, file, by = (tokens[i][0] for i in VALUE_POSITIONS[:3])
    if not script.replace("\\", "/").lower().endswith("/scripts/approve.py"):
        return None
    if not file.strip() or not by.strip() or file.startswith("-"):
        return None
    note = tokens[8][0] if len(tokens) == 9 else None
    return ApprovalCall(file, by, note)


def _answers(record: dict) -> list[str]:
    result = record.get("toolUseResult")
    if not isinstance(result, dict) or not isinstance(result.get("answers"), dict):
        return []  # e.g. a rejected question: answered, but with no label
    values = list(result["answers"].values())
    if not all(isinstance(v, str) for v in values):
        raise ClickError("a question answer has an unknown shape")
    return values


def _offered_labels(tool_use: dict) -> set[str]:
    """The option labels the question offered; an answer outside them was typed ("Other")."""
    questions = tool_use.get("input", {}).get("questions") if isinstance(tool_use.get("input"), dict) else None
    labels: set[str] = set()
    for q in questions if isinstance(questions, list) else []:
        options = q.get("options") if isinstance(q, dict) else None
        for o in options if isinstance(options, list) else []:
            if isinstance(o, dict) and isinstance(o.get("label"), str):
                labels.add(o["label"])
    return labels


def _offered_descriptions(tool_use: dict) -> dict[str, str]:
    """Option label -> its description; "" when the description is missing or the label was offered with two
    different descriptions."""
    questions = tool_use.get("input", {}).get("questions") if isinstance(tool_use.get("input"), dict) else None
    out: dict[str, str] = {}
    for q in questions if isinstance(questions, list) else []:
        options = q.get("options") if isinstance(q, dict) else None
        for o in options if isinstance(options, list) else []:
            if not isinstance(o, dict) or not isinstance(o.get("label"), str):
                continue
            label = o["label"]
            description = o.get("description") if isinstance(o.get("description"), str) else ""
            out[label] = description if out.get(label, description) == description else ""
    return out


NOTIFICATION = "task-notification"


def _is_notification(record: dict) -> bool:
    """A background-task notification written by Claude Code, not a message from the user. Every mark must be there
    (the app sets them apart from the text, so a user who types or pastes the same text does not match); a record
    with a missing or unknown mark counts as the user's message."""
    if record.get("type") == "attachment":
        source = record.get("attachment")
        if not isinstance(source, dict) or source.get("commandMode") != NOTIFICATION:
            return False
        text = source.get("prompt")
    else:
        source, message = record, record.get("message")
        if record.get("promptSource") != "system" or not isinstance(message, dict):
            return False
        text = message.get("content")
    origin = source.get("origin")
    return (isinstance(origin, dict) and origin.get("kind") == NOTIFICATION
            and isinstance(text, str) and text.startswith(f"<{NOTIFICATION}>")
            and text.rstrip().endswith(f"</{NOTIFICATION}>"))


def latest_click(transcript: Path, skip_notifications: bool = False) -> Click | None:
    """The latest answered question, read from the end, with only the answers that are option
    labels it offered. None when something cancels it first: a message from the user (typed,
    queued while the agent worked, or sent with a rejected tool call) or a file-editing tool call
    after the question; also None when there is no answered question at all. A background-task notification
    cancels it too, unless `skip_notifications`: then the click counts and is marked `notified`, and the caller
    must make sure that what the user decided on is still the same."""
    try:
        text = Path(transcript).read_bytes().decode("utf-8")
    except (OSError, UnicodeDecodeError) as exc:
        raise ClickError(f"cannot read the session record: {exc}") from exc
    results: dict[str, dict] = {}
    notified = False
    for line in reversed(text.split("\n")):
        line = line.strip()
        if not line:
            continue
        try:
            record = json.loads(line)
        except ValueError as exc:
            raise ClickError("a line of the session record is not valid JSON") from exc
        if not isinstance(record, dict):
            raise ClickError("a line of the session record is not a JSON object")
        kind = record.get("type")
        if skip_notifications and kind in ("attachment", "user") and _is_notification(record):
            notified = True
            continue
        if kind == "attachment":
            attachment = record.get("attachment")
            if isinstance(attachment, dict) and attachment.get("type") == "queued_command":
                return None  # a message the user typed while the agent was working
            continue
        if kind not in ("user", "assistant") or record.get("isMeta") is True:
            if kind == "user" and record.get("origin") is not None:
                notified = True  # e.g. the report of a finished subagent, which may have changed files
            continue
        message = record.get("message")
        if not isinstance(message, dict):
            raise ClickError(f"a {kind} record has no message")
        content = message.get("content")
        if kind == "user":
            if isinstance(content, str):
                return None  # typed by the user
            if not isinstance(content, list):
                raise ClickError("a user record has unknown content")
            items = [i for i in content if isinstance(i, dict)]
            if any(i.get("type") in ("text", "image") for i in items):
                return None  # typed by the user, alone or with a rejected tool call
            ids = [i.get("tool_use_id") for i in items if i.get("type") == "tool_result"]
            if not ids:
                return None  # a user message with no tool result
            for tool_use_id in ids:
                if isinstance(tool_use_id, str):
                    results.setdefault(tool_use_id, record)
            continue
        if isinstance(content, str):
            continue
        if not isinstance(content, list):
            raise ClickError("an assistant record has unknown content")
        for item in reversed(content):
            if not isinstance(item, dict) or item.get("type") != "tool_use":
                continue
            if item.get("name") in EDIT_TOOLS:
                return None  # a file changed after the question: the user approved other content
            if item.get("name") != QUESTION_TOOL:
                continue
            tool_use_id = item.get("id")
            if isinstance(tool_use_id, str) and tool_use_id in results:
                offered = _offered_labels(item)
                descriptions = _offered_descriptions(item)
                return Click(tool_use_id, [a for a in _answers(results[tool_use_id]) if a in offered],
                             descriptions, record.get("timestamp"), notified)
    return None


def changed_since(asked_at: object, paths: list[Path]) -> str | None:
    """Why one of `paths` (a folder counts with everything in it) may differ from what the user was asked about, or
    None. The time of a folder counts too: it changes when a file in it is added or removed. A write that keeps an
    old file time is not seen."""
    try:
        asked = datetime.fromisoformat(asked_at) if isinstance(asked_at, str) else None
    except ValueError:
        asked = None
    if asked is None or asked.tzinfo is None:
        return "the time of the question is unknown"
    try:
        for top in paths:
            for path in [top, *top.rglob("*")] if top.is_dir() else [top]:
                if path.stat().st_mtime >= asked.timestamp():
                    return f"'{path.name}' changed after the question"
    except OSError as exc:
        return f"the files could not be checked ({exc})"
    return None


def _approved_paths(target: Path, project_root: Path) -> list[Path]:
    """What an approval of `target` covers: a file of knowledge/ or of the project root alone, any other file (a
    change record, a spec proposal) with its whole folder."""
    project_root = Path(project_root).resolve()
    alone = target.parent == project_root or target.is_relative_to(project_root / "knowledge")
    return [target] if alone else [target.parent]


def _resolve(raw: str, root: Path) -> str:
    p = Path(raw)
    if not p.is_absolute():
        p = root / p
    try:
        p = p.resolve()
    except OSError:
        pass
    return os.path.normcase(str(p))


def _lock(f) -> None:
    if os.name == "nt":
        import msvcrt
        f.seek(0)
        msvcrt.locking(f.fileno(), msvcrt.LK_LOCK, 1)
    else:
        import fcntl
        fcntl.flock(f.fileno(), fcntl.LOCK_EX)


def _unlock(f) -> None:
    if os.name == "nt":
        import msvcrt
        f.seek(0)
        msvcrt.locking(f.fileno(), msvcrt.LK_UNLCK, 1)
    # POSIX: closing the file releases the flock.


def _use_click(root: Path, tool_use_id: str, file: str) -> bool:
    """Record the click as used; False when it was used before. Raises OSError/ValueError on a
    broken record file. Locked, so two calls in one message cannot both pass."""
    path = root / CLICKS_FILE
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "a+b") as f:
        _lock(f)
        try:
            f.seek(0)
            for line in f.read().decode("utf-8").split("\n"):
                if not line.strip():
                    continue
                entry = json.loads(line)
                if not isinstance(entry, dict):
                    raise ValueError("a used-clicks line is not a JSON object")
                if entry.get("tool_use_id") == tool_use_id:
                    return False
            row = {"tool_use_id": tool_use_id, "file": file,
                   "time": datetime.now(timezone.utc).isoformat(timespec="seconds")}
            f.seek(0, os.SEEK_END)
            f.write((json.dumps(row, ensure_ascii=False) + "\n").encode("utf-8"))
            f.flush()
        finally:
            _unlock(f)
    return True


def check(command: str, transcript_path: str | None, root: Path) -> GuardDecision:
    call = parse_command(command)
    if call is None:
        return GuardDecision(True, REASON_SHAPE)
    line = command.strip()
    if not Path(call.file).is_absolute():
        # approve.py resolves a relative path against the shell's cwd, not the project root.
        return GuardDecision(True, REASON_RELATIVE.format(file=call.file))
    if not isinstance(transcript_path, str) or not transcript_path:
        return GuardDecision(True, REASON_UNCHECKED.format(detail="no session record in the hook input", line=line))
    try:
        click = latest_click(Path(transcript_path), skip_notifications=True)
    except ClickError as exc:
        return GuardDecision(True, REASON_UNCHECKED.format(detail=exc, line=line))
    clicked = [a[len(p):] for a in (click.answers if click else []) for p in APPROVE_PREFIXES if a.startswith(p)]
    if click is None or len(clicked) != 1 or not clicked[0] or clicked[0] != clicked[0].strip():
        return GuardDecision(True, REASON_NO_CLICK.format(path=call.file, line=line))
    root = Path(root)
    # The skill writes the label relative to the Zavisha project root, found from the file the same
    # way the approval script finds it; Claude Code may be opened in a folder above that project.
    try:
        project_root = find_project_root(Path(call.file))
    except (OSError, ValueError):
        project_root = None
    target = _resolve(call.file, root)  # call.file is absolute
    if not any(_resolve(clicked[0], r) == target for r in (root, project_root) if r is not None):
        return GuardDecision(True, REASON_OTHER_FILE.format(clicked=clicked[0], line=line))
    if click.notified:  # the background task that ended may have changed what the user approved
        changed = changed_since(click.asked_at, _approved_paths(Path(call.file).resolve(), project_root or root))
        if changed:
            return GuardDecision(True, REASON_CHANGED.format(detail=changed, line=line))
    try:
        fresh = _use_click(project_root or root, click.tool_use_id, clicked[0])
    except (OSError, ValueError) as exc:
        return GuardDecision(True, REASON_UNCHECKED.format(detail=f"cannot record the click as used: {exc}", line=line))
    if not fresh:
        return GuardDecision(True, REASON_USED.format(line=line))
    return GuardDecision(False, f"approval of {clicked[0]} allowed after the user's click", allow=True)
