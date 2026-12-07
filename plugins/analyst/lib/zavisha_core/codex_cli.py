"""One non-interactive, read-only Codex CLI call (shared by the eval judge and the gate judge).

The call follows the pins in docs/research/2026-12-plan06-eval.md (CODEX_CALL): `codex exec` from an
empty temporary directory, read-only sandbox, no session files, no user config or rules, the prompt on
standard input and the final message read from the `-o` file (stdout is never parsed). This module never
reads, sets or forwards `OPENAI_API_KEY` or `CODEX_API_KEY`: Codex uses the user's own login.

A result is either the final message text or an error kind:
- `missing`: no `codex` on PATH;
- `limit`: a usage or rate limit (CODEX_LIMIT_PATTERN without 401); callers pause, they never pass;
- `auth`: a failed sign-in (HTTP 401);
- `failed`: anything else (timeout, non-zero exit, empty or missing `-o` file).
"""
from __future__ import annotations

import re
import shutil
import subprocess
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Literal

from .spec_engine import run_bounded

CODEX_MODEL_DEFAULT = "gpt-6.2-sol"
# CODEX_LIMIT_PATTERN minus the 401 alternative: a 401 is a failed sign-in, not a usage limit.
LIMIT_RE = re.compile(r"you[’']ve hit your usage limit|you hit your spend cap|workspace is out of credits"
                      r"|rate limit exceeded|quota exceeded|exceeded retry limit, last status: 429", re.IGNORECASE)
AUTH_RE = re.compile(r"last status: 401|401 unauthorized", re.IGNORECASE)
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


def classify_output(output: str) -> CodexErrorKind | None:
    """`auth` or `limit` from the combined stdout and stderr text, else None."""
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
                           encoding="utf-8", capture_output=True)
            except subprocess.TimeoutExpired:
                return CodexResult(error="failed", detail=f"codex timed out after {timeout_s:g}s")
            except OSError as exc:
                return CodexResult(error="failed", detail=f"cannot run codex: {exc}")
            output = f"{done.stdout or ''}\n{done.stderr or ''}"
            kind = classify_output(output)
            if kind == "auth":
                result = CodexResult(error="auth", detail="codex not signed in")
            elif kind == "limit":
                result = CodexResult(error="limit", detail=_limit_detail(output))
            elif done.returncode != 0:
                result = CodexResult(error="failed", detail=f"codex exited with code {done.returncode}: "
                                                            f"{(done.stderr or '').strip()[-STDERR_TAIL:]}")
            else:
                try:
                    text = out_file.read_text(encoding="utf-8")
                except (OSError, UnicodeDecodeError):
                    text = ""
                result = (CodexResult(text=text) if text.strip()
                          else CodexResult(error="failed", detail="codex wrote no final message"))
    except OSError:
        pass  # cleanup of the temporary directory failed; the result is unaffected
    return result or CodexResult(error="failed", detail="codex did not run")
