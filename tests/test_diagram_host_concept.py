"""diagram_host: the `solution-concept` adapter of `knowledge/architecture/concepts/<slug>.md` (a `c4-container`
diagram with business and technical views: containers, actors, relations) and owner variant A (a hand-written
`diagram` section is kept while the concept has no `relations` rows)."""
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
NOW = date(2026, 12, 14)

CONTAINERS = [
    "| CNT-001 | Web shop | Java, Spring Boot | Sells to customers | SYS-001 | src/shop/ |",
    "| CNT-002 | Orders DB | PostgreSQL 16 | Keeps orders | SYS-001 | src/db/ |",
]
ACTORS = [
    "| ACT-001 | person | Customer | S-001 |",
    "| ACT-002 | external | Payment provider | S-001 |",
]
RELATIONS = [
    "| ACT-001 | CNT-001 | Places orders | order | personal | HTTPS | S-001 |",
    "| CNT-001 | CNT-002 | Writes orders | order rows | personal | JDBC | src/db/ |",
    "| CNT-001 | ACT-002 | Takes payment | card token | pseudonymised | HTTPS | S-001 |",
]
HAND_WRITTEN = ("\n## Diagram\n\nOne Mermaid diagram of the containers and their relations.\n\n```mermaid\n"
                "flowchart LR\n  CNT-001[Web shop] --> CNT-002[(Orders DB)]\n```\n\n")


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
    i = next(n for n in range(start, len(lines)) if lines[n].startswith("| ") and "NNN" in lines[n])
    lines[i:i + 1] = rows
    return "\n".join(lines)


def _set_section(text: str, section: str, body: str) -> str:
    pattern = rf"(<!-- section: {section} -->)(.*?)(?=<!-- section:)"
    new, n = re.subn(pattern, lambda m: m.group(1) + body, text, count=1, flags=re.DOTALL)
    assert n == 1, section
    return new


def _concept(root: Path, containers=CONTAINERS, actors=ACTORS, relations=RELATIONS, diagram: str | None = None,
             newline: str = "\n") -> Path:
    """`knowledge/architecture/concepts/shop.md` from the template with these rows (None keeps the placeholder),
    `diagram` as the body of its diagram section (None keeps the template's)."""
    path = root / "knowledge" / "architecture" / "concepts" / "shop.md"
    if not path.is_file():
        created, _ = create_arch_artifact(root, "solution-concept", TEMPLATES / "architecture", NOW, slug="shop")
        assert created == path  # with knowledge/architecture.md, whose example row defines SYS-001
        _concept.template = path.read_text(encoding="utf-8")
    text = _concept.template
    for section, rows in (("containers", containers), ("actors", actors), ("relations", relations)):
        if rows is not None:
            text = _section_rows(text, section, rows)
    if diagram is not None:
        text = _set_section(text, "diagram", diagram)
    path.write_bytes(text.replace("\n", newline).encode("utf-8"))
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


def _arch_diagram(path: Path, root: Path) -> list[CheckResult]:
    return [r for r in check_arch_artifact(parse_artifact(path), root, "en") if r.check_id == "arch.diagram"]


def _line(path: Path, needle: str) -> int:
    return next(i for i, line in enumerate(path.read_text(encoding="utf-8").split("\n"), 1) if needle in line)


def _generated(root: Path) -> list[str]:
    return sorted(p.name for p in (root / "knowledge" / "architecture" / "concepts").iterdir() if p.name != "shop.md")


def test_concept_nodes_and_edges(tmp_path):
    path = _concept(tmp_path)
    hd = _diagram(path, tmp_path)
    assert (hd.key, hd.diagram.type, hd.split_audience, hd.section) == ("concept", "c4-container", True, "diagram")
    assert hd.files_base == path.parent / "shop"
    d = hd.diagram
    assert [(n.id, n.kind, n.name, n.tech, n.audience) for n in d.nodes] == [
        ("CNT-001", "container", "Web shop", "Java, Spring Boot", "all"),
        ("CNT-002", "database", "Orders DB", "PostgreSQL 16", "all"),
        ("ACT-001", "person", "Customer", "", "all"),
        ("ACT-002", "external", "Payment provider", "", "all"),
    ]
    assert [(e.src, e.dst, e.label, e.data, e.personal, e.tech, e.audience) for e in d.edges] == [
        ("ACT-001", "CNT-001", "Places orders", "order", "personal", "HTTPS", "all"),
        ("CNT-001", "CNT-002", "Writes orders", "order rows", "personal", "JDBC", "all"),
        ("CNT-001", "ACT-002", "Takes payment", "card token", "pseudonymised", "HTTPS", "all"),
    ]
    assert d.groups == []
    assert (hd.refs["CNT-002"].section, hd.refs["CNT-002"].row_id) == ("containers", "CNT-002")
    assert hd.refs["ACT-001"].section == "actors" and hd.refs["ACT-001"].line == _line(path, "| ACT-001 | person")
    edge = hd.refs["edge:CNT-001->CNT-002#1"]
    assert (edge.section, edge.row_id, edge.line) == ("relations", "CNT-001 -> CNT-002", _line(path, "Writes orders"))


@pytest.mark.parametrize("tech, kind", [
    ("PostgreSQL 16", "database"), ("MySQL", "database"), ("MongoDB", "database"), ("SQL Server", "database"),
    ("Oracle Database 19c", "database"), ("relational database", "database"), ("Azure Cosmos DB", "database"),
    ("PostgreSQL, MySQL", "database"),
    ("Java, PostgreSQL", "container"),  # an application that names its database too stays a container
    ("Redis", "container"), ("Elasticsearch", "container"), ("Kafka", "container"), ("Oracle WebLogic", "container"),
    ("", "container"), ("no data", "container"),
])
def test_database_only_for_clear_database_technology(tmp_path, tech, kind):
    path = _concept(tmp_path, containers=[f"| CNT-001 | Store | {tech} | Keeps data | SYS-001 | S-001 |"],
                    actors=[], relations=["| CNT-001 | CNT-001 | Reads itself | rows | none | SQL | S-001 |"])
    [node] = _diagram(path, tmp_path).diagram.nodes
    assert node.kind == kind


def test_hand_written_diagram_kept_without_relations(tmp_path):
    """Review Focus 2: a concept with a hand-written diagram and no relations keeps its section byte for byte."""
    path = _concept(tmp_path, actors=None, relations=None, diagram=HAND_WRITTEN)
    before = path.read_bytes()
    results = dh.render_host(path, tmp_path)
    assert not _failed(results), results
    assert path.read_bytes() == before
    assert _generated(tmp_path) == []
    [warning] = _current(path, tmp_path)
    assert (warning.check_id, warning.status) == ("diagram.section-current", CheckStatus.UNVERIFIED)
    assert "not generated yet" in warning.message
    # arch.diagram keeps today's rule for a hand-written section: one block, every container in it
    assert [r.status for r in _arch_diagram(path, tmp_path)] == [CheckStatus.PASSED]


def test_hand_written_kept_under_required(tmp_path):
    _config(tmp_path, "required")
    path = _concept(tmp_path, actors=None, relations=None, diagram=HAND_WRITTEN, newline="\r\n")
    before = path.read_bytes()
    assert not _failed(dh.render_host(path, tmp_path))
    assert path.read_bytes() == before
    assert [(r.status, "not generated yet" in r.message) for r in _current(path, tmp_path)] == [
        (CheckStatus.UNVERIFIED, True)]  # a warning, not FAILED: an old concept keeps passing


def test_hand_written_prose_without_a_block_is_kept(tmp_path):
    body = "\n## Diagram\n\nSee the whiteboard photo in S-001.\n\n"
    path = _concept(tmp_path, actors=None, relations=None, diagram=body)
    before = path.read_bytes()
    dh.render_host(path, tmp_path)
    assert path.read_bytes() == before
    assert "not generated yet" in _current(path, tmp_path)[0].message


def test_off_keeps_everything_and_reports_nothing(tmp_path):
    _config(tmp_path, "off")
    path = _concept(tmp_path, diagram=HAND_WRITTEN)
    before = path.read_bytes()
    assert dh.render_host(path, tmp_path) == [] and _current(path, tmp_path) == []
    assert path.read_bytes() == before


def test_first_relation_switches_to_generated(tmp_path):
    path = _concept(tmp_path, actors=[], relations=None, diagram=HAND_WRITTEN)
    dh.render_host(path, tmp_path)
    assert "not generated yet" in _current(path, tmp_path)[0].message
    path = _concept(tmp_path, actors=[], relations=["| CNT-001 | CNT-002 | Writes orders | order rows | personal "
                                                     "| JDBC | src/db/ |"], diagram=HAND_WRITTEN)
    results = dh.render_host(path, tmp_path)
    assert not _failed(results), results
    assert _generated(tmp_path) == ["shop.business.drawio", "shop.business.mmd", "shop.tech.drawio", "shop.tech.mmd"]
    section = _section(path.read_text(encoding="utf-8"), "diagram")
    assert "One Mermaid diagram" not in section and "do not edit by hand" in section
    assert section.count("```mermaid") == 2 and "### Business" in section and "### Technical" in section
    marker = "knowledge/architecture/concepts/shop.md#concept"
    assert section.count(f"```mermaid\n%% zavisha-host: {marker}\n") == 2
    out = path.parent
    for view in ("business", "tech"):
        text = (out / f"shop.{view}.mmd").read_text(encoding="utf-8")
        assert text.split("\n")[0] == f"%% zavisha-host: {marker}" and "\r" not in text
        assert f"```mermaid\n{text}```" in section  # the section block is the file
        assert ET.fromstring((out / f"shop.{view}.drawio").read_bytes()).get("zavisha-host") == marker
    assert [r.status for r in _current(path, tmp_path)] == [CheckStatus.PASSED]


def test_arch_diagram_accepts_generated_section(tmp_path):
    path = _concept(tmp_path)
    assert not _failed(dh.render_host(path, tmp_path))
    assert [r.status for r in _arch_diagram(path, tmp_path)] == [CheckStatus.PASSED]
    # the tables change and the check has not run again: the generated section is stale
    text = path.read_text(encoding="utf-8").replace("| Web shop |", "| Storefront |")
    path.write_text(text, encoding="utf-8", newline="\n")
    # under `suggested` (no config) diagram.section-current carries the warning alone (final review, Minor 1)
    assert [r.status for r in _arch_diagram(path, tmp_path)] == [CheckStatus.PASSED]
    assert _current(path, tmp_path)[0].status is CheckStatus.UNVERIFIED
    _config(tmp_path, "required")  # a warning: diagram.section-current is the one that fails it
    [stale] = _arch_diagram(path, tmp_path)
    assert stale.status is CheckStatus.UNVERIFIED and "run the check" in stale.message
    assert _current(path, tmp_path)[0].status is CheckStatus.FAILED
    dh.render_host(path, tmp_path)
    assert [r.status for r in _arch_diagram(path, tmp_path)] == [CheckStatus.PASSED]


def test_generated_section_without_relations_says_no_data(tmp_path):
    """Once generated (the marker is in the section), removing every relation draws `No data yet.`."""
    path = _concept(tmp_path)
    dh.render_host(path, tmp_path)
    generated = _section(path.read_text(encoding="utf-8"), "diagram")
    path = _concept(tmp_path, relations=[], diagram=generated)
    assert not _failed(dh.render_host(path, tmp_path))
    section = _section(path.read_text(encoding="utf-8"), "diagram")
    assert dh.NO_DATA in section and "```mermaid" not in section
    assert [r.status for r in _current(path, tmp_path)] == [CheckStatus.PASSED]
    [warning] = _arch_diagram(path, tmp_path)  # containers with nothing drawn: no longer silent
    assert warning.status is CheckStatus.UNVERIFIED and "no relations" in warning.message


def test_new_concept_with_containers_and_no_relations_warns(tmp_path):
    """The template's generated section with real containers and no relations: arch.diagram says nothing is drawn."""
    path = _concept(tmp_path, actors=None, relations=None)
    assert not _failed(dh.render_host(path, tmp_path))
    assert dh.NO_DATA in _section(path.read_text(encoding="utf-8"), "diagram")
    [warning] = _arch_diagram(path, tmp_path)
    assert warning.status is CheckStatus.UNVERIFIED and "not drawn yet" in warning.message
    _config(tmp_path, "off")  # nothing diagram-related is reported
    assert [r.status for r in _arch_diagram(path, tmp_path)] == [CheckStatus.PASSED]


def test_hand_written_section_with_relations_waits_for_the_render(tmp_path):
    """Relations are there but the check has not drawn them yet: the old one-block rule would fail the hand-written
    block (CNT-003 is missing from it); arch.diagram warns instead, so the render that replaces it is not blocked."""
    containers = CONTAINERS + ["| CNT-003 | Mailer | Python | Sends mail | SYS-001 | S-001 |"]
    path = _concept(tmp_path, containers=containers, diagram=HAND_WRITTEN)
    [warning] = _arch_diagram(path, tmp_path)
    assert warning.status is CheckStatus.UNVERIFIED and "will be generated" in warning.message
    _config(tmp_path, "off")  # nothing will be rendered: the old rule applies
    assert [r.status for r in _arch_diagram(path, tmp_path)] == [CheckStatus.FAILED]


def test_pasted_block_of_another_file_is_hand_written(tmp_path):
    """A block copied from another generated file carries that file's marker: still a hand-written section."""
    body = ("\n## Diagram\n\n```mermaid\n%% zavisha-host: knowledge/architecture/concepts/other.md#concept\n"
            "flowchart LR\n  CNT-001[Web shop] --> CNT-002[(Orders DB)]\n```\n\n")
    path = _concept(tmp_path, actors=None, relations=None, diagram=body)
    before = path.read_bytes()
    assert not _failed(dh.render_host(path, tmp_path))
    assert path.read_bytes() == before
    assert "not generated yet" in _current(path, tmp_path)[0].message


def test_not_drawn_section_is_a_warning(tmp_path):
    relations = ["| CNT-001 | CNT-002 | Writes orders | order rows | secret | JDBC | src/db/ |"]  # bad Personal
    path = _concept(tmp_path, relations=relations)
    results = dh.render_host(path, tmp_path)  # suggested: the model finding is a warning, the diagram not drawn
    assert not _failed(results) and "diagram.kind" in {r.check_id for r in results}
    assert dh.NOT_DRAWN in _section(path.read_text(encoding="utf-8"), "diagram")
    # suggested: diagram.section-current carries the warning alone (final review, Minor 1)
    assert [r.status for r in _arch_diagram(path, tmp_path)] == [CheckStatus.PASSED]
    assert [r.status for r in _current(path, tmp_path)] == [CheckStatus.UNVERIFIED]
    _config(tmp_path, "required")
    [warning] = _arch_diagram(path, tmp_path)
    assert warning.status is CheckStatus.UNVERIFIED and "not drawn" in warning.message


def test_template_is_current_as_shipped(tmp_path):
    path, _ = create_arch_artifact(tmp_path, "solution-concept", TEMPLATES / "architecture", NOW, slug="shop")
    before = path.read_bytes()
    assert [r.status for r in _current(path, tmp_path)] == [CheckStatus.PASSED]
    assert not _failed(dh.render_host(path, tmp_path))
    assert path.read_bytes() == before
    assert dh.NO_DATA in _section(before.decode("utf-8"), "diagram")
    assert [r.status for r in _arch_diagram(path, tmp_path)] == [CheckStatus.PASSED]


def test_relation_to_unknown_container_fails(tmp_path):
    path = _concept(tmp_path, relations=RELATIONS + ["| CNT-001 | CNT-009 | Sends mail | order | none | SMTP | S-001 |"],
                    diagram=HAND_WRITTEN)
    before = path.read_bytes()
    results = dh.render_host(path, tmp_path)  # suggested: the adapter's own failure stays FAILED
    bad = _failed(results)
    assert [r.check_id for r in bad] == ["diagram.relation-endpoint"] and "CNT-009" in bad[0].message
    assert bad[0].location.endswith(f":{_line(path, 'Sends mail')}")
    assert path.read_bytes() == before and _generated(tmp_path) == []  # nothing written
    assert _current(path, tmp_path)[0].status is CheckStatus.UNVERIFIED


def test_actor_kind_must_be_person_or_external(tmp_path):
    path = _concept(tmp_path, actors=ACTORS + ["| ACT-003 | system | Mailer | S-001 |"])
    bad = _failed(dh.render_host(path, tmp_path))
    assert [r.check_id for r in bad] == ["diagram.actor-kind"] and "ACT-003" in bad[0].message
    assert bad[0].location.endswith(f":{_line(path, 'ACT-003')}")


def test_two_runs_write_identical_files(tmp_path):
    path = _concept(tmp_path, newline="\r\n")
    dh.render_host(path, tmp_path)
    raw = path.read_bytes()
    assert raw.count(b"\n") == raw.count(b"\r\n")  # the concept keeps its CRLF
    first = {p.name: p.read_bytes() for p in path.parent.iterdir()}
    results = dh.render_host(path, tmp_path)
    assert {p.name: p.read_bytes() for p in path.parent.iterdir()} == first
    assert "already match" in next(r.message for r in results if r.check_id == "diagram.render")


def test_arch_checks_read_the_new_tables(tmp_path):
    """Rows of actors and relations need a valid source like every other row; a CNT- they cite is defined."""
    path = _concept(tmp_path, actors=["| ACT-001 | person | Customer | someone said |"],
                    relations=["| ACT-001 | CNT-001 | Places orders | order | personal | HTTPS | S-001 |"])
    results = check_arch_artifact(parse_artifact(path), tmp_path, "en")
    bad = [r for r in _failed(results) if r.check_id == "arch.source"]
    assert len(bad) == 1 and bad[0].location.endswith(f":{_line(path, 'someone said')}")
    assert not [r for r in _failed(results) if r.check_id in ("arch.sections", "arch.ref-defined")]


def test_old_concept_without_new_sections(tmp_path):
    """A concept written before `actors` and `relations`: the architect checks pass as before."""
    path = _concept(tmp_path, actors=None, relations=None, diagram=HAND_WRITTEN)
    text = path.read_text(encoding="utf-8")
    for section in ("actors", "relations"):
        text = re.sub(rf"<!-- section: {section} -->.*?(?=<!-- section:)", "", text, flags=re.DOTALL)
    path.write_text(text, encoding="utf-8", newline="\n")
    results = check_arch_artifact(parse_artifact(path), tmp_path, "en")
    assert {r.status for r in results if r.check_id in ("arch.sections", "arch.diagram")} == {CheckStatus.PASSED}
    before = path.read_bytes()
    dh.render_host(path, tmp_path)
    assert path.read_bytes() == before


def test_relations_cite_ids_and_actors_define_them(tmp_path):
    """The relations `From` cites a CNT-/ACT- (no second definition); an actor id is a definition."""
    _concept(tmp_path)
    kdir = tmp_path / "knowledge"
    assert not _failed(check_unique_ids(kdir))
    other = kdir / "architecture" / "concepts" / "other.md"
    other.write_text("---\nlayer: architecture\n---\n\n<!-- section: actors -->\n| Id | Name |\n|----|------|\n"
                     "| ACT-001 | Again |\n\n<!-- section: relations -->\n| From | To |\n|----|------|\n"
                     "| CNT-001 | CNT-002 |\n", encoding="utf-8")
    bad = _failed(check_unique_ids(kdir))
    assert [re.search(r"(ACT|CNT)-\d+", r.message).group(0) for r in bad] == ["ACT-001"]


def _generated_files(root: Path) -> list[str]:
    folder = root / "knowledge" / "architecture" / "concepts"
    return sorted(p.name for p in folder.iterdir() if p.name.startswith("shop.") and p.name != "shop.md")


def test_switch_back_to_hand_written_removes_the_old_generated_files(tmp_path):
    """A concept drawn from its relations, then the relations taken out and the section written by hand again: the
    generated files (and their pictures) the check wrote for it are removed, as nothing draws them any more."""
    path = _concept(tmp_path)
    assert not _failed(dh.render_host(path, tmp_path))
    folder = path.parent
    for name in ("shop.business.png", "shop.tech.svg"):
        (folder / name).write_bytes(b"picture")
    assert len(_generated_files(tmp_path)) == 6
    path = _concept(tmp_path, actors=None, relations=None, diagram=HAND_WRITTEN)
    before = path.read_bytes()
    results = dh.render_host(path, tmp_path)
    assert not _failed(results), results
    assert path.read_bytes() == before  # the hand-written section is kept
    assert _generated_files(tmp_path) == []
    removed = [r for r in results if r.check_id == "diagram.render" and r.status is CheckStatus.PASSED]
    assert len(removed) == 1 and "removed" in removed[0].message and "shop.tech.drawio" in removed[0].message
    assert "not generated yet" in _current(path, tmp_path)[0].message


def test_switch_back_keeps_an_edited_drawio(tmp_path):
    """A generated `.drawio` that holds edits (it no longer reads as its `.mmd`) is not removed: the user is told
    to delete it once the edits are not needed. Its pair of the other view goes."""
    path = _concept(tmp_path)
    assert not _failed(dh.render_host(path, tmp_path))
    drawio = path.parent / "shop.tech.drawio"
    drawio.write_text(drawio.read_text(encoding="utf-8").replace("Web shop", "Online shop"), encoding="utf-8",
                      newline="\n")
    path = _concept(tmp_path, actors=None, relations=None, diagram=HAND_WRITTEN)
    results = dh.render_host(path, tmp_path)
    assert _generated_files(tmp_path) == ["shop.tech.drawio", "shop.tech.mmd"]
    [kept] = [r for r in results if r.check_id == "diagram.render" and r.status is CheckStatus.UNVERIFIED]
    assert "shop.tech.drawio" in kept.message and "delete" in kept.message


def test_switch_back_on_an_approved_concept_removes_nothing(tmp_path):
    path = _concept(tmp_path)
    assert not _failed(dh.render_host(path, tmp_path))
    path = _concept(tmp_path, actors=None, relations=None, diagram=HAND_WRITTEN)
    path.write_text(path.read_text(encoding="utf-8").replace("status: draft", "status: approved", 1),
                    encoding="utf-8", newline="\n")
    dh.render_host(path, tmp_path)
    assert len(_generated_files(tmp_path)) == 4
