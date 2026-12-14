"""The import modules after the split of `diagram_import` (release 1.9.2): the facade, the schema fallback and the
wrappers through which `diagram_types` reaches the readers."""
import pytest

from zavisha_core import (diagram_apply, diagram_diff, diagram_import, diagram_import_record, diagram_read_drawio,
                          diagram_read_mermaid, diagram_rows, diagram_table_write, diagram_view)
from zavisha_core.diagram_import import read_class_mermaid, read_mermaid, read_state_mermaid
from zavisha_core.diagram_model import Edge
from zavisha_core.diagram_types import DEFAULT_TYPE, SCHEMAS, schema_for
from zavisha_core.diagram_view import numbered_keys

HOMES = (diagram_apply, diagram_diff, diagram_import_record, diagram_read_drawio, diagram_read_mermaid, diagram_rows,
         diagram_table_write, diagram_view)


def test_facade_names_are_the_objects_of_their_modules():
    assert sorted(diagram_import.__all__) == sorted(set(diagram_import.__all__))
    for name in diagram_import.__all__:
        obj = getattr(diagram_import, name)
        assert any(getattr(m, name, None) is obj for m in HOMES), name


def test_import_modules_never_load_the_drawio_writer():
    import ast
    from pathlib import Path
    for module in (*HOMES, diagram_import):
        tree = ast.parse(Path(module.__file__).read_text(encoding="utf-8"))
        names = {n.module for n in ast.walk(tree) if isinstance(n, ast.ImportFrom)}
        assert "diagram_drawio" not in names, module.__name__


@pytest.mark.parametrize("name", sorted(SCHEMAS))
def test_schema_for_known_types(name):
    assert schema_for(name) is SCHEMAS[name]


@pytest.mark.parametrize("unknown", ["", "flowchart", "Data-Flow"])
def test_schema_for_unknown_type_falls_back(unknown):
    assert schema_for(unknown) is SCHEMAS[DEFAULT_TYPE] is SCHEMAS["data-flow"]
    assert schema_for(unknown, "sequence") is SCHEMAS["sequence"]


def test_numbered_keys_count_parallel_edges():
    assert numbered_keys([("a", "b"), ("a", "b"), ("b", "a"), ("a", "b")]) == ["a->b", "a->b#2", "b->a", "a->b#3"]
    assert numbered_keys([]) == []


FLOW = 'flowchart LR\n  a["A"] -->|"go"| b["B"]\n'
STATE = 'stateDiagram-v2\n  [*] --> a\n  a --> b : go\n  b --> [*]\n'
CLASS = 'classDiagram\n  class a["A"]\n  a "1" --> "0..*" b : has\n'


def test_type_wrappers_reach_the_readers():
    """The `read_mermaid` of each importable type is the reader of its own syntax (loaded when first called)."""
    for name in ("data-flow", "context", "c4-container"):
        assert SCHEMAS[name].read_mermaid(FLOW) == read_mermaid(FLOW)
    assert SCHEMAS["state-machine"].read_mermaid(STATE) == read_state_mermaid(STATE)
    assert SCHEMAS["domain-model"].read_mermaid(CLASS) == read_class_mermaid(CLASS)
    assert SCHEMAS["sequence"].read_mermaid is None


def test_type_wrappers_parse_labels():
    old = Edge("", "", "", "", "", "", "", 0)
    assert SCHEMAS["data-flow"].parse_label("orders · order (personal)", "tech", False, old) == {
        "label": "orders", "data": "order", "personal": "personal"}
    assert SCHEMAS["context"].parse_label("orders: order", "business", True, old) == {
        "label": "orders", "data": "order", "personal": None}
