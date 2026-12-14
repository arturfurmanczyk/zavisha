"""diagram_host: the `interface-spec` adapter of `knowledge/architecture/interfaces/<slug>.md` (a `sequence` diagram
with business and technical views drawn from the `participants` and `flow` tables) and `diagram.contract-operation`
(a message to the provider names an operation of the YAML contract)."""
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

PARTICIPANTS = [
    "| ROLE-001 | actor | Customer | S-001 |",
    "| SYS-001 | system | Web shop | S-001 |",
    "| SYS-002 | provider | Order service | S-001 |",
]
FLOW = [
    "| 1 | ROLE-001 | SYS-001 | Places an order | order form | S-001 |",
    "| 2 | SYS-001 | SYS-002 | createOrder | order | S-001 |",
    "| 3 | SYS-002 | SYS-001 | 201 Created | order id | S-001 |",
    "| 4 | SYS-001 | SYS-002 | GET /orders/{id} | order id | S-001 |",
]
OPENAPI = """openapi: 3.0.3
info:
  title: Orders
  version: 0.1.0
paths:
  /orders:
    post:
      operationId: createOrder
      responses:
        '201':
          description: created
  /orders/{id}:
    get:
      responses:
        '200':
          description: ok
"""
ASYNCAPI_2 = """asyncapi: 2.6.0
info:
  title: Orders
  version: 0.1.0
channels:
  orders.created:
    publish:
      operationId: publishOrderCreated
"""
ASYNCAPI_3 = """asyncapi: 3.0.0
info:
  title: Orders
  version: 0.1.0
channels:
  orderCreated:
    address: orders/created
operations:
  sendOrderCreated:
    action: send
    channel:
      $ref: '#/channels/orderCreated'
"""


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


def _spec(root: Path, participants=PARTICIPANTS, flow=FLOW, contract: str = OPENAPI, newline: str = "\n",
          old: bool = False) -> Path:
    """`knowledge/architecture/interfaces/orders.md` from the template with these rows (None keeps the placeholder)
    and this contract. `old`: without the participants, flow and diagram sections (a spec from before them)."""
    path = root / "knowledge" / "architecture" / "interfaces" / "orders.md"
    if not path.is_file():
        created, _ = create_arch_artifact(root, "interface-spec", TEMPLATES / "architecture", NOW, slug="orders")
        assert created == path
        _spec.template = path.read_text(encoding="utf-8")
    text = _spec.template
    for section, rows in (("participants", participants), ("flow", flow)):
        if rows is not None:
            text = _section_rows(text, section, rows)
    text = re.sub(r"```yaml\n.*?```", lambda m: f"```yaml\n{contract}```", text, count=1, flags=re.S)
    if old:
        text = re.sub(r"<!-- section: participants -->.*?(?=<!-- section: contract -->)", "", text, flags=re.S)
    path.write_bytes(text.replace("\n", newline).encode("utf-8"))
    return path


def _failed(results: list[CheckResult]) -> list[CheckResult]:
    return [r for r in results if r.status is CheckStatus.FAILED]


def _of(results: list[CheckResult], check_id: str) -> list[CheckResult]:
    return [r for r in results if r.check_id == check_id]


def _section(text: str, section: str) -> str:
    m = re.search(rf"<!-- section: {section} -->(.*?)(?=<!-- section:|\Z)", text, re.DOTALL)
    assert m, section
    return m.group(1)


def _diagram(path: Path, root: Path) -> dh.HostDiagram:
    art = parse_artifact(path)
    [hd] = dh.adapter_for(art).diagrams(art, root)
    return hd


def _checks(path: Path, root: Path) -> list[CheckResult]:
    art = parse_artifact(path)
    return dh.adapter_for(art).checks(art, root)


def _current(path: Path, root: Path) -> list[CheckResult]:
    return dh.section_current(parse_artifact(path), root)


def _line(path: Path, needle: str) -> int:
    return next(i for i, line in enumerate(path.read_text(encoding="utf-8").split("\n"), 1) if needle in line)


def _generated(root: Path) -> list[str]:
    folder = root / "knowledge" / "architecture" / "interfaces"
    return sorted(p.name for p in folder.iterdir() if p.name != "orders.md")


def test_sequence_from_flow(tmp_path):
    path = _spec(tmp_path)
    hd = _diagram(path, tmp_path)
    assert (hd.key, hd.diagram.type, hd.split_audience, hd.section) == ("interface", "sequence", True, "diagram")
    assert hd.files_base == path.parent / "orders"
    d = hd.diagram
    assert [(n.id, n.kind, n.name, n.audience) for n in d.nodes] == [
        ("ROLE-001", "actor", "Customer", "all"),
        ("SYS-001", "system", "Web shop", "all"),
        ("SYS-002", "system", "Order service", "all"),  # the provider is a system lifeline
    ]
    assert [(e.order, e.src, e.dst, e.label, e.data, e.audience) for e in d.edges] == [
        ("1", "ROLE-001", "SYS-001", "Places an order", "order form", "all"),
        ("2", "SYS-001", "SYS-002", "createOrder", "order", "all"),
        ("3", "SYS-002", "SYS-001", "201 Created", "order id", "all"),
        ("4", "SYS-001", "SYS-002", "GET /orders/{id}", "order id", "all"),
    ]
    assert (hd.refs["SYS-002"].section, hd.refs["SYS-002"].row_id) == ("participants", "SYS-002")
    edge = hd.refs["edge:SYS-001->SYS-002#2"]
    assert (edge.section, edge.row_id, edge.line) == ("flow", "4", _line(path, "GET /orders/{id} |"))

    results = dh.render_host(path, tmp_path)
    assert not _failed(results), results
    assert [r.status for r in _of(results, "diagram.contract-operation")] == [CheckStatus.PASSED]
    assert _generated(tmp_path) == ["orders.business.drawio", "orders.business.mmd", "orders.tech.drawio",
                                    "orders.tech.mmd"]
    marker = "knowledge/architecture/interfaces/orders.md#interface"
    section = _section(path.read_text(encoding="utf-8"), "diagram")
    assert section.count(f"```mermaid\n%% zavisha-host: {marker}\n") == 2
    business = (path.parent / "orders.business.mmd").read_text(encoding="utf-8")
    tech = (path.parent / "orders.tech.mmd").read_text(encoding="utf-8")
    assert business.split("\n")[0] == f"%% zavisha-host: {marker}" and "\r" not in business
    assert "sequenceDiagram" in business and "actor ROLE-001 as Customer" in business
    assert "participant SYS-002 as Order service" in business
    assert "SYS-001->>SYS-002: createOrder\n" in business  # the business view hides the data
    assert "SYS-001->>SYS-002: createOrder (order)" in tech
    assert f"```mermaid\n{business}```" in section
    assert ET.fromstring((path.parent / "orders.tech.drawio").read_bytes()).get("zavisha-host") == marker
    assert [r.status for r in _current(path, tmp_path)] == [CheckStatus.PASSED]


def test_two_providers_fail(tmp_path):
    participants = PARTICIPANTS + ["| SYS-003 | provider | Billing | S-001 |"]
    path = _spec(tmp_path, participants=participants)
    before = path.read_bytes()
    results = dh.render_host(path, tmp_path)
    bad = _failed(results)
    assert [r.check_id for r in bad] == ["diagram.provider"] and "SYS-002" in bad[0].message \
        and "SYS-003" in bad[0].message
    assert path.read_bytes() == before and _generated(tmp_path) == []  # a structural error: nothing written
    assert _current(path, tmp_path)[0].status is CheckStatus.UNVERIFIED  # suggested: a warning


def test_no_provider_with_flow_fails(tmp_path):
    participants = [p.replace("| provider |", "| system |") for p in PARTICIPANTS]
    bad = _failed(dh.render_host(_spec(tmp_path, participants=participants), tmp_path))
    assert [r.check_id for r in bad] == ["diagram.provider"] and "no provider" in bad[0].message


def test_no_provider_without_flow_is_fine(tmp_path):
    participants = [p.replace("| provider |", "| system |") for p in PARTICIPANTS]
    path = _spec(tmp_path, participants=participants, flow=[])
    assert _of(_checks(path, tmp_path), "diagram.provider") == []
    assert not _failed(dh.render_host(path, tmp_path))


def test_message_names_operation_id(tmp_path):
    flow = ["| 1 | SYS-001 | SYS-002 | calls `createOrder` with the cart | order | S-001 |"]
    [result] = _of(_checks(_spec(tmp_path, flow=flow), tmp_path), "diagram.contract-operation")
    assert result.status is CheckStatus.PASSED


def test_message_names_method_path(tmp_path):
    flow = ["| 1 | SYS-001 | SYS-002 | get /orders/{id} (poll) | order id | S-001 |"]
    [result] = _of(_checks(_spec(tmp_path, flow=flow), tmp_path), "diagram.contract-operation")
    assert result.status is CheckStatus.PASSED


@pytest.mark.parametrize("message", [
    "createOrders",  # not the operationId: a longer word
    "POST /orders/{id}",  # the path has no POST
    "GET /orders",  # /orders has no GET
    "Asks for the order",
])
def test_unknown_operation_is_warning(tmp_path, message):
    flow = FLOW[:1] + [f"| 2 | SYS-001 | SYS-002 | {message} | order | S-001 |"]
    path = _spec(tmp_path, flow=flow)
    results = dh.render_host(path, tmp_path)
    [warning] = _of(results, "diagram.contract-operation")
    assert warning.status is CheckStatus.UNVERIFIED and message in warning.message
    assert warning.location.endswith(f":{_line(path, f'| {message} |')}")
    assert not _failed(results) and _generated(tmp_path)  # a warning: the diagram is still drawn
    _config(tmp_path, "required")  # a warning also under required
    [warning] = _of(dh.render_host(path, tmp_path), "diagram.contract-operation")
    assert warning.status is CheckStatus.UNVERIFIED


def test_messages_from_the_provider_are_not_checked(tmp_path):
    flow = ["| 1 | SYS-002 | SYS-001 | Order created | order id | S-001 |"]
    assert _of(_checks(_spec(tmp_path, flow=flow), tmp_path), "diagram.contract-operation") == []


@pytest.mark.parametrize("version, message, ok", [
    ("2", "publishOrderCreated", True),  # 2.x: an operationId
    ("2", "publish to orders.created", True),  # 2.x: a channel name
    ("2", "orders.created.v2", False),
    ("3", "sendOrderCreated", True),  # 3.x: an operation key
    ("3", "orderCreated event", True),  # 3.x: a channel key
    ("3", "to orders/created", True),  # 3.x: a channel address
    ("3", "orders/updated", False),
])
def test_asyncapi_operation_names(tmp_path, version, message, ok):
    contract = {"2": ASYNCAPI_2, "3": ASYNCAPI_3}[version]
    flow = [f"| 1 | SYS-001 | SYS-002 | {message} | order | S-001 |"]
    [result] = _of(_checks(_spec(tmp_path, flow=flow, contract=contract), tmp_path), "diagram.contract-operation")
    assert result.status is (CheckStatus.PASSED if ok else CheckStatus.UNVERIFIED)


def test_unparsable_contract_names_no_operation(tmp_path):
    flow = ["| 1 | SYS-001 | SYS-002 | createOrder | order | S-001 |"]
    [result] = _of(_checks(_spec(tmp_path, flow=flow, contract="openapi: [unclosed\n"), tmp_path),
                   "diagram.contract-operation")
    assert result.status is CheckStatus.UNVERIFIED


def test_no_flow_is_no_data_yet(tmp_path):
    path = _spec(tmp_path, flow=[])
    results = dh.render_host(path, tmp_path)
    assert not _failed(results), results
    assert _generated(tmp_path) == []
    section = _section(path.read_text(encoding="utf-8"), "diagram")
    assert dh.NO_DATA in section and "```mermaid" not in section
    assert [r.status for r in _current(path, tmp_path)] == [CheckStatus.PASSED]


def test_template_is_current_as_shipped(tmp_path):
    path, _ = create_arch_artifact(tmp_path, "interface-spec", TEMPLATES / "architecture", NOW, slug="orders")
    before = path.read_bytes()
    assert _checks(path, tmp_path) == []  # placeholder rows are no data
    assert [r.status for r in _current(path, tmp_path)] == [CheckStatus.PASSED]
    assert not _failed(dh.render_host(path, tmp_path))
    assert path.read_bytes() == before


def test_old_spec_without_new_sections(tmp_path):
    """An interface spec from before participants and flow: the architect checks are as before; the missing diagram
    section is the diagrams.sections finding (a warning), and the check adds it with No data yet."""
    path = _spec(tmp_path, old=True)
    art = parse_artifact(path)
    assert "participants" not in art.sections and "diagram" not in art.sections
    assert not _failed(check_arch_artifact(art, tmp_path, "en"))
    [stale] = _current(path, tmp_path)
    assert stale.status is CheckStatus.UNVERIFIED and "diagram section (missing)" in stale.message
    assert not _failed(dh.render_host(path, tmp_path))
    assert dh.NO_DATA in _section(path.read_text(encoding="utf-8"), "diagram")
    assert [r.status for r in _current(path, tmp_path)] == [CheckStatus.PASSED]


def test_off_renders_and_reports_nothing(tmp_path):
    _config(tmp_path, "off")
    path = _spec(tmp_path, participants=PARTICIPANTS + ["| SYS-003 | provider | Billing | S-001 |"])
    before = path.read_bytes()
    assert dh.render_host(path, tmp_path) == [] and _current(path, tmp_path) == []
    assert path.read_bytes() == before and _generated(tmp_path) == []
    arch_ids = {r.check_id for r in check_arch_artifact(parse_artifact(path), tmp_path, "en")}
    assert not {i for i in arch_ids if i.startswith("diagram.")}  # the architect checks add no diagram finding


@pytest.mark.parametrize("row, needle", [
    ("| SYS-003 | consumer | Billing | S-001 |", "Kind 'consumer'"),
    ("| ROLE-002 | system | Clerk | S-001 |", "SYS-"),
    ("| SYS-003 | actor | Billing | S-001 |", "ROLE- or ACT-"),
    ("| SYS-001 | system | Web shop again | S-001 |", "twice"),
])
def test_participant_rows_are_checked(tmp_path, row, needle):
    path = _spec(tmp_path, participants=PARTICIPANTS + [row])
    bad = _failed(_checks(path, tmp_path))
    assert [r.check_id for r in bad] == ["diagram.participant"] and needle in bad[0].message
    assert bad[0].location.endswith(f":{_line(path, row)}")


def test_flow_to_unknown_participant_fails(tmp_path):
    flow = FLOW + ["| 5 | SYS-001 | SYS-009 | createOrder | order | S-001 |"]
    path = _spec(tmp_path, flow=flow)
    bad = _failed(dh.render_host(path, tmp_path))
    assert [r.check_id for r in bad] == ["diagram.flow-endpoint"] and "SYS-009" in bad[0].message
    assert _generated(tmp_path) == []


def test_message_order_is_a_model_finding(tmp_path):
    flow = [FLOW[0], FLOW[1].replace("| 2 |", "| 3 |")]
    path = _spec(tmp_path, flow=flow)
    results = dh.render_host(path, tmp_path)  # suggested: a warning, the diagram is not drawn
    assert not _failed(results) and CheckStatus.UNVERIFIED in {r.status for r in _of(results, "diagram.message-order")}
    assert dh.NOT_DRAWN in _section(path.read_text(encoding="utf-8"), "diagram")
    _config(tmp_path, "required")
    assert _of(_failed(dh.render_host(path, tmp_path)), "diagram.message-order")


def test_participants_cite_ids_without_defining_them(tmp_path):
    """SYS-001 is defined in knowledge/architecture.md; the participants row cites it (no second definition)."""
    _spec(tmp_path)
    arch = tmp_path / "knowledge" / "architecture.md"
    arch.parent.mkdir(parents=True, exist_ok=True)
    arch.write_text("---\nlayer: architecture\n---\n\n<!-- section: systems -->\n| ID | Name |\n|----|------|\n"
                    "| SYS-001 | Web shop |\n| SYS-002 | Order service |\n", encoding="utf-8")
    assert [r.status for r in check_unique_ids(tmp_path / "knowledge")] == [CheckStatus.PASSED]


def test_reordered_drawio_messages_are_stale(tmp_path):
    """The message order is content: a .drawio whose messages were swapped is stale, not current."""
    path = _spec(tmp_path, flow=FLOW[:2])
    dh.render_host(path, tmp_path)
    drawio = path.parent / "orders.tech.drawio"
    text = drawio.read_text(encoding="utf-8")
    ys = re.findall(r'<mxPoint x="\d+" y="(\d+)"', text)
    assert len(set(ys)) == 2
    first, second = sorted(set(ys), key=int)
    swapped = text.replace(f'y="{first}"', 'y="TMP"').replace(f'y="{second}"', f'y="{first}"') \
        .replace('y="TMP"', f'y="{second}"')
    drawio.write_text(swapped, encoding="utf-8", newline="\n")
    [stale] = _current(path, tmp_path)
    assert stale.status is CheckStatus.UNVERIFIED and "orders.tech.drawio" in stale.message


def test_two_runs_write_identical_files_and_keep_crlf(tmp_path):
    path = _spec(tmp_path, newline="\r\n")
    dh.render_host(path, tmp_path)
    raw = path.read_bytes()
    assert b"\r\n" in raw and b"\n" not in raw.replace(b"\r\n", b"")
    files = {p: p.read_bytes() for p in path.parent.iterdir() if p != path}
    assert all(b"\r" not in content for content in files.values())
    dh.render_host(path, tmp_path)
    assert path.read_bytes() == raw
    assert {p: p.read_bytes() for p in path.parent.iterdir() if p != path} == files
