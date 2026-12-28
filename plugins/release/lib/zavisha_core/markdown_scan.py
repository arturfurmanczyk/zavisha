"""Markdown scanning helpers shared by the knowledge checks and the gates."""
from __future__ import annotations

import re

_FENCE_RE = re.compile(r"^ {0,3}(`{3,}|~{3,})(.*)$")


class FenceTracker:
    """Tracks fenced code blocks line by line (CommonMark rules: marker character and length).

    A fence closes only on a line with the same character, at least as many markers and no
    other text. A fence that never closes runs to the end of the file (`unclosed` is then true).
    """

    def __init__(self) -> None:
        self._open: str | None = None

    def skip(self, line: str) -> bool:
        """True when `line` is a fence delimiter or inside a fenced block."""
        m = _FENCE_RE.match(line)
        if self._open is not None:
            if m and m.group(1)[0] == self._open[0] and len(m.group(1)) >= len(self._open) \
                    and not m.group(2).strip():
                self._open = None
            return True
        if m and not (m.group(1)[0] == "`" and "`" in m.group(2)):
            self._open = m.group(1)
            return True
        return False

    @property
    def unclosed(self) -> bool:
        return self._open is not None
