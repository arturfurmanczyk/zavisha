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

# Sections a template carries but older knowledge files may lack: not required, so files written before the
# section existed keep passing. `goals` and `states` arrived after 0.3.0; `relations` and the generated diagram
# sections `state-diagrams` and `domain-model-diagram` with the diagram default sections.
OPTIONAL_SECTIONS: dict[str, list[str]] = {
    "product": ["goals", "first-version"],
    "domain": ["states", "relations", "state-diagrams", "domain-model-diagram"],
}
