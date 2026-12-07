"""One non-interactive, read-only Codex CLI call (shared by the eval judge and the gate judge).

The call follows the pins in docs/research/2026-12-plan06-eval.md (CODEX_CALL): `codex exec` from an
empty temporary directory, read-only sandbox, no session files, no user config or rules, the prompt on
standard input and the final message read from the `-o` file (stdout is never parsed). This module never
reads, sets or forwards `OPENAI_API_KEY` or `CODEX_API_KEY`: Codex uses the user's own login.
The child gets a scrubbed environment (`child_env.codex_env`): never `ZAVISHA` or `ANTHROPIC_API_KEY`
(ruling R14), so a prompt-injected answer cannot make Codex print the eval key.

A result is either the final message text or an error kind:
- `missing`: no `codex` on PATH;
- `limit`: a usage or rate limit (CODEX_LIMIT_PATTERN without 401); callers pause, they never pass;
- `auth`: a failed sign-in (`last status: 401`);
- `failed`: anything else (timeout, non-zero exit, empty or missing `-o` file).

Exit 0 with a non-empty `-o` file is a valid answer and is never classified: `-o` still echoes the final
message on stdout and stderr carries the progress stream with the prompt, so the material itself may say
"rate limit exceeded" or "401". Only a failed call is classified, and only from stderr: its `ERROR:` lines
when it has any, else all of it.
"""
from __future__ import annotations

import re
import shutil
import subprocess
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Literal

from .child_env import codex_env
from .spec_engine import run_bounded

CODEX_MODEL_DEFAULT = "gpt-6.2-sol"
# CODEX_LIMIT_PATTERN minus the 401 alternative: a 401 is a failed sign-in, not a usage limit.
LIMIT_RE = re.compile(r"you[’']ve hit your usage limit|you hit your spend cap|workspace is out of credits"
                      r"|rate limit exceeded|quota exceeded|exceeded retry limit, last status: 429", re.IGNORECASE)
AUTH_RE = re.compile(r"last status: 401\b", re.IGNORECASE)  # the pinned sign-in form only
_TRY_AGAIN_RE = re.compile(r"try again (?:at [^.\n]+|later)\.?", re.IGNORECASE)
STDERR_TAIL = 2000

CodexErrorKind = Literal["missing", "limit", "auth", "failed"]


@dataclass
class CodexResult:
    text: str | None = None
    error: CodexErrorKind | None = None
    detail: str = ""


def codex_command(exe: str, workdir: str, out_file: str, model: str | None) -> list[str]:
    cmd = [exe, "exec", "--sandbox", "read-only", "--skip-git-repo-check", "--ephemeral",
           "--ignore-user-config", "--ignore-rules", "--cd", workdir]
    if model:
        cmd += ["-m", model]
    return cmd + ["-o", out_file, "-"]


def _limit_detail(output: str) -> str:
    match = LIMIT_RE.search(output)
    again = _TRY_AGAIN_RE.search(output)
    text = match.group(0) if match else "usage limit"
    return f"codex usage limit reached ({text})" + (f"; {again.group(0)}" if again else "")


def _error_text(stderr: str) -> str:
    """The `ERROR:` lines of a failed call's stderr, or all of it when it has none."""
    lines = [line for line in stderr.splitlines() if line.lstrip().startswith("ERROR:")]
    return "\n".join(lines) if lines else stderr


def classify_output(stderr: str) -> CodexErrorKind | None:
    """`auth` or `limit` from a failed call's stderr (its `ERROR:` lines when present), else None."""
    output = _error_text(stderr)
    if AUTH_RE.search(output):
        return "auth"
    if LIMIT_RE.search(output):
        return "limit"
    return None


def run_codex(prompt: str, *, model: str | None, timeout_s: float, run: Callable = run_bounded,
              which: Callable = shutil.which) -> CodexResult:
    exe = which("codex")
    if not exe:
        return CodexResult(error="missing", detail="codex not installed")
    result: CodexResult | None = None
    try:
        with tempfile.TemporaryDirectory(prefix="zavisha-codex-", ignore_cleanup_errors=True) as tmp:
            workdir, out_dir = Path(tmp) / "work", Path(tmp) / "out"
            workdir.mkdir()
            out_dir.mkdir()
            out_file = out_dir / "last-message.txt"
            cmd = codex_command(exe, str(workdir), str(out_file), model)
            try:
                done = run(cmd, input=prompt, cwd=str(workdir), timeout=timeout_s, text=True,
                           encoding="utf-8", capture_output=True, env=codex_env())
            except subprocess.TimeoutExpired:
                return CodexResult(error="failed", detail=f"codex timed out after {timeout_s:g}s")
            except OSError as exc:
                return CodexResult(error="failed", detail=f"cannot run codex: {exc}")
            try:
                text = out_file.read_text(encoding="utf-8")
            except (OSError, UnicodeDecodeError):
                text = ""
            stderr = done.stderr or ""
            valid = done.returncode == 0 and bool(text.strip())
            kind = None if valid else classify_output(stderr)  # a valid answer is never classified
            if valid:
                result = CodexResult(text=text)
            elif kind == "auth":
                result = CodexResult(error="auth", detail="codex not signed in")
            elif kind == "limit":
                result = CodexResult(error="limit", detail=_limit_detail(_error_text(stderr)))
            elif done.returncode != 0:
                result = CodexResult(error="failed", detail=f"codex exited with code {done.returncode}: "
                                                            f"{stderr.strip()[-STDERR_TAIL:]}")
            else:
                result = CodexResult(error="failed", detail="codex wrote no final message")
    except OSError:
        pass  # cleanup of the temporary directory failed; the result is unaffected
    return result or CodexResult(error="failed", detail="codex did not run")
