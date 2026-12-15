"""`/diagram:import` of a file generated from a host: the marker names the host file and diagram, accepted changes are
written into the host row the fact lives in (`diagram_host_import`), names defined elsewhere are listed and not
written, export-only files are refused, a file without the marker is standalone, and `render_host` keeps a
`.drawio` holding edits never imported."""
from __future__ import annotations

import importlib.util
import json
import re
from datetime import date
from pathlib import Path

import pytest

import test_diagram_host as tp  # the process-model builder
import test_diagram_host_asis as ta
import test_diagram_host_concept as tc
import test_diagram_host_domain as td
from zavisha_core import diagram_host as dh
from zavisha_core import diagram_host_import as dhi
from zavisha_core.artifact import parse_artifact
from zavisha_core.diagram_import import diff_view
from zavisha_core.results import CheckStatus

REPO = Path(__file__).resolve().parents[1]
SCRIPT = REPO / "plugins" / "diagram" / "scripts" / "diagram.py"
TODAY = date(2026, 12, 14)
TEMPLATES = REPO / "plugins" / "diagram" / "templates" / "diagram"


@pytest.fixture(autouse=True)
def _no_pictures(monkeypatch):
    """No test starts a real draw.io or mermaid-cli found on this computer."""
    monkeypatch.setattr(dh, "_renderer", lambda root: None)


def _cli():
    spec = importlib.util.spec_from_file_location("diagram_cli_host", SCRIPT)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _index(root: Path) -> None:
    index = root / "knowledge" / "index.md"
    index.parent.mkdir(parents=True, exist_ok=True)
    index.write_text("# Knowledge index\n\n| File | Layer | What it holds | Owner |\n"
                     "|------|-------|---------------|-------|\n", encoding="utf-8")


def _concept(root: Path, **kw) -> Path:
    path = tc._concept(root, **kw)
    _index(root)
    assert not td._failed(dh.render_host(path, root))
    return path


def _domain(root: Path, states=td.STATES, relations=td.RELATION) -> Path:
    path = td._domain(root, states=states, relations=relations)
    _index(root)
    assert not td._failed(dh.render_host(path, root))
    return path


def _asis(root: Path, **kw) -> Path:
    path = ta._asis(root, **kw)
    _index(root)
    assert not td._failed(dh.render_host(path, root))
    return path


def _edit(path: Path, old: str, new: str) -> None:
    text = path.read_text(encoding="utf-8")
    assert old in text, old
    path.write_text(text.replace(old, new, 1), encoding="utf-8", newline="\n")


def _row(path: Path, needle: str) -> str:
    return next(line for line in path.read_text(encoding="utf-8").split("\n") if needle in line)


def _run(root: Path, capsys, *args: str) -> tuple[int, str]:
    code = _cli().main([*args, "--root", str(root)])
    return code, capsys.readouterr().out


# --- the marker --------------------------------------------------------------------------------------

def test_host_of_reads_both_markers(tmp_path):
    path = _concept(tmp_path)
    for name in ("shop.business.mmd", "shop.tech.drawio"):
        assert dhi.host_of(path.parent / name, tmp_path) == (path, "concept")
    plain = tmp_path / "plain.mmd"
    plain.write_text("flowchart LR\n  a --> b\n", encoding="utf-8")
    assert dhi.host_of(plain, tmp_path) is None


# --- renames -----------------------------------------------------------------------------------------

def test_rename_container_writes_row(tmp_path, capsys):
    path = _concept(tmp_path)
    mmd = path.parent / "shop.business.mmd"
    _edit(mmd, 'CNT-001["Web shop"]', 'CNT-001["Online shop"]')
    before = path.read_bytes()
    code, out = _run(tmp_path, capsys, "diff", str(mmd))
    assert code == 0 and path.read_bytes() == before  # diff writes nothing
    assert "containers" in out and "Online shop" in out
    code, out = _run(tmp_path, capsys, "import", str(mmd), "--apply", "--expect", "1")
    assert code == 0, out
    assert _row(path, "CNT-001 |").split("|")[2].strip() == "Online shop"
    assert "Java, Spring Boot" in _row(path, "CNT-001 |")  # the other cells stay
    # the import is recorded and the check draws the new name without asking to import again
    results = dh.render_host(path, tmp_path)
    assert not [r for r in results if r.check_id == "diagram.render-unimported"]
    assert '"Online shop"' in mmd.read_text(encoding="utf-8")


def test_rename_actor_in_drawio(tmp_path, capsys):
    path = _concept(tmp_path)
    drawio = path.parent / "shop.tech.drawio"
    _edit(drawio, 'label="Customer"', 'label="Shopper"')
    code, out = _run(tmp_path, capsys, "import", str(drawio), "--apply")
    assert code == 0, out
    assert "| Shopper |" in _row(path, "ACT-001 |")


def test_rename_state_all_rows(tmp_path, capsys):
    path = _domain(tmp_path)
    mmd = tmp_path / "knowledge" / "domain-diagrams" / "TERM-001.states.mmd"
    _edit(mmd, 'state "paid" as paid', 'state "paid in full" as paid')
    code, out = _run(tmp_path, capsys, "diff", str(mmd))
    assert code == 0
    assert out.count("states row") >= 2  # each row of the object is listed
    code, out = _run(tmp_path, capsys, "import", str(mmd), "--apply")
    assert code == 0, out
    text = path.read_text(encoding="utf-8")
    assert "| placed | payment arrives | paid in full | TERM-001 |" in text
    assert "| paid in full | the parcel leaves | shipped (final) | TERM-001 |" in text
    assert "| issued | the customer pays | settled (final) | TERM-002 |" in text  # another object untouched


def test_rename_final_state_keeps_final_marker(tmp_path, capsys):
    path = _domain(tmp_path)
    mmd = tmp_path / "knowledge" / "domain-diagrams" / "TERM-001.states.mmd"
    _edit(mmd, 'state "shipped" as shipped', 'state "delivered" as shipped')
    code, out = _run(tmp_path, capsys, "import", str(mmd), "--apply")
    assert code == 0, out
    assert "| paid | the parcel leaves | delivered (final) | TERM-001 |" in path.read_text(encoding="utf-8")


def test_rename_system_not_written(tmp_path, capsys):
    path = _asis(tmp_path, boundaries=ta.BOUNDARIES)
    mmd = path.parent / "as-is.business.mmd"
    _edit(mmd, 'SYS-001["Storefront"]', 'SYS-001["Web store"]')
    before = path.read_bytes()
    code, out = _run(tmp_path, capsys, "import", str(mmd), "--apply")
    assert path.read_bytes() == before
    assert "/architect:as-is-architecture" in out and "not written" in out
    assert code == 0  # nothing failed: the change is listed


def test_rename_own_system_and_store_written(tmp_path, capsys):
    path = _asis(tmp_path)
    mmd = path.parent / "as-is.tech.mmd"
    _edit(mmd, 'SYS-002["Payments gateway"]', 'SYS-002["Card gateway"]')
    _edit(mmd, 'SRC-001[("Orders DB")]', 'SRC-001[("Order store")]')
    code, out = _run(tmp_path, capsys, "import", str(mmd), "--apply", "--expect", "2")
    assert code == 0, out
    assert "| Card gateway |" in _row(path, "| SYS-002 |")
    assert "| Order store |" in _row(path, "| SRC-001 |")


def test_rename_glossary_term_not_written(tmp_path, capsys):
    path = _domain(tmp_path)
    mmd = tmp_path / "knowledge" / "domain-diagrams" / "domain-model.mmd"
    _edit(mmd, 'class TERM_003["Customer"]', 'class TERM_003["Buyer"]')
    before = path.read_bytes()
    code, out = _run(tmp_path, capsys, "import", str(mmd), "--apply")
    assert code == 0 and path.read_bytes() == before
    assert "/analyst:domain-glossary" in out


# --- new edges ---------------------------------------------------------------------------------------

def test_new_relation_becomes_edit_row(tmp_path, capsys):
    path = _concept(tmp_path)
    mmd = path.parent / "shop.business.mmd"
    _edit(mmd, '  CNT-001 -->|"Takes payment"| ACT-002\n',
          '  CNT-001 -->|"Takes payment"| ACT-002\n  ACT-002 -->|"Confirms payment"| CNT-001\n')
    code, out = _run(tmp_path, capsys, "import", str(mmd), "--apply", "--by", "architect")
    assert code == 0, out
    row = _row(path, "Confirms payment")
    assert [c.strip() for c in row.split("|")[1:-1]] == ["ACT-002", "CNT-001", "Confirms payment", "", "", "",
                                                          "EDIT-001"]
    edits = (tmp_path / "knowledge" / "diagrams" / "edits.md").read_text(encoding="utf-8")
    assert re.search(r"\| EDIT-001 \| 2\d{3}-\d\d-\d\d \| knowledge/architecture/concepts/shop\.business\.mmd \| "
                     r"[^|]*Confirms payment[^|]* \| architect \|", edits)
    assert "diagrams/edits.md" in (tmp_path / "knowledge" / "index.md").read_text(encoding="utf-8")


def test_new_domain_relation_and_transition(tmp_path, capsys):
    path = _domain(tmp_path)
    model = tmp_path / "knowledge" / "domain-diagrams" / "domain-model.mmd"
    _edit(model, "  TERM_003 --> TERM_001 : places\n",
          "  TERM_003 --> TERM_001 : places\n  TERM_001 --> TERM_003 : belongs to\n")
    code, out = _run(tmp_path, capsys, "import", str(model), "--apply")
    assert code == 0, out
    assert [c.strip() for c in _row(path, "belongs to").split("|")[1:-1]] == ["TERM-001", "belongs to", "TERM-003",
                                                                             "", "EDIT-001"]
    states = tmp_path / "knowledge" / "domain-diagrams" / "TERM-001.states.mmd"
    _edit(states, "  paid --> shipped : the parcel leaves\n",
          "  paid --> shipped : the parcel leaves\n  paid --> refunded : the customer returns it\n")
    code, out = _run(tmp_path, capsys, "import", str(states), "--apply")
    assert code == 0, out
    row = [c.strip() for c in _row(path, "the customer returns it").split("|")[1:-1]]
    assert row == ["paid", "the customer returns it", "refunded", "TERM-001", "", "EDIT-002"]


def test_new_integration_gets_an_id_and_its_data_flow(tmp_path, capsys):
    path = _asis(tmp_path)
    mmd = path.parent / "as-is.tech.mmd"
    _edit(mmd, '  SYS-001 -->|"Orders and customer addresses"| SRC-001\n',
          '  SYS-001 -->|"Orders and customer addresses"| SRC-001\n'
          '  SYS-002 -->|"Refunds · refund id (none)"| SYS-001\n')
    code, out = _run(tmp_path, capsys, "import", str(mmd), "--apply")
    assert code == 0, out
    assert [c.strip() for c in _row(path, "| Refunds |").split("|")[1:-1]] == ["IF-002", "Refunds", "SYS-002",
                                                                              "SYS-001", "", "EDIT-001"]
    assert [c.strip() for c in _row(path, "| refund id |").split("|")[1:-1]] == ["IF-002", "refund id", "none",
                                                                                "EDIT-001"]


def test_removed_relation_is_listed_and_not_written(tmp_path, capsys):
    path = _concept(tmp_path)
    mmd = path.parent / "shop.business.mmd"
    _edit(mmd, '  CNT-001 -->|"Writes orders"| CNT-002\n', "")  # a removed relation
    before = path.read_bytes()
    code, out = _run(tmp_path, capsys, "diff", str(mmd))
    assert "0 change(s) to write" in out and "not written" in out
    code, out = _run(tmp_path, capsys, "import", str(mmd), "--apply", "--expect", "0")
    assert code == 0 and path.read_bytes() == before
    assert "make them in the tables" in out


def test_new_container_and_actor_become_rows(tmp_path, capsys):
    path = _concept(tmp_path)
    mmd = path.parent / "shop.business.mmd"
    _edit(mmd, '  ACT-002[["Payment provider"]]\n', '  ACT-002[["Payment provider"]]\n  cache["Cache"]\n'
          '  ops(["Operator"])\n  ops -->|"Watches"| cache\n')
    code, out = _run(tmp_path, capsys, "import", str(mmd), "--apply", "--expect", "3")
    assert code == 0, out
    assert [c.strip() for c in _row(path, "| Cache |").split("|")[1:-1]] == ["CNT-003", "Cache", "TBD", "TBD", "TBD",
                                                                            "EDIT-001"]
    assert [c.strip() for c in _row(path, "| Operator |").split("|")[1:-1]] == ["ACT-003", "person", "Operator",
                                                                               "EDIT-002"]
    assert [c.strip() for c in _row(path, "| Watches |").split("|")[1:-1]][:3] == ["ACT-003", "CNT-003", "Watches"]
    assert not td._failed(dh.render_host(path, tmp_path))


def test_new_data_store_becomes_a_row_and_a_new_system_is_listed(tmp_path, capsys):
    path = _asis(tmp_path)
    mmd = path.parent / "as-is.tech.mmd"
    _edit(mmd, '  SRC-001[("Orders DB")]\n', '  SRC-001[("Orders DB")]\n  logs[("Log store")]\n  crm["CRM"]\n')
    code, out = _run(tmp_path, capsys, "import", str(mmd), "--apply")
    assert code == 0, out
    assert [c.strip() for c in _row(path, "| Log store |").split("|")[1:-1]] == ["SRC-002", "Log store", "TBD", "TBD",
                                                                                "EDIT-001"]
    assert "CRM" not in path.read_text(encoding="utf-8") and "/architect:as-is-architecture" in out


def test_listed_changes_keep_the_drawio_protected(tmp_path, capsys):
    path = _concept(tmp_path)
    drawio = path.parent / "shop.tech.drawio"
    text = drawio.read_text(encoding="utf-8")
    edge = re.search(r'\n\s*<object id="e-\d+" label="Writes orders[^"]*"[^>]*>.*?</object>', text, re.DOTALL)
    drawio.write_text(text.replace(edge.group(0), ""), encoding="utf-8")  # a relation removed in draw.io
    code, out = _run(tmp_path, capsys, "import", str(drawio), "--apply")
    assert code == 0 and "not written" in out
    assert not (tmp_path / ".zavisha" / "diagrams-imported.json").exists()  # not recorded
    edited = drawio.read_bytes()
    results = dh.render_host(path, tmp_path)
    assert [r.check_id for r in results if r.check_id == "diagram.render-unimported"] and drawio.read_bytes() == edited
    # the table made to match: render accepts the file
    path.write_text("\n".join(line for line in path.read_text(encoding="utf-8").split("\n")
                              if "| Writes orders |" not in line), encoding="utf-8", newline="\n")
    results = dh.render_host(path, tmp_path)
    assert not [r for r in results if r.check_id == "diagram.render-unimported"], results


def test_template_rows_dropped_but_real_rows_mentioning_example_kept(tmp_path, capsys):
    rows = ["| TERM-003 | places | TERM-001 | 1 : 0..* | SRC-001 |",
            "| TERM-001 | is an Example: of | TERM-002 | | SRC-001 |"]
    path = _domain(tmp_path, relations=rows)
    text = path.read_text(encoding="utf-8")
    marker = "<!-- section: relations -->"
    head, rest = text.split(marker, 1)
    table_end = rest.index("| TERM-001 | is an Example: of")
    path.write_text(head + marker + rest[:table_end] + "| TERM-001 | Example: replaces | TERM-001 | | ASSUMPTION |\n"
                    + rest[table_end:], encoding="utf-8", newline="\n")
    assert not td._failed(dh.render_host(path, tmp_path))
    model = tmp_path / "knowledge" / "domain-diagrams" / "domain-model.mmd"
    _edit(model, "  TERM_003 --> TERM_001 : places\n",
          "  TERM_003 --> TERM_001 : places\n  TERM_002 --> TERM_003 : bills\n")
    code, out = _run(tmp_path, capsys, "import", str(model), "--apply")
    assert code == 0, out
    text = path.read_text(encoding="utf-8")
    assert "Example: replaces" not in text and "| TERM-001 | is an Example: of | TERM-002 |" in text
    assert "| TERM-002 | bills | TERM-003 |" in text


def test_expect_mismatch_writes_nothing(tmp_path, capsys):
    path = _concept(tmp_path)
    mmd = path.parent / "shop.business.mmd"
    _edit(mmd, 'CNT-001["Web shop"]', 'CNT-001["Online shop"]')
    before = path.read_bytes()
    code, out = _run(tmp_path, capsys, "import", str(mmd), "--apply", "--expect", "3")
    assert code == 1 and path.read_bytes() == before


# --- refused files -----------------------------------------------------------------------------------

def test_proc_refused(tmp_path, capsys):
    model = tp._model(tmp_path)
    assert not td._failed(dh.render_host(model, tmp_path))
    mmd, drawio = tp._files(model)
    for f in (mmd, drawio):
        before = model.read_bytes()
        code, out = _run(tmp_path, capsys, "import", str(f), "--apply")
        assert code == 1 and "flow table" in out, out
        assert model.read_bytes() == before


def test_proc_drawio_without_marker_refused_by_location(tmp_path, capsys):
    """A `PROC-NNN.drawio` whose every marker is lost (draw.io rebuilt it) is still found by its place and name
    next to `PROC-NNN-model.md`, and still refused: the flow table is its source."""
    model = tp._model(tmp_path)
    assert not td._failed(dh.render_host(model, tmp_path))
    _, drawio = tp._files(model)
    text = re.sub(r' zavisha-host="[^"]*"', "", drawio.read_text(encoding="utf-8"))  # the <mxfile> marker
    drawio.write_text(re.sub(r'<diagram id="zavisha-host:[^"]*"', '<diagram id="page-1"', text),  # the page one
                      encoding="utf-8")
    assert "zavisha-host" not in drawio.read_text(encoding="utf-8")
    assert dhi.file_marker(drawio, tmp_path) is None
    assert dhi.host_of(drawio, tmp_path) == (model, "process")
    before = model.read_bytes()
    code, out = _run(tmp_path, capsys, "import", str(drawio), "--apply")
    assert code == 1 and "flow table" in out, out
    assert model.read_bytes() == before


def test_interface_sequence_refused(tmp_path, capsys):
    f = tmp_path / "knowledge" / "architecture" / "interfaces" / "pay.business.mmd"
    f.parent.mkdir(parents=True)
    f.write_text("%% zavisha-host: knowledge/architecture/interfaces/pay.md#interface\nsequenceDiagram\n",
                 encoding="utf-8")
    code, out = _run(tmp_path, capsys, "diff", str(f))
    assert code == 1 and "sequence" in out and "flow table" in out


def test_generated_texts_of_host_files(tmp_path):
    model = tp._model(tmp_path)
    dh.render_host(model, tmp_path)
    mmd, drawio = tp._files(model)
    for f in (mmd, drawio):
        text = f.read_text(encoding="utf-8")
        assert "diagram.py" not in text and "/diagram:import" not in text
    concept = _concept(tmp_path)
    text = (concept.parent / "shop.tech.drawio").read_text(encoding="utf-8")
    assert "diagram.py" not in text and "/diagram:import" in text  # importable: the page says how
    assert "diagram.py" not in (concept.parent / "shop.tech.mmd").read_text(encoding="utf-8")


# --- no marker ---------------------------------------------------------------------------------------

def _strip_mxfile_marker(drawio: Path) -> None:
    drawio.write_text(re.sub(r' zavisha-host="[^"]*"', "", drawio.read_text(encoding="utf-8"), count=1),
                      encoding="utf-8")


def test_lost_mxfile_marker_host_found_by_location(tmp_path, capsys):
    path = _asis(tmp_path)
    drawio = path.parent / "as-is.business.drawio"
    _strip_mxfile_marker(drawio)
    text = drawio.read_text(encoding="utf-8")
    drawio.write_text(re.sub(r'<diagram id="[^"]*"', "<diagram", text).replace('label="Payments gateway"',
                                                                               'label="Card gateway"'),
                      encoding="utf-8")
    assert dhi.file_marker(drawio, tmp_path) is None
    assert dhi.host_of(drawio, tmp_path) == (path, "as-is")
    code, out = _run(tmp_path, capsys, "import", str(drawio), "--apply")
    assert code == 0, out
    assert "marker missing; host found by its location" in out
    assert "| Card gateway |" in _row(path, "| SYS-002 |")


def test_page_marker_alone_names_the_host(tmp_path, capsys):
    path = _domain(tmp_path)
    drawio = tmp_path / "knowledge" / "domain-diagrams" / "TERM-001.states.drawio"
    _strip_mxfile_marker(drawio)
    assert dhi.file_marker(drawio, tmp_path) == (path, "states-TERM-001")
    assert [r.status for r in dh.section_current(parse_artifact(path), tmp_path)] == [CheckStatus.PASSED]
    code, out = _run(tmp_path, capsys, "diff", str(drawio))
    assert code == 0 and "layout only" in out and "marker missing" not in out


def test_page_marker_stays_on_the_diagram_page_when_render_keeps_a_page_before_it(tmp_path):
    """render keeps the user's other pages in their places (release 1.9.4); the page marker goes on the diagram's own
    page, never on a kept page in front of it, so a file whose `<mxfile>` lost its marker is still found."""
    path = _domain(tmp_path)
    drawio = tmp_path / "knowledge" / "domain-diagrams" / "TERM-001.states.drawio"
    notes = ('<diagram name="Notes"><mxGraphModel><root><mxCell id="0"/><mxCell id="1" parent="0"/></root>'
             '</mxGraphModel></diagram>')
    text = drawio.read_text(encoding="utf-8")
    first = text.index("<diagram ")
    drawio.write_text(text[:first] + notes + text[first:], encoding="utf-8", newline="\n")
    assert not td._failed(dh.render_host(path, tmp_path))
    text = drawio.read_text(encoding="utf-8")
    assert '<diagram name="Notes">' in text  # kept, in front, and not marked
    assert text.index('<diagram name="Notes">') < text.index('<diagram id="zavisha-host:')
    _strip_mxfile_marker(drawio)
    assert dhi.file_marker(drawio, tmp_path) == (path, "states-TERM-001")
    assert [r.status for r in dh.section_current(parse_artifact(path), tmp_path)] == [CheckStatus.PASSED]


def test_missing_marker_outside_host_locations_is_standalone(tmp_path, capsys):
    _domain(tmp_path)
    model = tmp_path / "knowledge" / "domain-diagrams" / "domain-model.mmd"
    elsewhere = tmp_path / "knowledge" / "pictures" / "model.mmd"
    elsewhere.parent.mkdir(parents=True)
    elsewhere.write_text(model.read_text(encoding="utf-8").split("\n", 1)[1], encoding="utf-8")
    assert dhi.host_of(elsewhere, tmp_path) is None
    code, out = _run(tmp_path, capsys, "diff", str(elsewhere))
    assert code == 2 and "zavisha-host" in out and "standalone" in out
    # a standalone diagram's own view files are never taken for a host
    standalone = tmp_path / "knowledge" / "diagrams" / "flow.md"
    standalone.parent.mkdir(parents=True)
    standalone.write_text("---\nartifact: diagram\ndiagram_type: data-flow\n---\n", encoding="utf-8")
    view = standalone.parent / "flow.business.mmd"
    view.write_text("flowchart LR\n  a --> b\n", encoding="utf-8")
    assert dhi.host_of(view, tmp_path) is None


def test_marker_outside_the_project_is_ignored(tmp_path):
    f = tmp_path / "p" / "x.mmd"
    f.parent.mkdir(parents=True)
    f.write_text("%% zavisha-host: ../outside.md#concept\nflowchart LR\n", encoding="utf-8")
    assert dhi.host_of(f, tmp_path / "p") is None


# --- ids that are not the host's (Review Focus 3) and the implicit initial -----------------------------

STATES_WITH_SPACES = [
    "| - | | placed | TERM-001 | | SRC-001 |",  # a first transition with no event: Mermaid `[*] --> placed`
    "| placed | the van leaves | in transit | TERM-001 | | SRC-001 |",
    "| in transit | the parcel arrives | delivered (final) | TERM-001 | | SRC-001 |",
]


def test_round_trip_derived_ids(tmp_path, capsys):
    path = _domain(tmp_path, states=STATES_WITH_SPACES)
    folder = tmp_path / "knowledge" / "domain-diagrams"
    assert "[*] --> placed\n" in (folder / "TERM-001.states.mmd").read_text(encoding="utf-8")
    before = path.read_bytes()
    for name in ("TERM-001.states.mmd", "TERM-001.states.drawio", "domain-model.mmd", "domain-model.drawio"):
        code, out = _run(tmp_path, capsys, "diff", str(folder / name))
        assert code == 0 and "layout only" in out, (name, out)  # untouched: no difference, the dot is no state
        code, out = _run(tmp_path, capsys, "import", str(folder / name), "--apply")
        assert code == 0 and path.read_bytes() == before, out
    drawio = folder / "TERM-001.states.drawio"
    _edit(drawio, 'label="in transit"', 'label="on the road"')
    code, out = _run(tmp_path, capsys, "import", str(drawio), "--apply", "--expect", "1")
    assert code == 0, out
    text = path.read_text(encoding="utf-8")
    assert "| placed | the van leaves | on the road | TERM-001 |" in text
    assert "| on the road | the parcel arrives | delivered (final) | TERM-001 |" in text
    assert not td._failed(dh.render_host(path, tmp_path))
    assert 'state "on the road" as on_the_road' in (folder / "TERM-001.states.mmd").read_text(encoding="utf-8")


def test_edge_from_the_initial_dot_maps_back_to_a_dash_row(tmp_path, capsys):
    path = _domain(tmp_path, states=STATES_WITH_SPACES)
    mmd = tmp_path / "knowledge" / "domain-diagrams" / "TERM-001.states.mmd"
    _edit(mmd, "  [*] --> placed\n",
          "  [*] --> placed : the customer orders\n  [*] --> in_transit : a courier pickup\n")
    code, out = _run(tmp_path, capsys, "import", str(mmd), "--apply")
    assert code == 0, out
    text = path.read_text(encoding="utf-8")
    assert "| - | the customer orders | placed | TERM-001 |" in text
    assert re.search(r"\| - \| a courier pickup \| in transit \| TERM-001 \| +\| EDIT-001 \|", text)


def test_new_edge_from_the_drawio_dot_is_a_dash_row(tmp_path, capsys):
    path = _domain(tmp_path)
    drawio = tmp_path / "knowledge" / "domain-diagrams" / "TERM-001.states.drawio"
    _edit(drawio, "      </root>", '        <mxCell id="new-1" value="a reorder" edge="1" parent="1" '
          'source="n-initial" target="n-paid"><mxGeometry relative="1" as="geometry" /></mxCell>\n      </root>')
    code, out = _run(tmp_path, capsys, "import", str(drawio), "--apply", "--expect", "1")
    assert code == 0, out
    assert re.search(r"\| - \| a reorder \| paid \| TERM-001 \| +\| EDIT-001 \|", path.read_text(encoding="utf-8"))


def test_initial_forms_read_alike():
    mermaid = "stateDiagram-v2\n  state \"a\" as a\n  state \"b\" as b\n  [*] --> a\n  a --> b : go\n"
    dotted = dhi.read_host_view(mermaid, ".mmd", "state-machine")
    assert sorted((e.zid, e.src, e.dst, e.label) for e in dotted.edges) == [("[*]->a", "[*]", "a", ""),
                                                                            ("a->b", "a", "b", "go")]
    assert {n.zid for n in dotted.nodes} == {"a", "b"}


# --- render keeps a .drawio with edits never imported --------------------------------------------------

@pytest.mark.parametrize("mode,status", [(None, CheckStatus.UNVERIFIED), ("required", CheckStatus.FAILED)])
def test_render_host_refuses_unimported_drawio(tmp_path, capsys, mode, status):
    td._config(tmp_path, mode)
    path = _concept(tmp_path)
    drawio = path.parent / "shop.tech.drawio"
    _edit(drawio, 'label="Customer"', 'label="Shopper"')
    edited = drawio.read_bytes()
    results = dh.render_host(path, tmp_path)
    refused = [r for r in results if r.check_id == "diagram.render-unimported"]
    assert [r.status for r in refused] == [status] and "/diagram:import" in refused[0].message
    assert drawio.read_bytes() == edited
    code, out = _run(tmp_path, capsys, "import", str(drawio), "--apply")
    assert code == 0, out
    record = json.loads((tmp_path / ".zavisha" / "diagrams-imported.json").read_text(encoding="utf-8"))
    assert "knowledge/architecture/concepts/shop.tech.drawio" in record
    results = dh.render_host(path, tmp_path)
    assert not [r for r in results if r.check_id == "diagram.render-unimported"]
    assert 'label="Shopper"' in drawio.read_text(encoding="utf-8")


def test_render_host_accepts_untouched_drawio_after_table_change(tmp_path):
    path = _domain(tmp_path, states=STATES_WITH_SPACES)
    text = path.read_text(encoding="utf-8").replace("| the van leaves |", "| the lorry leaves |")
    path.write_text(text, encoding="utf-8", newline="\n")
    results = dh.render_host(path, tmp_path)
    assert not [r for r in results if r.check_id == "diagram.render-unimported"], results


def test_process_drawio_is_export_only(tmp_path):
    model = tp._model(tmp_path)
    dh.render_host(model, tmp_path)
    _, drawio = tp._files(model)
    _edit(drawio, 'label="Review"', 'label="Check"')
    results = dh.render_host(model, tmp_path)
    assert not [r for r in results if r.check_id == "diagram.render-unimported"]
    assert 'label="Review"' in drawio.read_text(encoding="utf-8")


def test_apply_host_difference_in_core(tmp_path):
    path = _concept(tmp_path)
    mmd = path.parent / "shop.business.mmd"
    _edit(mmd, 'CNT-002[("Orders DB")]', 'CNT-002[("Order store")]')
    art = parse_artifact(path)
    hd = next(h for h in dh.adapter_for(art).diagrams(art, tmp_path) if h.key == "concept")
    diff = diff_view(hd.diagram, "business", dhi.read_host_view(mmd.read_text(encoding="utf-8"), ".mmd",
                                                                hd.diagram.type))
    results = dhi.apply_host_difference(path, "concept", tmp_path, diff, "x.mmd", "user", TODAY, TEMPLATES)
    assert results[-1].status is CheckStatus.PASSED, results
    assert "| Order store |" in _row(path, "CNT-002 |")
    edits = (tmp_path / "knowledge" / "diagrams" / "edits.md").read_text(encoding="utf-8")
    assert re.search(r"\| EDIT-001 \| 2026-12-14 \| x\.mmd \| .*Order store.* \| user \|", edits)  # a rename is recorded


def test_apply_host_difference_without_a_register_or_template_writes_nothing(tmp_path):
    path = _concept(tmp_path)
    mmd = path.parent / "shop.business.mmd"
    _edit(mmd, 'CNT-002[("Orders DB")]', 'CNT-002[("Order store")]')
    before = path.read_bytes()
    art = parse_artifact(path)
    hd = next(h for h in dh.adapter_for(art).diagrams(art, tmp_path) if h.key == "concept")
    diff = diff_view(hd.diagram, "business", dhi.read_host_view(mmd.read_text(encoding="utf-8"), ".mmd",
                                                                hd.diagram.type))
    results = dhi.apply_host_difference(path, "concept", tmp_path, diff, "x.mmd", "user", TODAY)
    assert results[-1].status is CheckStatus.FAILED and "edits.md" in results[-1].message
    assert path.read_bytes() == before


def test_relabel_integration_writes_its_data_flow_row(tmp_path, capsys):
    path = _asis(tmp_path)
    mmd = path.parent / "as-is.tech.mmd"
    _edit(mmd, "Card payment \u00b7 card token (pseudonymised)",
          "Card charge \u00b7 card token and amount (pseudonymised)")
    code, out = _run(tmp_path, capsys, "import", str(mmd), "--apply", "--expect", "1")
    assert code == 0, out
    assert "| Card charge |" in _row(path, "| IF-001 | Card")
    assert "| card token and amount | pseudonymised |" in _row(path, "| IF-001 | card")


def test_approved_host_becomes_a_draft(tmp_path, capsys):
    path = _concept(tmp_path)
    text = path.read_text(encoding="utf-8")
    text = re.sub(r"(?m)^status: .*$", "status: approved", text, count=1)
    path.write_text(re.sub(r'(?m)^version: .*$', 'version: "1.0"', text, count=1), encoding="utf-8", newline="\n")
    mmd = path.parent / "shop.business.mmd"
    _edit(mmd, 'CNT-001["Web shop"]', 'CNT-001["Online shop"]')
    code, out = _run(tmp_path, capsys, "diff", str(mmd))
    assert "approved" in out
    code, out = _run(tmp_path, capsys, "import", str(mmd), "--apply")
    assert code == 0 and "new draft version 1.1" in out, out
    text = path.read_text(encoding="utf-8")
    assert re.search(r"(?m)^status: draft$", text) and re.search(r'(?m)^version: "1.1"$', text)


def test_listed_changes_name_the_imported_file(tmp_path, capsys):
    path = _concept(tmp_path)
    mmd = path.parent / "shop.business.mmd"
    _edit(mmd, '  CNT-001 -->|"Writes orders"| CNT-002\n', "")  # a removed relation, listed
    code, out = _run(tmp_path, capsys, "import", str(mmd), "--apply")
    assert code == 0 and "shop.business.mmd" in out and ".drawio" not in out, out
    drawio = path.parent / "shop.tech.drawio"
    text = drawio.read_text(encoding="utf-8")
    edge = re.search(r'\n\s*<object id="e-\d+" label="Writes orders[^"]*"[^>]*>.*?</object>', text, re.DOTALL)
    drawio.write_text(text.replace(edge.group(0), ""), encoding="utf-8")
    code, out = _run(tmp_path, capsys, "import", str(drawio), "--apply")
    assert code == 0 and "delete shop.tech.drawio" in out, out


def test_new_relation_source_is_a_warning_and_redraws(tmp_path, capsys, monkeypatch):
    """Final review I1. A new concept relation written by an import carries `Source: EDIT-NNN`: `arch.source` is a
    warning (replace it with a source before approval), never FAILED, so `architect_check.py` still redraws."""
    monkeypatch.setattr(dh, "_renderer", lambda root: None)
    path = _concept(tmp_path)
    for folder in ("shop", "db"):
        (tmp_path / "src" / folder).mkdir(parents=True, exist_ok=True)
    spec = importlib.util.spec_from_file_location("architect_check_i1",
                                                  REPO / "plugins" / "architect" / "scripts" / "architect_check.py")
    architect = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(architect)
    assert not [r for r in architect.run(tmp_path, [path]) if r.status is CheckStatus.FAILED]
    mmd = path.parent / "shop.business.mmd"
    _edit(mmd, '  CNT-001 -->|"Takes payment"| ACT-002\n',
          '  CNT-001 -->|"Takes payment"| ACT-002\n  ACT-002 -->|"Confirms payment"| CNT-001\n')
    code, out = _run(tmp_path, capsys, "import", str(mmd), "--apply", "--by", "architect")
    assert code == 0, out
    assert "EDIT-001" in _row(path, "Confirms payment")
    results = architect.run(tmp_path, [path])
    assert not [r for r in results if r.status is CheckStatus.FAILED], [r for r in results
                                                                       if r.status is CheckStatus.FAILED]
    source = [r for r in results if r.check_id == "arch.source"]
    assert [r.status for r in source] == [CheckStatus.UNVERIFIED]
    assert "EDIT-001" in source[0].message and "ASSUMPTION" in source[0].message
    current = [r for r in results if r.check_id == dh.SECTION_CHECK]
    assert [r.status for r in current] == [CheckStatus.PASSED], current
    assert "Confirms payment" in (path.parent / "shop.tech.mmd").read_text(encoding="utf-8")


def test_shape_redrawn_as_another_kind_keeps_the_drawio_protected(tmp_path, capsys):
    """1.10.0's shape-as-kind in a host file: a container redrawn as a cylinder is a `change kind` line, listed and
    not written (the host's Kind lives in its own table); render refuses to overwrite the file and the check reports
    it stale, as for a standalone diagram."""
    path = _concept(tmp_path)
    drawio = path.parent / "shop.tech.drawio"
    _edit(drawio, '<mxCell style="rounded=1;whiteSpace=wrap;html=1;"',
          '<mxCell style="shape=cylinder3;whiteSpace=wrap;html=1;"')
    code, out = _run(tmp_path, capsys, "import", str(drawio), "--apply")
    assert code == 0 and "change kind node CNT-001: container → database" in out and "not written" in out
    assert not (tmp_path / ".zavisha" / "diagrams-imported.json").exists()
    edited = drawio.read_bytes()
    results = dh.render_host(path, tmp_path)
    assert [r for r in results if r.check_id == "diagram.render-unimported"] and drawio.read_bytes() == edited
    [stale] = [r for r in dh.section_current(parse_artifact(path), tmp_path)]
    assert stale.status is CheckStatus.UNVERIFIED and "shop.tech.drawio" in stale.message


def test_rename_keeps_the_cell_emphasis(tmp_path, capsys):
    """A name cell written in bold (`**Web shop**`) keeps its emphasis when the rename is written, and the diff
    shows the cell as it stands."""
    containers = [tc.CONTAINERS[0].replace("| Web shop |", "| **Web shop** |"), tc.CONTAINERS[1]]
    path = _concept(tmp_path, containers=containers)
    mmd = path.parent / "shop.business.mmd"
    _edit(mmd, 'CNT-001["Web shop"]', 'CNT-001["Online shop"]')
    code, out = _run(tmp_path, capsys, "diff", str(mmd))
    assert code == 0 and '"**Web shop**" → "**Online shop**"' in out
    code, out = _run(tmp_path, capsys, "import", str(mmd), "--apply", "--expect", "1")
    assert code == 0, out
    assert _row(path, "CNT-001 |").split("|")[2].strip() == "**Online shop**"


def test_rename_state_keeps_the_cell_emphasis(tmp_path, capsys):
    states = [td.STATES[0], td.STATES[1].replace("| paid |", "| *paid* |"),
              td.STATES[2].replace("| paid |", "| *paid* |").replace("| shipped (final) |", "| **shipped** (final) |"),
              *td.STATES[3:]]
    path = _domain(tmp_path, states=states)
    mmd = tmp_path / "knowledge" / "domain-diagrams" / "TERM-001.states.mmd"
    _edit(mmd, 'state "paid" as paid', 'state "paid in full" as paid')
    _edit(mmd, 'state "shipped" as shipped', 'state "delivered" as shipped')
    code, out = _run(tmp_path, capsys, "import", str(mmd), "--apply")
    assert code == 0, out
    text = path.read_text(encoding="utf-8")
    assert "| placed | payment arrives | *paid in full* | TERM-001 |" in text
    assert "| *paid in full* | the parcel leaves | **delivered** (final) | TERM-001 |" in text
