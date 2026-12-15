"""diagram_host: the `as-is-architecture` adapter of `knowledge/architecture/as-is.md` (a `data-flow` diagram with
business and technical views: systems, data stores, integrations with their data-flows rows, trust boundaries)."""
from __future__ import annotations

import re
import xml.etree.ElementTree as ET
from datetime import date
from pathlib import Path

import pytest

from zavisha_core import diagram_host as dh
from zavisha_core.architecture_checks import check_arch_artifact
from zavisha_core.architecture_spec import create_arch_artifact
from zavisha_core.artifact import parse_artifact
from zavisha_core.knowledge_checks import check_unique_ids
from zavisha_core.results import CheckResult, CheckStatus

REPO = Path(__file__).resolve().parents[1]
TEMPLATES = REPO / "plugins" / "architect" / "templates"
TEMPLATE = TEMPLATES / "architecture" / "as-is-architecture.md"
NOW = date(2026, 12, 14)

SYSTEMS = [
    "| see SYS-001 | shop front | Sells to customers | TBD | src/shop/ |",
    "| SYS-002 | Payments gateway | Takes card payments | TBD | S-001 |",
]
STORES = ["| SRC-001 | Orders DB | Orders and customer addresses | SYS-001 | src/db/ |"]
INTEGRATIONS = ["| IF-001 | Card payment | SYS-001 | SYS-002 | HTTPS | src/pay.py:10 |"]
FLOWS = ["| IF-001 | card token | pseudonymised | src/pay.py:12 |"]
BOUNDARIES = ["| BND-001 | Our data centre | SYS-001, SRC-001 | S-001 |"]
ARCHITECTURE_SYSTEMS = "| SYS-001 | Storefront | Customer-facing web shop | TBD |"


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
    i = next(n for n in range(start, len(lines)) if lines[n].startswith("| ") and "<" in lines[n])
    lines[i:i + 1] = rows
    return "\n".join(lines)


def _asis(root: Path, systems=SYSTEMS, stores=STORES, integrations=INTEGRATIONS, flows=FLOWS, boundaries=None,
          text: str | None = None) -> Path:
    """`knowledge/architecture/as-is.md` from the template with these rows, and `knowledge/architecture.md` with
    SYS-001 (the `see SYS-001` row's name)."""
    arch = root / "knowledge" / "architecture.md"
    arch.parent.mkdir(parents=True, exist_ok=True)
    arch.write_text("---\nlayer: architecture\n---\n\n<!-- section: systems -->\n## Systems\n\n"
                    "| ID | System | Responsibility | Owner |\n|----|--------|----------------|-------|\n"
                    f"{ARCHITECTURE_SYSTEMS}\n", encoding="utf-8")
    path = root / "knowledge" / "architecture" / "as-is.md"
    path.parent.mkdir(parents=True, exist_ok=True)
    text = TEMPLATE.read_text(encoding="utf-8") if text is None else text
    for section, rows in (("systems", systems), ("data-stores", stores), ("integrations", integrations),
                          ("data-flows", flows), ("boundaries", boundaries)):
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


def _diagram(path: Path, root: Path) -> dh.HostDiagram:
    art = parse_artifact(path)
    [hd] = dh.adapter_for(art).diagrams(art, root)
    return hd


def _current(path: Path, root: Path) -> list[CheckResult]:
    return dh.section_current(parse_artifact(path), root)


def _expected(path: Path, root: Path) -> list[CheckResult]:
    results, _, _ = dh.expected_host_output(parse_artifact(path), root)
    return results


def _line(path: Path, needle: str) -> int:
    return next(i for i, line in enumerate(path.read_text(encoding="utf-8").split("\n"), 1) if needle in line)


def test_asis_nodes_and_edges(tmp_path):
    path = _asis(tmp_path)
    hd = _diagram(path, tmp_path)
    assert (hd.key, hd.diagram.type, hd.split_audience, hd.section) == ("as-is", "data-flow", True, "diagram")
    d = hd.diagram
    # a `see SYS-NNN` row takes its name from knowledge/architecture.md, a defined row its own
    assert [(n.id, n.kind, n.name, n.audience) for n in d.nodes] == [
        ("SYS-001", "process", "Storefront", "all"),
        ("SYS-002", "process", "Payments gateway", "all"),
        ("SRC-001", "store", "Orders DB", "all"),
    ]
    assert [(e.src, e.dst, e.label, e.data, e.personal) for e in d.edges] == [
        ("SYS-001", "SYS-002", "Card payment", "card token", "pseudonymised"),
        ("SYS-001", "SRC-001", "", "Orders and customer addresses", ""),  # the store's Owner
    ]
    assert d.groups == []
    assert (hd.refs["SYS-001"].section, hd.refs["SYS-001"].row_id) == ("systems", "SYS-001")
    assert hd.refs["SYS-001"].line == _line(path, "see SYS-001")
    assert (hd.refs["SRC-001"].section, hd.refs["SRC-001"].row_id) == ("data-stores", "SRC-001")
    assert (hd.refs["edge:SYS-001->SYS-002#1"].section, hd.refs["edge:SYS-001->SYS-002#1"].row_id) == (
        "integrations", "IF-001")
    assert hd.refs["edge:SYS-001->SRC-001#1"].section == "data-stores"
    results = dh.render_host(path, tmp_path)
    assert not _failed(results), results
    assert not [r for r in results if r.status is CheckStatus.UNVERIFIED], results
    assert [r.status for r in _current(path, tmp_path)] == [CheckStatus.PASSED]


def test_see_row_without_architecture_entry_uses_its_own_name(tmp_path):
    path = _asis(tmp_path, systems=["| see SYS-007 | Legacy ERP | Books | TBD | S-001 |"], stores=[],
                 integrations=[], flows=[])
    assert [(n.id, n.name) for n in _diagram(path, tmp_path).diagram.nodes] == [("SYS-007", "Legacy ERP")]


def test_store_linked_by_an_integration_gets_no_owner_edge(tmp_path):
    integrations = INTEGRATIONS + ["| IF-002 | Order writes | SYS-001 | SRC-001 | SQL | src/db/ |"]
    path = _asis(tmp_path, integrations=integrations, flows=FLOWS + ["| IF-002 | orders | personal | src/db/ |"])
    edges = [(e.src, e.dst, e.label) for e in _diagram(path, tmp_path).diagram.edges]
    assert edges == [("SYS-001", "SYS-002", "Card payment"), ("SYS-001", "SRC-001", "Order writes")]


def test_store_without_system_owner_has_no_edge(tmp_path):
    path = _asis(tmp_path, stores=["| SRC-001 | Orders DB | Orders | TBD | src/db/ |"])
    d = _diagram(path, tmp_path).diagram
    assert [(e.src, e.dst) for e in d.edges] == [("SYS-001", "SYS-002")]  # no edge is invented
    results = dh.render_host(path, tmp_path)
    assert [r.check_id for r in results if r.status is CheckStatus.UNVERIFIED] == ["diagram.orphan-node"]


def test_integration_to_no_data_is_not_drawn(tmp_path):
    integrations = INTEGRATIONS + ["| IF-002 | Tax export | SYS-001 | no data (Q-001) | SFTP | src/tax.py:3 |"]
    path = _asis(tmp_path, integrations=integrations)
    assert [(e.src, e.dst) for e in _diagram(path, tmp_path).diagram.edges] == [
        ("SYS-001", "SYS-002"), ("SYS-001", "SRC-001")]
    assert not _failed(dh.render_host(path, tmp_path))


def test_crossing_without_data_flow_fails(tmp_path):
    path = _asis(tmp_path, flows=[], boundaries=BOUNDARIES)
    hd = _diagram(path, tmp_path)
    assert [(g.id, g.name, g.kind) for g in hd.diagram.groups] == [("BND-001", "Our data centre", "boundary")]
    assert {n.id: n.group for n in hd.diagram.nodes} == {"SYS-001": "BND-001", "SYS-002": "", "SRC-001": "BND-001"}
    assert hd.refs["BND-001"].section == "boundaries"
    bad = _failed(_expected(path, tmp_path))
    assert [r.check_id for r in bad] == ["diagram.boundary-crossing"]
    assert bad[0].location.endswith(f":{_line(path, '| IF-001 | Card payment')}")  # the integrations row
    _config(tmp_path, "required")
    assert [r.check_id for r in _failed(dh.render_host(path, tmp_path))] == ["diagram.boundary-crossing"]
    assert not list((tmp_path / "knowledge" / "architecture").glob("as-is.*.mmd"))
    assert dh.NOT_DRAWN in _section(path.read_text(encoding="utf-8"), "diagram")
    # with the data-flows row of IF-001 the crossing is described and the diagram is drawn
    path = _asis(tmp_path, boundaries=BOUNDARIES)
    assert not _failed(dh.render_host(path, tmp_path))
    assert [r.status for r in _current(path, tmp_path)] == [CheckStatus.PASSED]


def test_data_flow_for_unknown_integration_fails(tmp_path):
    path = _asis(tmp_path, flows=FLOWS + ["| IF-009 | invoices | none | S-001 |"])
    before = path.read_bytes()
    results = dh.render_host(path, tmp_path)  # suggested: the adapter's own failure stays FAILED
    bad = _failed(results)
    assert [r.check_id for r in bad] == ["diagram.data-flow"] and "IF-009" in bad[0].message
    assert bad[0].location.endswith(f":{_line(path, 'IF-009')}")
    assert path.read_bytes() == before  # nothing written
    assert not list((tmp_path / "knowledge" / "architecture").glob("as-is.*.*"))  # no generated file


def test_second_data_flow_row_for_one_integration_fails(tmp_path):
    path = _asis(tmp_path, flows=FLOWS + ["| IF-001 | card number | personal | S-001 |"])
    bad = _failed(_expected(path, tmp_path))
    assert [r.check_id for r in bad] == ["diagram.data-flow"] and "IF-001" in bad[0].message


@pytest.mark.parametrize("members, word", [("SYS-001, SYS-009", "SYS-009"), ("SYS-001, IF-001", "IF-001")])
def test_boundary_member_must_be_a_node_of_the_file(tmp_path, members, word):
    path = _asis(tmp_path, boundaries=[f"| BND-001 | Our data centre | {members} | S-001 |"])
    bad = _failed(_expected(path, tmp_path))
    assert [r.check_id for r in bad] == ["diagram.boundary-member"] and word in bad[0].message


def test_member_of_two_boundaries_fails(tmp_path):
    boundaries = BOUNDARIES + ["| BND-002 | Cloud | SYS-002, SYS-001 | S-001 |"]
    bad = _failed(_expected(_asis(tmp_path, boundaries=boundaries), tmp_path))
    assert [r.check_id for r in bad] == ["diagram.boundary-member"] and "SYS-001" in bad[0].message


def test_business_view_hides_tech(tmp_path):
    """Every row is in both views (no Audience column); the business view keeps Data only where an edge crosses a
    boundary and never shows Personal."""
    integrations = INTEGRATIONS + ["| IF-002 | Order history | SYS-002 | SRC-001 | SQL | src/db/ |"]
    flows = FLOWS + ["| IF-002 | customer addresses | personal | src/db/ |"]
    boundaries = ["| BND-001 | Our data centre | SYS-001, SRC-001 | S-001 |"]
    path = _asis(tmp_path, integrations=integrations, flows=flows, boundaries=boundaries,
                 stores=["| SRC-001 | Orders DB | Orders | TBD | src/db/ |"])
    systems_inside = ["| SYS-003 | Mailer | Sends mail | TBD | S-001 |"]
    assert not _failed(dh.render_host(path, tmp_path))
    out = tmp_path / "knowledge" / "architecture"
    business = (out / "as-is.business.mmd").read_text(encoding="utf-8")
    tech = (out / "as-is.tech.mmd").read_text(encoding="utf-8")
    # the store, its boundary and the crossing edge into it, with its data in plain words
    assert "Orders DB" in business and "Our data centre" in business
    assert "Order history: customer addresses" in business and "Card payment: card token" in business
    assert "personal" not in business and "pseudonymised" not in business  # Personal is technical detail
    assert "Order history · customer addresses (personal)" in tech
    # an edge inside one boundary keeps only its name in the business view
    path = _asis(tmp_path, systems=SYSTEMS + systems_inside, boundaries=[
        "| BND-001 | Our data centre | SYS-001, SYS-003, SRC-001 | S-001 |"],
        integrations=INTEGRATIONS + ["| IF-003 | Order mail | SYS-001 | SYS-003 | SMTP | src/mail.py:1 |"],
        flows=FLOWS + ["| IF-003 | order summary | personal | src/mail.py:2 |"])
    assert not _failed(dh.render_host(path, tmp_path))
    business = (out / "as-is.business.mmd").read_text(encoding="utf-8")
    tech = (out / "as-is.tech.mmd").read_text(encoding="utf-8")
    assert "Order mail" in business and "order summary" not in business
    assert "Order mail · order summary (personal)" in tech
    section = _section(path.read_text(encoding="utf-8"), "diagram")
    assert section.count("```mermaid") == 2 and "### Business" in section


def test_integration_with_a_list_endpoint_is_noted(tmp_path):
    """A From/To that is not one SYS-/SRC- id is not drawn, so no boundary check sees it: a note says so; `no data`
    is skipped on purpose and gets none."""
    integrations = INTEGRATIONS + ["| IF-002 | Fan-out | SYS-001 | SYS-002, SYS-003 | AMQP | src/bus.py:1 |",
                                   "| IF-003 | Tax export | SYS-001 | no data (Q-001) | SFTP | src/tax.py:3 |"]
    path = _asis(tmp_path, integrations=integrations)
    results = dh.render_host(path, tmp_path)
    assert not _failed(results), results
    notes = [r for r in results if r.check_id == "diagram.integration-endpoints"]
    assert [r.status for r in notes] == [CheckStatus.UNVERIFIED]
    assert "IF-002 not drawn: From/To is not a single SYS- or SRC- id" in notes[0].message
    assert notes[0].location.endswith(f":{_line(path, 'IF-002')}")


def test_files_named_as_is(tmp_path):
    path = _asis(tmp_path)
    results = dh.render_host(path, tmp_path)
    assert not _failed(results), results
    out = tmp_path / "knowledge" / "architecture"
    names = sorted(p.name for p in out.iterdir() if p.name.startswith("as-is."))
    assert names == ["as-is.business.drawio", "as-is.business.mmd", "as-is.md", "as-is.tech.drawio",
                     "as-is.tech.mmd"]
    marker = "knowledge/architecture/as-is.md#as-is"
    for view in ("business", "tech"):
        text = (out / f"as-is.{view}.mmd").read_text(encoding="utf-8")
        assert text.split("\n")[0] == f"%% zavisha-host: {marker}" and "\r" not in text
        assert ET.fromstring((out / f"as-is.{view}.drawio").read_bytes()).get("zavisha-host") == marker
    section = _section(path.read_text(encoding="utf-8"), "diagram")
    assert "as-is.business.mmd" in section and "as-is.tech.drawio" in section


def test_two_runs_write_identical_files(tmp_path):
    path = _asis(tmp_path, boundaries=BOUNDARIES)
    dh.render_host(path, tmp_path)
    out = tmp_path / "knowledge" / "architecture"
    first = {p.name: p.read_bytes() for p in out.iterdir()}
    results = dh.render_host(path, tmp_path)
    assert {p.name: p.read_bytes() for p in out.iterdir()} == first
    assert "already match" in next(r.message for r in results if r.check_id == "diagram.render")


def test_template_is_current_as_shipped(tmp_path):
    path, _ = create_arch_artifact(tmp_path, "as-is-architecture", TEMPLATES / "architecture", NOW)
    before = path.read_bytes()
    assert [r.status for r in _current(path, tmp_path)] == [CheckStatus.PASSED]
    assert not _failed(dh.render_host(path, tmp_path))
    assert path.read_bytes() == before
    assert dh.NO_DATA in _section(before.decode("utf-8"), "diagram")


def test_old_asis_without_new_sections(tmp_path):
    """An as-is written before the new sections: the architect checks pass as before; the check adds the diagram."""
    text = TEMPLATE.read_text(encoding="utf-8")
    for section in ("data-flows", "boundaries", "diagram"):
        text = re.sub(rf"<!-- section: {section} -->.*?(?=<!-- section:)", "", text, flags=re.DOTALL)
    path = _asis(tmp_path, flows=None, text=text)
    art = parse_artifact(path)
    assert not {"data-flows", "boundaries", "diagram"} & set(art.sections)
    results = check_arch_artifact(art, tmp_path, "en")
    assert {r.status for r in results if r.check_id == "arch.sections"} == {CheckStatus.PASSED}
    assert not _failed(dh.render_host(path, tmp_path))
    assert "```mermaid" in _section(path.read_text(encoding="utf-8"), "diagram")


def test_arch_checks_read_the_new_tables(tmp_path):
    """Rows of data-flows and boundaries need a valid source like every other row; the IF- they cite is defined."""
    path = _asis(tmp_path, flows=["| IF-001 | card token | pseudonymised | someone said |"], boundaries=BOUNDARIES)
    results = check_arch_artifact(parse_artifact(path), tmp_path, "en")
    bad = [r for r in _failed(results) if r.check_id == "arch.source"]
    assert len(bad) == 1 and bad[0].location.endswith(f":{_line(path, 'someone said')}")
    path = _asis(tmp_path, flows=["| IF-004 | card token | pseudonymised | S-001 |"])
    results = check_arch_artifact(parse_artifact(path), tmp_path, "en")
    assert any("IF-004" in r.message for r in _failed(results) if r.check_id == "arch.ref-defined")


def test_reference_only_tables_in_the_id_checks(tmp_path):
    """The data-flows `Integration` cites an IF- (no second definition); a boundary id is a definition."""
    path = _asis(tmp_path, boundaries=BOUNDARIES)
    kdir = tmp_path / "knowledge"
    assert not _failed(check_unique_ids(kdir))
    other = kdir / "architecture" / "other.md"
    other.write_text("---\nlayer: architecture\n---\n\n<!-- section: boundaries -->\n| Id | Name |\n|----|------|\n"
                     "| BND-001 | Again |\n\n<!-- section: data-flows -->\n| Id | Name |\n|----|------|\n"
                     "| IF-001 | Again |\n", encoding="utf-8")
    bad = _failed(check_unique_ids(kdir))
    assert sorted(re.search(r"(BND|IF)-\d+", r.message).group(0) for r in bad) == ["BND-001", "IF-001"]
    assert path.is_file()
