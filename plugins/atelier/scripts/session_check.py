"""SessionStart hook: prints environment warnings as session context. Standard library only.

Silent when everything is fine. Always exits 0.
"""
from __future__ import annotations

import shutil
import sys
from pathlib import Path
from typing import Callable

UV_HINT = (
    "WARNING: 'uv' not found on PATH; Atelier hooks and checks need it. "
    "Install: winget install astral-sh.uv (see https://docs.astral.sh/uv/)."
)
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


def guard_self_test(plugin_root: Path) -> str | None:
    if (Path(plugin_root) / "lib" / "atelier_core" / "guard.py").is_file():
        return None
    return GUARD_MISSING


def main() -> int:
    lines = environment_warnings(shutil.which)
    problem = guard_self_test(Path(__file__).resolve().parents[1])
    if problem:
        lines.append(problem)
    if lines:
        sys.stdout.write("\n".join(lines) + "\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
