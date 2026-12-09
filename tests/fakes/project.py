"""An initialised Zavisha project for hook tests: the hooks act only where /zavisha:init wrote .zavisha/config.yml."""
from __future__ import annotations

from pathlib import Path


def init_zavisha(root: Path) -> Path:
    """Mark `root` as a project initialised with /zavisha:init; return it."""
    root = Path(root)
    (root / ".zavisha").mkdir(parents=True, exist_ok=True)
    (root / ".zavisha" / "config.yml").write_text("work_model: ai-native\n", encoding="utf-8")
    return root
