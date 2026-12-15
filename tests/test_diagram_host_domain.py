"""diagram_host: the `domain` adapter of `knowledge/domain.md` (state machines per object, one domain model) and the
generated-section path of the shared core (replace, append, several blocks in one section, `No data yet.`, CRLF)."""
from __future__ import annotations

import re
import shutil
import xml.etree.ElementTree as ET
from pathlib import Path

import pytest

from zavisha_core import diagram_host as dh
from zavisha_core.artifact import parse_artifact
from zavisha_core.diagram_import import read_drawio, read_state_mermaid
from zavisha_core.diagram_model import INITIAL
from zavisha_core.knowledge_checks import check_dead_refs, check_duplicate_terms, check_unique_ids
from zavisha_core.results import CheckResult, CheckStatus

REPO = Path(__file__).resolve().parents[1]
TEMPLATE = REPO / "plugins" / "zavisha" / "templates" / "knowledge" / "domain.md"
COPIES = [REPO / "plugins" / p / "templates" / "knowledge" / "domain.md" for p in ("zavisha", "analyst", "architect")]
NEW_SECTIONS = ("relations", "state-diagrams", "domain-model-diagram")

GLOSSARY = [
    "| TERM-001 | Order | A confirmed purchase by one customer | SRC-001 |",
    "| TERM-002 | Invoice | A bill for one order | SRC-001 |",
    "| TERM-003 | Customer | A person who buys | SRC-001 |",
    "| TERM-004 | Product | A thing for sale | SRC-001 |",
    "| TERM-005 | Warehouse | A place stock is kept | SRC-001 |",
]
STATES = [
    "| - | the customer places the order | placed | TERM-001 | | SRC-001 |",
    "| placed | payment arrives | paid | TERM-001 | RULE-001 | SRC-001 |",
    "| paid | the parcel leaves | shipped (final) | TERM-001 | | SRC-001 |",
    "| - | the invoice is issued | issued | TERM-002 | | SRC-001 |",
    "| issued | the customer pays | settled (final) | TERM-002 | | SRC-001 |",
]
RELATION = ["| TERM-003 | places | TERM-001 | 1 : 0..* | SRC-001 |"]


@pytest.fixture(autouse=True)
def _no_pictures(monkeypatch):
    """No test starts a real draw.io or mermaid-cli found on this computer."""
    monkeypatch.setattr(dh, "_renderer", lambda root: None)


def _config(root: Path, sections: str | None) -> None:
    cfg = root / ".zavisha" / "config.yml"
    cfg.parent.mkdir(parents=True, exist_ok=True)
    body = "language: en\n"
    if sections is not None:
        body += f'diagrams:\n  sections: "{sections}"\n'
    cfg.write_text(body, encoding="utf-8")


def _section_rows(text: str, section: str, rows: list[str]) -> str:
    """`text` with the placeholder row of `section`'s table replaced by `rows`."""
    lines = text.split("\n")
    start = next(i for i, line in enumerate(lines) if f"<!-- section: {section} -->" in line)
    i = next(n for n in range(start, len(lines)) if lines[n].startswith("| ") and "Example:" in lines[n])
    lines[i:i + 1] = rows
    return "\n".join(lines)


def _domain(root: Path, glossary=GLOSSARY, states=None, relations=None, text: str | None = None) -> Path:
    path = root / "knowledge" / "domain.md"
    path.parent.mkdir(parents=True, exist_ok=True)
    text = TEMPLATE.read_text(encoding="utf-8") if text is None else text
    for section, rows in (("glossary", glossary), ("states", states), ("relations", relations)):
        if rows is not None:
            text = _section_rows(text, section, rows)
    path.write_text(text, encoding="utf-8", newline="\n")
    return path


def _failed(results: list[CheckResult]) -> list[CheckResult]:
    return [r for r in results if r.status is CheckStatus.FAILED]


def _section(text: str, section: str) -> str:
    m = re.search(rf"<!-- section: {section} -->(.*?)(?=<!-- section:|\Z)", text, re.DOTALL)
    assert m, section
    return m.group(1)


def _diagrams(path: Path, root: Path) -> dict[str, dh.HostDiagram]:
    art = parse_artifact(path)
    return {hd.key: hd for hd in dh.adapter_for(art).diagrams(art, root)}


def _current(path: Path, root: Path) -> list[CheckResult]:
    return dh.section_current(parse_artifact(path), root)


def test_states_one_machine_per_object(tmp_path):
    path = _domain(tmp_path, states=STATES)
    results = dh.render_host(path, tmp_path)
    assert not _failed(results), results
    out = tmp_path / "knowledge" / "domain-diagrams"
    for term in ("TERM-001", "TERM-002"):
        mmd, drawio = out / f"{term}.states.mmd", out / f"{term}.states.drawio"
        assert mmd.is_file() and drawio.is_file()
        text = mmd.read_text(encoding="utf-8")
        assert text.split("\n")[0] == f"%% zavisha-host: knowledge/domain.md#states-{term}"
        assert "\r" not in text and "stateDiagram-v2" in text
        assert ET.fromstring(drawio.read_bytes()).get("zavisha-host") == f"knowledge/domain.md#states-{term}"
    section = _section(path.read_text(encoding="utf-8"), "state-diagrams")
    assert section.count("```mermaid") == 2
    assert section.index("### Order") < section.index("### Invoice")  # headed by the term's name
    assert "TERM-001.states.mmd" in section and "TERM-002.states.drawio" in section
    assert [r.status for r in _current(path, tmp_path)] == [CheckStatus.PASSED]


def test_state_heading_falls_back_to_the_term_id(tmp_path):
    path = _domain(tmp_path, glossary=GLOSSARY[1:], states=STATES)  # TERM-001 not in the glossary
    assert _diagrams(path, tmp_path)["states-TERM-001"].heading == "TERM-001"
    assert _diagrams(path, tmp_path)["states-TERM-002"].heading == "Invoice"


def test_state_names_with_spaces_render(tmp_path):
    rows = [
        "| - | the customer orders | waiting for payment | TERM-001 | | SRC-001 |",
        "| waiting for payment | payment arrives | Księgowanie w toku | TERM-001 | RULE-001 | SRC-001 |",
        "| Księgowanie w toku | booked | done (final) | TERM-001 | | SRC-001 |",
    ]
    path = _domain(tmp_path, states=rows)
    hd = _diagrams(path, tmp_path)["states-TERM-001"]
    ids = {n.name: n.id for n in hd.diagram.nodes}
    assert ids == {"waiting for payment": "waiting_for_payment", "Księgowanie w toku": "Ksi_gowanie_w_toku",
                   "done": "done"}
    ref = hd.refs["waiting_for_payment"]
    assert (ref.section, ref.row_id) == ("states", "waiting for payment")
    assert hd.refs["Ksi_gowanie_w_toku"].row_id == "Księgowanie w toku"
    edge_ref = hd.refs["edge:waiting_for_payment->Ksi_gowanie_w_toku#1"]
    assert edge_ref.section == "states"
    assert path.read_text(encoding="utf-8").split("\n")[edge_ref.line - 1].startswith("| waiting for payment |")
    results = dh.render_host(path, tmp_path)
    assert not _failed(results), results
    mmd = tmp_path / "knowledge" / "domain-diagrams" / "TERM-001.states.mmd"
    assert 'state "waiting for payment" as waiting_for_payment' in mmd.read_text(encoding="utf-8")
    drawio = tmp_path / "knowledge" / "domain-diagrams" / "TERM-001.states.drawio"
    names = {n.label for n in read_drawio(drawio.read_text(encoding="utf-8")).nodes}
    assert {"waiting for payment", "Księgowanie w toku", "done"} <= names


def test_final_and_initial_mapping(tmp_path):
    """A `-` row is a transition from the implicit initial `[*]` (no state of its own), a `(final)` To a final state."""
    path = _domain(tmp_path, states=STATES)
    d = _diagrams(path, tmp_path)["states-TERM-001"].diagram
    assert d.type == "state-machine"
    assert {n.id: n.kind for n in d.nodes} == {"placed": "state", "paid": "state", "shipped": "final"}
    assert [(e.src, e.dst, e.label, e.data) for e in d.edges] == [
        (INITIAL, "placed", "the customer places the order", ""),
        ("placed", "paid", "payment arrives", "RULE-001"),  # Rule is the guard
        ("paid", "shipped", "the parcel leaves", ""),
    ]
    dh.render_host(path, tmp_path)
    text = (tmp_path / "knowledge" / "domain-diagrams" / "TERM-001.states.mmd").read_text(encoding="utf-8")
    assert "shipped --> [*]" in text
    assert "placed --> paid : payment arrives [RULE-001]" in text


def test_single_first_transition_event_is_drawn(tmp_path):
    path = _domain(tmp_path, states=STATES)
    hd = _diagrams(path, tmp_path)["states-TERM-001"]
    assert hd.refs["edge:[*]->placed#1"].row_id == "- -> placed"
    assert not _failed(dh.render_host(path, tmp_path))
    out = tmp_path / "knowledge" / "domain-diagrams"
    mmd = (out / "TERM-001.states.mmd").read_text(encoding="utf-8")
    assert mmd.count("[*] -->") == 1 and "[*] --> placed : the customer places the order" in mmd
    drawio = read_drawio((out / "TERM-001.states.drawio").read_text(encoding="utf-8"))
    [dot] = [n for n in drawio.nodes if n.zid == INITIAL]
    assert dot.kind_hint == "dot" and dot.label == ""
    assert [(e.src, e.dst, e.label) for e in drawio.edges if e.src == INITIAL] == [
        (INITIAL, "placed", "the customer places the order")]


def test_domain_model_only_related_terms(tmp_path):
    path = _domain(tmp_path, relations=RELATION)
    hd = _diagrams(path, tmp_path)["domain-model"]
    assert hd.diagram.type == "domain-model" and not hd.split_audience
    assert [(n.id, n.term, n.name) for n in hd.diagram.nodes] == [("TERM_003", "TERM-003", "Customer"),
                                                                    ("TERM_001", "TERM-001", "Order")]
    assert hd.refs["TERM_003"].section == "glossary" and hd.refs["TERM_003"].row_id == "TERM-003"
    assert hd.refs["edge:TERM_003->TERM_001#1"].section == "relations"
    results = dh.render_host(path, tmp_path)
    assert not _failed(results), results
    assert [r.status for r in results if r.check_id == "diagram.glossary-term"] == [CheckStatus.PASSED]
    out = tmp_path / "knowledge" / "domain-diagrams"
    mmd = (out / "domain-model.mmd").read_text(encoding="utf-8")
    assert mmd.split("\n")[0] == "%% zavisha-host: knowledge/domain.md#domain-model"
    assert 'class TERM_003["Customer"]' in mmd and "TERM_003 --> TERM_001 : places" in mmd
    assert "Product" not in mmd and (out / "domain-model.drawio").is_file()
    section = _section(path.read_text(encoding="utf-8"), "domain-model-diagram")
    assert section.count("```mermaid") == 1
    # the states have no data yet: that section says so
    assert dh.NO_DATA in _section(path.read_text(encoding="utf-8"), "state-diagrams")
    assert [r.status for r in _current(path, tmp_path)] == [CheckStatus.PASSED]


def test_concept_outside_term_ids_is_a_glossary_warning(tmp_path):
    glossary = GLOSSARY + ["| T-9 | Parcel | A box sent | SRC-001 |"]
    path = _domain(tmp_path, glossary=glossary, relations=["| TERM-001 | is sent as | T-9 | 1 : 1 | SRC-001 |"])
    results = dh.render_host(path, tmp_path)
    assert not _failed(results), results
    found = [r for r in results if r.check_id == "diagram.glossary-term"]
    assert [r.status for r in found] == [CheckStatus.UNVERIFIED] and "T-9" in found[0].message


def test_relation_to_unknown_term_fails(tmp_path):
    _config(tmp_path, "required")
    path = _domain(tmp_path, relations=["| TERM-003 | places | TERM-099 | 1 : 0..* | SRC-001 |"])
    before = path.read_bytes()
    results = dh.render_host(path, tmp_path)
    bad = _failed(results)
    assert [r.check_id for r in bad] == ["diagram.edge-endpoints"] and "TERM-099" in bad[0].message
    assert bad[0].location.endswith(f":{RELATION_LINE(path)}")
    assert not (tmp_path / "knowledge" / "domain-diagrams").exists()  # no files for the failing diagram
    after = path.read_text(encoding="utf-8")
    assert dh.NOT_DRAWN in _section(after, "domain-model-diagram")  # its block says why it is missing
    assert _section(after, "state-diagrams") == _section(before.decode("utf-8"), "state-diagrams")
    assert [r.status for r in _current(path, tmp_path)] == [CheckStatus.FAILED]
    _config(tmp_path, "suggested")
    assert not _failed(dh.render_host(path, tmp_path))  # a warning under suggested; still no files
    assert not (tmp_path / "knowledge" / "domain-diagrams").exists()
    assert [r.status for r in _current(path, tmp_path)] == [CheckStatus.UNVERIFIED]


def test_relations_only_to_unknown_terms_are_not_no_data(tmp_path):
    """Relation rows whose terms are all missing from the glossary draw no concept, yet they are data: they fail."""
    _config(tmp_path, "required")
    path = _domain(tmp_path, relations=["| TERM-098 | places | TERM-099 | | SRC-001 |"])
    assert "diagram.edge-endpoints" in {r.check_id for r in _failed(dh.render_host(path, tmp_path))}
    assert dh.NOT_DRAWN in _section(path.read_text(encoding="utf-8"), "domain-model-diagram")
    assert [r.status for r in _current(path, tmp_path)] == [CheckStatus.FAILED]


def test_several_first_transitions_render(tmp_path):
    """Two `-` rows for one object (`states.py` accepts that): two transitions from the one implicit initial, no
    state that is not in the table."""
    rows = [
        "| - | the customer places the order | placed | TERM-001 | | SRC-001 |",
        "| - | a sales rep drafts the order | draft | TERM-001 | RULE-001 | SRC-002 |",
        "| draft | the customer confirms | placed | TERM-001 | | SRC-001 |",
        "| placed | the parcel leaves | shipped (final) | TERM-001 | | SRC-001 |",
    ]
    path = _domain(tmp_path, states=rows)
    hd = _diagrams(path, tmp_path)["states-TERM-001"]
    assert {n.id: n.kind for n in hd.diagram.nodes} == {"placed": "state", "draft": "state", "shipped": "final"}
    assert hd.refs["edge:[*]->draft#1"].row_id == "- -> draft"
    results = dh.render_host(path, tmp_path)
    assert not _failed(results), results
    assert not [r for r in results if r.status is CheckStatus.UNVERIFIED and r.check_id.startswith("diagram.state")]
    out = tmp_path / "knowledge" / "domain-diagrams"
    mmd = (out / "TERM-001.states.mmd").read_text(encoding="utf-8")
    assert mmd.count("[*] -->") == 2
    assert "[*] --> placed : the customer places the order" in mmd
    assert "[*] --> draft : a sales rep drafts the order [RULE-001]" in mmd
    assert "start" not in mmd.lower()
    raw = (out / "TERM-001.states.drawio").read_text(encoding="utf-8")
    assert "start" not in raw.lower()
    drawio = read_drawio(raw)
    assert [n.zid for n in drawio.nodes if n.kind_hint == "dot"] == [INITIAL]  # one dot
    assert sorted(e.dst for e in drawio.edges if e.src == INITIAL) == ["draft", "placed"]
    assert {n.label for n in drawio.nodes} == {"", "placed", "draft", "shipped"}
    # the Mermaid file reads back the same: one `[*]` and its two transitions
    view = read_state_mermaid(mmd)
    assert sorted((e.src, e.dst, e.label) for e in view.edges if e.src == INITIAL) == [
        (INITIAL, "draft", "a sales rep drafts the order [RULE-001]"),
        (INITIAL, "placed", "the customer places the order")]


def test_broken_object_does_not_block_the_others(tmp_path):
    """One object's table fails its model checks: it is reported and not drawn, the other diagrams are written."""
    _config(tmp_path, "required")
    broken = ["| - | the invoice is issued | issued | TERM-002 | | SRC-001 |",
              "| issued | the customer pays | paid | TERM-002 | | SRC-001 |"]  # `paid` is a dead end, not final
    path = _domain(tmp_path, states=STATES[:3] + broken, relations=RELATION)
    results = dh.render_host(path, tmp_path)
    bad = _failed(results)
    assert [r.check_id for r in bad] == ["diagram.state-exit"] and "paid" in bad[0].message
    out = tmp_path / "knowledge" / "domain-diagrams"
    assert (out / "TERM-001.states.mmd").is_file() and (out / "domain-model.mmd").is_file()
    assert not (out / "TERM-002.states.mmd").exists() and not (out / "TERM-002.states.drawio").exists()
    text = path.read_text(encoding="utf-8")
    section = _section(text, "state-diagrams")
    assert "### Order" in section and section.count("```mermaid") == 1
    assert dh.NOT_DRAWN in section.split("### Invoice")[1]
    assert _section(text, "domain-model-diagram").count("```mermaid") == 1
    [current] = _current(path, tmp_path)  # the failing object keeps the check from passing
    assert current.status is CheckStatus.FAILED and "diagram.state-exit" in current.message


def RELATION_LINE(path: Path) -> int:  # noqa: N802 - reads as a constant in the assertion
    lines = path.read_text(encoding="utf-8").split("\n")
    return next(i for i, line in enumerate(lines, 1) if "TERM-099" in line)


def test_template_has_new_sections():
    texts = [p.read_text(encoding="utf-8") for p in COPIES]
    for section in NEW_SECTIONS:
        bodies = {_section(t, section) for t in texts}
        assert len(bodies) == 1, section
    assert "| From | Verb | To | Multiplicity | Source |" in _section(texts[0], "relations")


def test_template_is_current_as_shipped(tmp_path):
    """A fresh domain.md (template rows only) has no data yet: the check passes and render changes nothing."""
    path = _domain(tmp_path)
    before = path.read_bytes()
    assert [r.status for r in _current(path, tmp_path)] == [CheckStatus.PASSED]
    results = dh.render_host(path, tmp_path)
    assert not _failed(results), results
    assert path.read_bytes() == before
    for section in ("state-diagrams", "domain-model-diagram"):
        assert dh.NO_DATA in _section(before.decode("utf-8"), section)


def test_template_passes_the_knowledge_checks(tmp_path):
    """The relations table starts with a TERM- id: it is a reference there, not a second definition."""
    path = _domain(tmp_path, relations=RELATION + ["| TERM-004 | places | TERM-005 | | SRC-001 |"])
    kdir = path.parent
    for check in (check_unique_ids, check_duplicate_terms):
        assert not _failed(check(kdir)), check
    assert not [r for r in _failed(check_dead_refs(kdir)) if "TERM-" in r.message]
    fresh = tmp_path / "fresh" / "knowledge"
    fresh.mkdir(parents=True)
    shutil.copy(TEMPLATE, fresh / "domain.md")
    assert not _failed(check_unique_ids(fresh)) and not _failed(check_duplicate_terms(fresh))
    assert not [r for r in _failed(check_dead_refs(fresh)) if "TERM-" in r.message]


def test_old_domain_gets_the_sections_appended(tmp_path):
    """A domain.md from before these sections: the check adds them at the end and leaves the rest as it was."""
    text = TEMPLATE.read_text(encoding="utf-8")
    old = re.sub(r"<!-- section: (relations|state-diagrams|domain-model-diagram) -->.*?(?=<!-- section:|\Z)", "",
                 text, flags=re.DOTALL)
    assert "relations" not in old
    path = _domain(tmp_path, states=STATES, text=old)
    before = path.read_text(encoding="utf-8")
    assert [r.status for r in _current(path, tmp_path)] == [CheckStatus.UNVERIFIED]  # missing: a warning
    assert not _failed(dh.render_host(path, tmp_path))
    after = path.read_text(encoding="utf-8")
    assert after.startswith(before)
    assert "<!-- section: state-diagrams -->" in after and "<!-- section: domain-model-diagram -->" in after
    assert dh.NO_DATA in _section(after, "domain-model-diagram")
    assert [r.status for r in _current(path, tmp_path)] == [CheckStatus.PASSED]


def test_existing_section_is_replaced_and_stale_is_found(tmp_path):
    path = _domain(tmp_path, states=STATES)
    dh.render_host(path, tmp_path)
    text = path.read_text(encoding="utf-8")
    path.write_text(text.replace("placed --> paid", "placed --> shipped"), encoding="utf-8", newline="\n")
    current = _current(path, tmp_path)
    assert [r.status for r in current] == [CheckStatus.UNVERIFIED] and "state-diagrams" in current[0].message
    dh.render_host(path, tmp_path)
    assert path.read_text(encoding="utf-8") == text
    # a state row taken out: its block goes, the other object's block stays
    lines = [line for line in text.split("\n") if line not in STATES[3:]]
    path.write_text("\n".join(lines), encoding="utf-8", newline="\n")
    dh.render_host(path, tmp_path)
    section = _section(path.read_text(encoding="utf-8"), "state-diagrams")
    assert section.count("```mermaid") == 1 and "### Invoice" not in section


def test_render_twice_is_identical(tmp_path):
    path = _domain(tmp_path, states=STATES, relations=RELATION)
    dh.render_host(path, tmp_path)
    out = tmp_path / "knowledge" / "domain-diagrams"
    first = {p.name: p.read_bytes() for p in out.iterdir()} | {"domain.md": path.read_bytes()}
    results = dh.render_host(path, tmp_path)
    assert [r.message for r in results if r.check_id == "diagram.render"][0].endswith("already match the tables")
    assert {p.name: p.read_bytes() for p in out.iterdir()} | {"domain.md": path.read_bytes()} == first


def test_crlf_host_keeps_crlf(tmp_path):
    path = _domain(tmp_path, states=STATES, relations=RELATION)
    path.write_bytes(path.read_bytes().replace(b"\n", b"\r\n"))
    assert not _failed(dh.render_host(path, tmp_path))
    raw = path.read_bytes()
    assert b"```mermaid" in raw and raw.count(b"\n") == raw.count(b"\r\n")
    assert [r.status for r in _current(path, tmp_path)] == [CheckStatus.PASSED]
    generated = (tmp_path / "knowledge" / "domain-diagrams" / "domain-model.mmd").read_bytes()
    assert b"\r" not in generated  # generated files stay LF


def test_crlf_old_host_gets_crlf_sections_appended(tmp_path):
    text = TEMPLATE.read_text(encoding="utf-8")
    old = re.sub(r"<!-- section: (relations|state-diagrams|domain-model-diagram) -->.*?(?=<!-- section:|\Z)", "",
                 text, flags=re.DOTALL)
    path = _domain(tmp_path, states=STATES, text=old)
    path.write_bytes(path.read_bytes().replace(b"\n", b"\r\n"))
    dh.render_host(path, tmp_path)
    raw = path.read_bytes()
    assert b"<!-- section: state-diagrams -->" in raw and raw.count(b"\n") == raw.count(b"\r\n")


def test_off_leaves_domain_untouched(tmp_path):
    _config(tmp_path, "off")
    path = _domain(tmp_path, states=STATES, relations=RELATION)
    before = path.read_bytes()
    assert dh.render_host(path, tmp_path) == [] and _current(path, tmp_path) == []
    assert path.read_bytes() == before and not (tmp_path / "knowledge" / "domain-diagrams").exists()
