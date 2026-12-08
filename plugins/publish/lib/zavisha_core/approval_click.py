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
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

from .guard import BASH_MARKERS, GuardDecision

APPROVE_PREFIXES = ("Approve ", "Zatwierdź ")
CLICKS_FILE = Path(".zavisha/state/approval-clicks.jsonl")
QUESTION_TOOL = "AskUserQuestion"

FORBIDDEN = (";", "&", "|", "<", ">", "`", "$(", "\n", "\r")
# PowerShell treats these as string delimiters too, so a value could end early and run code.
TYPOGRAPHIC_QUOTES = frozenset(chr(c) for c in range(0x2018, 0x2020))
TOKEN_RE = re.compile(r"""\s*(?:"([^"]*)"|'([^']*)'|([^\s"']+))(?=\s|$)""")
RUN_LINE = 'uv run --script "<plugin root>/scripts/approve.py" "<file>" --by "<name>"'

REASON_SHAPE = (
    "Blocked: an approval call must be exactly " + RUN_LINE + ' with an optional --note "<text>", '
    "and nothing chained, piped or redirected. Without the user's click, approval is human-only: "
    "give the user that line to run with the Run button."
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


def latest_click(transcript: Path) -> Click | None:
    """The latest answered question, read from the end. None when a message typed by the user
    comes first, or when there is no answered question at all."""
    try:
        text = Path(transcript).read_bytes().decode("utf-8")
    except (OSError, UnicodeDecodeError) as exc:
        raise ClickError(f"cannot read the session record: {exc}") from exc
    results: dict[str, dict] = {}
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
        if kind not in ("user", "assistant") or record.get("isMeta") is True:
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
            ids = [i.get("tool_use_id") for i in content if isinstance(i, dict) and i.get("type") == "tool_result"]
            if not ids:
                return None  # typed by the user (text or image items)
            for tool_use_id in ids:
                if isinstance(tool_use_id, str):
                    results.setdefault(tool_use_id, record)
            continue
        if isinstance(content, str):
            continue
        if not isinstance(content, list):
            raise ClickError("an assistant record has unknown content")
        for item in reversed(content):
            if not isinstance(item, dict) or item.get("type") != "tool_use" or item.get("name") != QUESTION_TOOL:
                continue
            tool_use_id = item.get("id")
            if isinstance(tool_use_id, str) and tool_use_id in results:
                return Click(tool_use_id, _answers(results[tool_use_id]))
    return None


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
        click = latest_click(Path(transcript_path))
    except ClickError as exc:
        return GuardDecision(True, REASON_UNCHECKED.format(detail=exc, line=line))
    clicked = [a[len(p):] for a in (click.answers if click else []) for p in APPROVE_PREFIXES if a.startswith(p)]
    if click is None or len(clicked) != 1 or not clicked[0] or clicked[0] != clicked[0].strip():
        return GuardDecision(True, REASON_NO_CLICK.format(path=call.file, line=line))
    root = Path(root)
    if _resolve(clicked[0], root) != _resolve(call.file, root):  # call.file is absolute
        return GuardDecision(True, REASON_OTHER_FILE.format(clicked=clicked[0], line=line))
    try:
        fresh = _use_click(root, click.tool_use_id, clicked[0])
    except (OSError, ValueError) as exc:
        return GuardDecision(True, REASON_UNCHECKED.format(detail=f"cannot record the click as used: {exc}", line=line))
    if not fresh:
        return GuardDecision(True, REASON_USED.format(line=line))
    return GuardDecision(False, f"approval of {clicked[0]} allowed after the user's click", allow=True)
