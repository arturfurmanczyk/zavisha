"""Required sections of each knowledge template (section ids, not headings)."""
from __future__ import annotations

TEMPLATE_SECTIONS: dict[str, list[str]] = {
    "index": [],
    "log": [],
    "product": ["purpose", "priorities", "not-the-product", "open-questions", "agent-rules"],
    "domain": ["glossary", "business-rules", "processes", "roles", "discrepancies",
               "open-questions", "agent-rules"],
    "architecture": ["standards", "systems", "data-sources", "agent-access", "decisions",
                     "open-questions", "agent-rules"],
}
