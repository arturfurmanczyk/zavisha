"""The rule files next to the draw skill: one per diagram type, and the explanations of failed checks."""
import re
from pathlib import Path

import pytest

from zavisha_core.diagram_model import DIAGRAM_TYPES

REPO = Path(__file__).resolve().parents[1]
REFS = REPO / "plugins" / "diagram" / "skills" / "draw" / "references"
TYPES = REFS / "types"

FIX_IDS = {"diagram.empty", "diagram.id", "diagram.kind", "diagram.group-ref", "diagram.edge-endpoints",
           "diagram.boundary-crossing", "diagram.state-initial", "diagram.state-reachable", "diagram.state-exit",
           "diagram.multiplicity", "diagram.message-order", "diagram.source", "diagram.orphan-node",
           "diagram.picture", "diagram.glossary-term"}
TABLES = {"data-flow": ("nodes", "edges", "groups"), "context": ("nodes", "edges", "groups"),
          "c4-container": ("nodes", "edges", "groups"), "state-machine": ("states", "transitions"),
          "domain-model": ("concepts", "relations"), "sequence": ("participants", "messages")}
LIMITS = {"data-flow": "10 nodes", "context": "10 nodes", "c4-container": "10 nodes", "state-machine": "12 states",
          "domain-model": "10 concepts", "sequence": "8 participants and 30 messages"}
KINDS = {"data-flow": ("actor", "process", "store", "external"), "context": ("person", "system", "external"),
         "c4-container": ("nodes", "edges", "groups", "person", "container", "database", "external"),
         "state-machine": ("states", "transitions", "initial", "state", "final"),
         "domain-model": ("concepts", "relations", "concept"),
         "sequence": ("participants", "messages", "actor", "system")}


def _flat(path: Path) -> str:
    return " ".join(path.read_text(encoding="utf-8").split())


def test_every_type_has_a_rules_file():
    assert {p.stem for p in TYPES.glob("*.md")} == set(DIAGRAM_TYPES)


@pytest.mark.parametrize("name", sorted(TABLES))
def test_type_file_is_complete_and_self_contained(name):
    text = _flat(TYPES / f"{name}.md")
    for table in TABLES[name]:
        assert f"`{table}`: `" in text          # the column list
    assert LIMITS[name] in text
    assert "never remove an element that has a source" in text
    for other in set(DIAGRAM_TYPES) - {name}:
        assert f"as in `{other}`" not in text
    for kind in KINDS[name]:
        assert f"`{kind}`" in text, kind


def test_crossing_rule_is_in_every_type_with_boundaries():
    for name in ("data-flow", "context", "c4-container"):
        text = _flat(TYPES / f"{name}.md")
        assert "crosses a boundary" in text and "`Data` and `Personal`" in text


def test_fixes_explain_exactly_the_known_checks():
    text = (REFS / "fixes.md").read_text(encoding="utf-8")
    assert set(re.findall(r"(?m)^## (\S+)$", text)) == FIX_IDS


def test_state_checks_mention_the_business_view():
    text = (REFS / "fixes.md").read_text(encoding="utf-8")
    sections = dict(re.findall(r"(?ms)^## (\S+)\n(.*?)(?=^## |\Z)", text))
    for cid in ("diagram.state-initial", "diagram.state-reachable", "diagram.state-exit"):
        assert "business view" in " ".join(sections[cid].split()), cid
