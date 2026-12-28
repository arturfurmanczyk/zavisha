"""Flag decisions by click: `flags.py decide` and `flags.py unlink` are the human's decisions on a consequence
flag. The guard lets one such call through only right after the user's click on the matching option of the
question tool ("FLAG-003: Accept the risk", "FLAG-003: Odepnij od <change>", ...), whose description holds the
same reason, decider and evidence as the command, character for character.

Like approval_click, every error blocks (fail closed) and one click allows one command.
"""
from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass
from pathlib import Path

from .approval_click import (
    FORBIDDEN,
    TYPOGRAPHIC_QUOTES,
    ClickError,
    _tokens,
    _use_click,
    changed_since,
    latest_click,
)
from .guard import GuardDecision

FLAG_MARKERS = ("zavisha_core.flags", "from zavisha_core import flags")
DECISIONS = ("decide", "unlink")
STATUS_LABELS = {
    "not-applicable": ("Not applicable", "Nie dotyczy"),
    "addressed": ("Requirement added", "Wymóg dopisany"),
    "handed-over": ("To an expert", "Do eksperta"),
    "accepted": ("Accept the risk", "Przyjmuję ryzyko"),
}
# Where a requirement cited as evidence may be defined.
EVIDENCE_FOLDERS = ("knowledge", "specs", "openspec", ".zavisha/changes")
UNLINK_LABELS = ("Unlink from ", "Odepnij od ")
# Scripts whose simple runs may name the register in a value (they write it themselves or only read it).
OWN_SCRIPTS = ("flags.py", "gate.py", "approve.py")

_DECISION_WORD_RE = re.compile(r"\b(?:decide|unlink)\b")
# A subcommand the shell works out first ($X, {decide,...}, dec[i]de, @args) cannot be read here.
_SHELL_MADE = "$%{}()[]*?@"
_ANY_LAUNCHER_RE = re.compile(r"\b(?:uv|py|python[0-9.]*|bash|sh|pwsh|powershell|cmd)\b")
_SHELL_MADE_AFTER_RE = re.compile(r"flags\.py[\"']*\s+[^\s]*[$%{}()\[\]*?@]")
_FLAG_ID_RE = re.compile(r"FLAG-[0-9]+")
_LAUNCHER_RE = re.compile(r"(?:uv|py|python[0-9]*(?:\.[0-9]+)?)(?:\.exe)?")

DECIDE_LINE = ('uv run --script "<plugin root>/scripts/flags.py" decide FLAG-NNN --status <status> --by "<name>" '
               '--reason "<text>" [--evidence "<text>"]')
UNLINK_LINE = ('uv run --script "<plugin root>/scripts/flags.py" unlink FLAG-NNN --change "<change>" --by "<name>" '
               '--reason "<text>"')

REASON_SHAPE = (
    "Blocked: this command is not in the allowed shape for a flag decision, so the user's click was not used and "
    "still counts. Retry with exactly " + DECIDE_LINE + " (status: not-applicable, addressed, handed-over or "
    "accepted) or " + UNLINK_LINE + ", with the options in that order: one command, the subcommand, the flag id "
    "and the status as bare words, every other value in double quotes and not blank, the real plugin path, no "
    "--root, nothing chained, piped or redirected. The reason (and every other value) must not contain $ ; & | "
    "< > ` , a line break, a control character or a typographic quote, and must not end with a backslash."
)
REASON_NO_CLICK = (
    "Blocked: this flag decision needs the user's click on '{en}' (or '{pl}') as the latest answer, with no "
    "message typed and no file changed after it. Ask the flag question with that option and the description "
    "'{description}' (with the Polish label: '{description_pl}'), or give the user this line to run with the Run button: {line}"
)
REASON_DESCRIPTION = (
    "Blocked: the option '{label}' the user clicked did not show this decision: its description must be exactly "
    "'{description}', character for character, so the user saw the reason, decider and evidence they decided. "
    "The click was not used. Ask the question again with that description, or give the user this line to run "
    "with the Run button: {line}"
)
REASON_CHANGED = (
    "Blocked: a background task ended after the user's click, and {detail}, so the click was not used. Ask the flag "
    "question again, or give the user this line to run with the Run button: {line}"
)
REASON_USED = (
    "Blocked: the user's click was already used for a flag decision; one click allows one command. Ask the "
    "question again, or give the user this line to run with the Run button: {line}"
)
REASON_UNCHECKED = (
    "Blocked: the user's click could not be checked ({detail}). Give the user this line to run with the Run "
    "button instead: {line}"
)


@dataclass(frozen=True)
class FlagCall:
    action: str  # "decide" or "unlink"
    flag: str
    status: str  # "" for unlink
    change: str  # "" for decide
    by: str
    reason: str
    evidence: str  # for unlink: the change name


def option_texts(by: str, reason: str, evidence: str) -> tuple[str, str]:
    """The option description the question must show: (English, Polish)."""
    shown = evidence or "-"
    return (f"Reason: {reason} / By: {by} / Evidence: {shown}",
            f"Powód: {reason} / Decyduje: {by} / Dowód: {shown}")


def labels(call: FlagCall) -> tuple[str, str]:
    """The option labels for this decision: (English, Polish)."""
    if call.action == "unlink":
        return tuple(f"{call.flag}: {prefix}{call.change}" for prefix in UNLINK_LABELS)  # type: ignore[return-value]
    en, pl = STATUS_LABELS[call.status]
    return f"{call.flag}: {en}", f"{call.flag}: {pl}"


# --- recognising a decision ----------------------------------------------------------------------------------

def _file_name(word: str) -> str:
    return word.replace("\\", "/").rsplit("/", 1)[-1].lower()


def _words(command: str, glued: bool = False) -> list[tuple[str, str]] | None:
    """The words of a simple command as (text, kind), kind "bare", "double", "single" (or "mixed" for a word
    glued from several parts, only when `glued`); None when the command is not simple: something that chains or
    runs code stands outside quotes, a double-quoted value holds $( or a backtick, there is a typographic quote,
    a backslash stands right before a quote (the shells read it differently), or quoting is unbalanced.
    Without `glued` the command must also split into words with approval_click._tokens. With `glued` a bare
    part may not hold ( ) { } either (PowerShell runs a bare word in parentheses)."""
    if any(c in TYPOGRAPHIC_QUOTES for c in command):
        return None
    command = command.rstrip()
    words: list[tuple[str, str]] = []
    i, n = 0, len(command)
    while True:
        while i < n and command[i].isspace():
            if command[i] in "\r\n":
                return None
            i += 1
        if i >= n:
            break
        parts: list[tuple[str, str]] = []
        while i < n and not command[i].isspace():
            c = command[i]
            if c in "\"'":
                end = command.find(c, i + 1)
                if end == -1:
                    return None
                seg = command[i + 1:end]
                if c == '"' and ("$(" in seg or "`" in seg or seg.endswith("\\")):
                    return None
                parts.append((seg, "double" if c == '"' else "single"))
                i = end + 1
            else:
                j = i
                while j < n and not command[j].isspace() and command[j] not in "\"'":
                    j += 1
                seg = command[i:j]
                if any(f in seg for f in FORBIDDEN) or (seg.endswith("\\") and j < n and command[j] in "\"'"):
                    return None
                if glued and any(ch in seg for ch in "(){}"):
                    return None
                parts.append((seg, "bare"))
                i = j
        if len(parts) > 1 and not glued:
            return None
        words.append(("".join(t for t, _ in parts), parts[0][1] if len(parts) == 1 else "mixed"))
    if not glued and _tokens(command) is None:
        return None
    return words


def is_decision(command: str) -> bool:
    """True when the command may run a flag decision (decide or unlink) of flags.py or its module."""
    if not isinstance(command, str):
        return False
    low = command.lower()
    if any(m in low for m in FLAG_MARKERS):
        return True
    if "flags.py" not in low:
        return False
    # A quoted value glued to a bare prefix (--fact="...", --result law="...") is still one shell word, so a
    # quoted "decide" in it does not make the command a decision.
    words = _words(command)
    if words is None:
        words = _words(command, glued=True)
    if words is None:
        return bool(_DECISION_WORD_RE.search(low.replace("\\", ""))
                    or (_ANY_LAUNCHER_RE.search(low) and _SHELL_MADE_AFTER_RE.search(low)))
    texts = [text.lower() for text, _kind in words]
    found = False
    for i, text in enumerate(texts):
        if _file_name(text) != "flags.py":
            continue
        found = True
        rest = [t.replace("\\", "").replace("^", "") if t.replace("\\", "").replace("^", "") in DECISIONS else t
                for t in texts[i + 1:]]
        runs = i == 0 or any(_LAUNCHER_RE.fullmatch(_file_name(t)) for t in texts[:i])
        if rest and runs and any(c in rest[0] for c in _SHELL_MADE):
            return True
        if rest and (rest[0] in DECISIONS or (rest[0].startswith("-") and any(r in DECISIONS for r in rest[1:]))):
            return True
    if found:
        return False
    return any(kind != "bare" and "flags.py" in text.lower() and is_decision(text) for text, kind in words)


def runs_own_script(command: str) -> bool:
    """A simple command that runs flags.py, gate.py or approve.py (uv run [--script] <script> ..., python
    <script> ...): it may name the register in a value; its own checks still apply."""
    if not isinstance(command, str):
        return False
    words = _words(command, glued=True)
    if not words or not _LAUNCHER_RE.fullmatch(_file_name(words[0][0])):
        return False
    rest = [text for text, _kind in words[1:]]
    if _file_name(words[0][0]).startswith("uv"):
        if not rest or rest[0] != "run":
            return False
        rest = _skip_options(rest[1:], _UV_FLAGS, _UV_VALUE_OPTIONS)
        if rest is None:
            return False
        if rest and _LAUNCHER_RE.fullmatch(_file_name(rest[0])) and not _file_name(rest[0]).startswith("uv"):
            rest = _skip_python_options(rest[1:])  # uv run python <script> ...
    else:
        rest = _skip_python_options(rest)
    return bool(rest) and _file_name(rest[0]) in OWN_SCRIPTS


# Options of `uv run` before the script. Only known ones are skipped; an unknown option means "not sure", so the
# command gets no exemption (the register check then applies as to any other command).
_UV_FLAGS = frozenset({
    "--script", "-s", "--gui-script", "--no-project", "--isolated", "--active", "--no-active", "--no-sync",
    "--frozen", "--locked", "--offline", "--no-cache", "-n", "--quiet", "-q", "-qq", "--verbose", "-v", "-vv",
    "--no-dev", "--dev", "--all-extras", "--all-groups", "--no-default-groups", "--exact", "--inexact",
    "--no-editable", "--native-tls", "--no-progress", "--no-config", "--no-python-downloads", "--managed-python",
    "--no-managed-python", "--compile-bytecode", "--no-build-isolation", "--no-build", "--no-binary",
    "--no-sources", "--upgrade", "-U", "--reinstall", "--refresh", "--no-env-file", "--all-packages", "--preview",
    "--no-preview", "--system-certs",
})
_UV_VALUE_OPTIONS = frozenset({
    "--python", "-p", "--with", "-w", "--with-editable", "--with-requirements", "--directory", "--project",
    "--package", "--extra", "--no-extra", "--group", "--no-group", "--only-group", "--env-file", "--index",
    "--default-index", "--index-url", "-i", "--extra-index-url", "--find-links", "-f", "--index-strategy",
    "--keyring-provider", "--resolution", "--prerelease", "--fork-strategy", "--exclude-newer", "--link-mode",
    "--cache-dir", "--config-file", "--color", "--python-preference", "--python-platform", "--allow-insecure-host",
    "--upgrade-package", "-P", "--reinstall-package", "--no-build-package", "--no-binary-package",
    "--config-setting", "-C", "--refresh-package", "--no-install-package",
})
# Python interpreter flags without a value (combinable: -uB); -W and -X take one; -c and -m are code, not a script.
_PY_FLAG_LETTERS = frozenset("bBdEiIOPqRsSuvx")
_PY_VALUE_OPTIONS = ("-W", "-X")
_PY_VERSION_RE = re.compile(r"-[0-9]+(?:\.[0-9]+)?(?:-(?:32|64))?|-V:\S+")  # the py launcher's -3, -3.12, -V:3.12


def _skip_options(rest: list[str], flags: frozenset[str], valued: frozenset[str]) -> list[str] | None:
    """The words after the leading options; None when an option is unknown or its value is missing. `--opt=value`
    and a glued short value (`-p3.12`) count as one word."""
    while rest and rest[0].startswith("-"):
        word = rest[0]
        if word == "--":
            return rest[1:]
        name = word.split("=", 1)[0]
        if "=" in word:
            if name not in valued:
                return None
            rest = rest[1:]
        elif word in flags:
            rest = rest[1:]
        elif word in valued:
            if len(rest) < 2:
                return None
            rest = rest[2:]
        elif not word.startswith("--") and len(word) > 2 and word[:2] in valued:
            rest = rest[1:]
        else:
            return None
    return rest


def _skip_python_options(rest: list[str]) -> list[str]:
    """The words after the interpreter's leading options; [] (no script) for -c, -m or an unknown option."""
    while rest and rest[0].startswith("-"):
        word = rest[0]
        if word in _PY_VALUE_OPTIONS:
            if len(rest) < 2:
                return []
            rest = rest[2:]
        elif word[:2] in _PY_VALUE_OPTIONS or _PY_VERSION_RE.fullmatch(word):
            rest = rest[1:]
        elif len(word) > 1 and not word.startswith("--") and all(ch in _PY_FLAG_LETTERS for ch in word[1:]):
            rest = rest[1:]
        else:
            return []  # -c, -m, - (stdin) or an option not known here
    return rest


# --- the allowed shape ---------------------------------------------------------------------------------------

_SCRIPT, _FLAG, _STATUS, _VALUE = "<script>", "<flag>", "<status>", "<value>"
_DECIDE = ("uv", "run", "--script", _SCRIPT, "decide", _FLAG, "--status", _STATUS, "--by", _VALUE,
           "--reason", _VALUE)
_DECIDE_EVIDENCE = _DECIDE + ("--evidence", _VALUE)
_UNLINK = ("uv", "run", "--script", _SCRIPT, "unlink", _FLAG, "--change", _VALUE, "--by", _VALUE,
           "--reason", _VALUE)


def parse_command(command: str) -> FlagCall | None:
    """The two allowed shapes (see DECIDE_LINE and UNLINK_LINE); None for anything else."""
    if not isinstance(command, str) or any(f in command for f in FORBIDDEN):
        return None
    if any(c in TYPOGRAPHIC_QUOTES or unicodedata.category(c) == "Cc" for c in command):
        return None
    tokens = _tokens(command)
    if tokens is None or len(tokens) < 5 or tokens[4][1] != "bare":
        return None
    shapes = {("decide", 12): _DECIDE, ("decide", 14): _DECIDE_EVIDENCE, ("unlink", 12): _UNLINK}
    shape = shapes.get((tokens[4][0], len(tokens)))
    if shape is None:
        return None
    values: list[str] = []
    for (text, kind), want in zip(tokens, shape):
        if want == _FLAG:
            if kind != "bare" or not _FLAG_ID_RE.fullmatch(text):
                return None
        elif want == _STATUS:
            if kind != "bare" or text not in STATUS_LABELS:
                return None
        elif want in (_SCRIPT, _VALUE):
            if kind != "double" or not text.strip() or "$" in text or text.endswith("\\"):
                return None
            if want == _SCRIPT and not text.replace("\\", "/").lower().endswith("/scripts/flags.py"):
                return None
        elif kind != "bare" or text != want:
            return None
        values.append(text)
    if shape is _UNLINK:
        _uv, _run, _s, _script, _a, flag, _c, change, _b, by, _r, reason = values
        return FlagCall("unlink", flag, "", change, by, reason, change)
    flag, status, by, reason = values[5], values[7], values[9], values[11]
    evidence = values[13] if len(values) == 14 else ""
    return FlagCall("decide", flag, status, "", by, reason, evidence)


def check(command: str, transcript_path: str | None, root: Path) -> GuardDecision:
    call = parse_command(command)
    if call is None:
        return GuardDecision(True, REASON_SHAPE)
    line = command.strip()
    en, pl = labels(call)
    texts = option_texts(call.by, call.reason, call.evidence)
    if not isinstance(transcript_path, str) or not transcript_path:
        return GuardDecision(True, REASON_UNCHECKED.format(detail="no session record in the hook input", line=line))
    try:
        click = latest_click(Path(transcript_path), skip_notifications=True)
    except ClickError as exc:
        return GuardDecision(True, REASON_UNCHECKED.format(detail=exc, line=line))
    label = next((a for a in (click.answers if click else []) if a in (en, pl)), None)
    if click is None or label is None:
        return GuardDecision(True, REASON_NO_CLICK.format(en=en, pl=pl, description=texts[0],
                                                         description_pl=texts[1], line=line))
    expected = texts[0] if label == en else texts[1]
    if click.descriptions.get(label) != expected:
        return GuardDecision(True, REASON_DESCRIPTION.format(label=label, description=expected, line=line))
    if click.notified:  # the background task may have changed the flag, or the requirement cited as evidence
        project = Path(root)
        paths = [project / "knowledge" / "analysis" / "flags.md"]
        if call.status == "addressed":
            paths += [p for name in EVIDENCE_FOLDERS if (p := project / name).exists()]
        changed = changed_since(click.asked_at, paths)
        if changed:
            return GuardDecision(True, REASON_CHANGED.format(detail=changed, line=line))
    try:
        fresh = _use_click(Path(root), click.tool_use_id, label)
    except (OSError, ValueError) as exc:
        return GuardDecision(True, REASON_UNCHECKED.format(detail=f"cannot record the click as used: {exc}",
                                                           line=line))
    if not fresh:
        return GuardDecision(True, REASON_USED.format(line=line))
    return GuardDecision(False, f"flag decision '{label}' allowed after the user's click", allow=True)
