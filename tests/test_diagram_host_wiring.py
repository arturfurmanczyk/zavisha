"""The host diagrams wired into the check scripts and the gates: `analyst_check.py` and `architect_check.py` draw a host
file after its own checks pass (`knowledge/domain.md` too, when named); B1 and `approve.py` only check
(`diagram.section-current`), they never draw. An old project keeps passing every gate it passed before."""
from __future__ import annotations

import importlib.util
import os
import re
import shutil
import subprocess
import time
from datetime import date, datetime
from pathlib import Path

import pytest

import test_diagram_host_concept as tc
from zavisha_core import bpmn
from zavisha_core import diagram_host as dh
from zavisha_core.analysis_spec import create_artifact
from zavisha_core.approval import _gate_state, approve
from zavisha_core.architecture_spec import create_arch_artifact
from zavisha_core.gates import run_b1, run_gate
from zavisha_core.results import CheckResult, CheckStatus

REPO = Path(__file__).resolve().parents[1]
KNOWLEDGE = REPO / "plugins" / "zavisha" / "templates" / "knowledge"
ANALYSIS = REPO / "plugins" / "analyst" / "templates" / "analysis"
ARCHITECTURE = REPO / "plugins" / "architect" / "templates" / "architecture"
OPENSPEC = REPO / "tests" / "fixtures" / "openspec-project" / "openspec"
SCRIPTS = {"analyst": REPO / "plugins" / "analyst" / "scripts" / "analyst_check.py",
           "architect": REPO / "plugins" / "architect" / "scripts" / "architect_check.py"}
TODAY = date(2026, 3, 1)  # before the templates' review_by
NOW = datetime(2026, 3, 1, 10, 0)
SECTION = dh.SECTION_CHECK

FLOW = [
    "| S1 | start | Ticket arrives | ROLE-001 | S2 | ASSUMPTION |",
    "| S2 | task | Review | ROLE-001 | S3 | ASSUMPTION |",
    "| S3 | end | Done | ROLE-001 |  | ASSUMPTION |",
]
GLOSSARY = ["| TERM-001 | Order | A confirmed purchase by one customer | ASSUMPTION |",
            "| TERM-002 | Customer | A person who buys | ASSUMPTION |"]
RELATIONS = ["| TERM-002 | places | TERM-001 | 1 : 0..* | ASSUMPTION |"]
CONTAINERS = ["| CNT-001 | Web shop | Java | Sells to customers | SYS-001 | ASSUMPTION A-001 |",
              "| CNT-002 | Orders DB | PostgreSQL 16 | Keeps orders | SYS-001 | ASSUMPTION A-001 |"]
ACTORS = ["| ACT-001 | person | Customer | ASSUMPTION A-001 |"]
CONCEPT_RELATIONS = ["| ACT-001 | CNT-001 | Places orders | order | personal | HTTPS | ASSUMPTION A-001 |",
                     "| CNT-001 | CNT-002 | Writes orders | order rows | personal | JDBC | ASSUMPTION A-001 |"]
HAND_WRITTEN = ("\n## Diagram\n\nOne Mermaid diagram of the containers and their relations.\n\n```mermaid\n"
                "flowchart LR\n  CNT-001[Web shop] --> CNT-002[(Orders DB)]\n```\n\n")


@pytest.fixture(autouse=True)
def _no_pictures(monkeypatch):
    """No test starts a real draw.io or mermaid-cli found on this computer."""
    monkeypatch.setattr(dh, "_renderer", lambda root: None)


def _cli(name: str):
    spec = importlib.util.spec_from_file_location(f"{name}_check", SCRIPTS[name])
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _config(root: Path, sections: str | None = None) -> None:
    cfg = root / ".zavisha" / "config.yml"
    cfg.parent.mkdir(parents=True, exist_ok=True)
    body = "language: en\n"
    if sections is not None:
        body += f'diagrams:\n  sections: "{sections}"\n'
    cfg.write_text(body, encoding="utf-8")


def _drop(text: str, *sections: str) -> str:
    """`text` without these sections (a host file from before they existed)."""
    for section in sections:
        text, n = re.subn(rf"<!-- section: {section} -->.*?(?=<!-- section:|\Z)", "", text, count=1, flags=re.S)
        assert n == 1, section
    return text


def _rows(text: str, section: str, rows: list[str]) -> str:
    """`text` with the first table row of `section` (the template's sample row) replaced by `rows`."""
    lines = text.split("\n")
    start = next(i for i, line in enumerate(lines) if f"<!-- section: {section} -->" in line)
    i = next(n for n in range(start, len(lines)) if lines[n].startswith("| ") and not lines[n].startswith("|--")
             and n > start and lines[n - 1].startswith("|--"))
    lines[i:i + 1] = rows
    return "\n".join(lines)


def _set(text: str, section: str, body: str) -> str:
    new, n = re.subn(rf"(<!-- section: {section} -->)(.*?)(?=<!-- section:)", lambda m: m.group(1) + body, text,
                     count=1, flags=re.S)
    assert n == 1, section
    return new


def _edit(path: Path, change) -> Path:
    path.write_text(change(path.read_text(encoding="utf-8")), encoding="utf-8", newline="\n")
    return path


def _git(root: Path, *args: str) -> None:
    subprocess.run(["git", "-C", str(root), "-c", "user.name=t", "-c", "user.email=t@example.com", *args],
                   check=True, capture_output=True, text=True, encoding="utf-8")


def _fresh(root: Path) -> None:
    """Every knowledge file due for review far ahead (the check scripts lint with today's date)."""
    for path in (root / "knowledge").rglob("*.md"):
        _edit(path, lambda t: t.replace("review_by: 2026-07-01", "review_by: 2099-01-01"))


def _bad(results: list[CheckResult]) -> list[CheckResult]:
    return [r for r in results if r.status in (CheckStatus.FAILED, CheckStatus.ERROR)]


def _ids(results: list[CheckResult], check_id: str) -> list[CheckResult]:
    return [r for r in results if r.check_id == check_id]


# --- an old project -----------------------------------------------------------------------------------

def old_project(root: Path, approved: tuple[str, ...] = ()) -> dict[str, Path]:
    """A project as it stood before the diagram default sections: the gate fixture (knowledge templates and the
    OpenSpec project), no `diagrams` key, and host files in their old shape: `domain.md` without `relations` and the
    generated diagram sections, an as-is without `data-flows`/`boundaries`/`diagram`, a solution concept with a
    hand-written diagram, an interface spec without `participants`/`flow`/`diagram`, a process model whose Source
    column is empty (with its BPMN, as `process_model.py` wrote it). The files named in `approved` (keys of the
    returned dict) are approved by Ann. Committed to git."""
    shutil.copytree(KNOWLEDGE, root / "knowledge")
    shutil.copytree(OPENSPEC, root / "openspec")
    _config(root)
    domain = _edit(root / "knowledge" / "domain.md",
                   lambda t: _drop(t, "relations", "domain-model-diagram", "state-diagrams"))
    proc, _ = create_artifact(root, "process-model", ANALYSIS, TODAY, proc_id="PROC-001")
    _edit(proc, lambda t: _rows(t, "flow", [re.sub(r"\| ASSUMPTION \|$", "|  |", r) for r in FLOW]))
    assert not _bad(bpmn.render(proc, root))
    asis, _ = create_arch_artifact(root, "as-is-architecture", ARCHITECTURE, TODAY)
    _edit(asis, lambda t: _drop(t, "data-flows", "boundaries", "diagram"))
    concept, _ = create_arch_artifact(root, "solution-concept", ARCHITECTURE, TODAY, slug="shop")
    (root / "src" / "shop").mkdir(parents=True)
    containers = [r.replace("ASSUMPTION A-001", "src/shop/") for r in CONTAINERS]
    _edit(concept, lambda t: _set(_rows(_drop(t, "actors", "relations"), "containers", containers), "diagram",
                                  HAND_WRITTEN))
    interface, _ = create_arch_artifact(root, "interface-spec", ARCHITECTURE, TODAY, slug="payments")
    _edit(interface, lambda t: _drop(t, "participants", "flow", "diagram"))
    files = {"domain": domain, "proc": proc, "asis": asis, "concept": concept, "interface": interface}
    for name in approved:
        _edit(files[name], lambda t: t.replace("status: draft", "status: approved\nverified_by: Ann", 1)
              .replace("owner: TBD", "owner: Ann", 1).replace("sources: []", 'sources: ["interview"]', 1))
    _fresh(root)
    _git(root, "init", "-b", "main")
    _git(root, "add", "-A")
    _git(root, "commit", "-m", "old project")
    return files


def _open(results: list[CheckResult]) -> set[tuple[str, str, str]]:
    """(check id, status, file name) of every result that is not passed or skipped."""
    out = set()
    for r in results:
        if r.status in (CheckStatus.PASSED, CheckStatus.SKIPPED):
            continue
        out.add((r.check_id, r.status.value, Path(re.sub(r"(:\d+)+$", "", r.location or "")).name))
    return out


HOSTS = ("PROC-001-model.md", "as-is.md", "domain.md", "payments.md", "shop.md")


def test_old_project_passes_gates(tmp_path):
    """Review Focus 1. The same project at the branch base gives no FAILED, ERROR or UNVERIFIED result in B1 or
    either check script (see the task report). Here nothing FAILED or ERROR either, before and after the check
    scripts draw, and the only new results are the warnings pinned below. The adapters' own structural checks
    (FAILED in every mode) stay silent on the old files."""
    root = tmp_path / "p"
    files = old_project(root)
    warn = "unverified"
    assert _open(run_b1(root, None, None, today=TODAY)) == {(SECTION, warn, name) for name in HOSTS}
    for host in files.values():  # the adapters' own structural checks: FAILED in every mode but `off`
        art = dh.parse_artifact(host)
        own = dh.adapter_for(art).checks(art, root)
        assert not _bad(own), (host.name, _bad(own))
    analyst, architect = _cli("analyst"), _cli("architect")
    # the old flow rows have an empty Source: drawn, one warning per row naming its step
    assert _open(analyst.run(root)) == {("diagram.source", warn, "PROC-001-model.md")}
    assert _open(analyst.run(root, [files["domain"]])) == set()
    # the hand-written concept diagram is kept (no relations): a warning in every mode but `off`
    assert _open(architect.run(root)) == {(SECTION, warn, "shop.md")}
    assert _open(architect.run(root, [files["domain"]])) == set()
    assert (root / "knowledge" / "analysis" / "processes" / "PROC-001.mmd").is_file()
    assert not (root / "knowledge" / "domain-diagrams").exists()  # no states, no relations: no data yet
    assert "<!-- section: state-diagrams -->" in files["domain"].read_text(encoding="utf-8")
    assert files["concept"].read_text(encoding="utf-8").count(HAND_WRITTEN) == 1  # kept byte for byte
    assert _open(run_b1(root, None, None, today=TODAY)) == {(SECTION, warn, "shop.md")}


def test_old_project_approved_hosts_not_redrawn(tmp_path):
    """Final review C1. An approved host is never rewritten: not the file, not its generated files. The check
    scripts report `diagram.render` as a warning instead, `diagram.section-current` keeps its usual warning, and
    B1 still passes `b1.version-bump` (an approved version changed without a new version)."""
    root = tmp_path / "p"
    approved = ("domain", "asis", "interface")
    files = old_project(root, approved)
    before = {name: files[name].read_bytes() for name in approved}
    listed = set(root.rglob("*"))
    warn = "unverified"
    assert not _bad(run_b1(root, None, None, today=TODAY))
    analyst, architect = _cli("analyst"), _cli("architect")
    domain = analyst.run(root, [files["domain"]])
    assert not _bad(domain)
    assert _open(domain) == {("diagram.render", warn, "domain.md"), (SECTION, warn, "domain.md")}
    assert "is approved: make a new draft version" in _ids(domain, "diagram.render")[0].message
    found = _open(architect.run(root))
    assert {("diagram.render", warn, "as-is.md"), ("diagram.render", warn, "payments.md"),
            (SECTION, warn, "as-is.md"), (SECTION, warn, "payments.md")} <= found
    assert not {f for f in found if f[0] == "diagram.render" and f[2] not in ("as-is.md", "payments.md")}
    for name in approved:
        assert files[name].read_bytes() == before[name], name
    new = {p for p in set(root.rglob("*")) - listed if p.is_file()}
    assert not [p for p in new if p.name.startswith(("domain", "as-is", "payments"))], new
    assert not (root / "knowledge" / "domain-diagrams").exists()
    after = run_b1(root, None, None, today=TODAY)
    assert not _bad(after), _bad(after)
    bumps = {Path(r.location).name: r for r in _ids(after, "b1.version-bump")}
    for name in ("domain.md", "as-is.md", "payments.md"):
        assert bumps[name].status is CheckStatus.PASSED and "approved 0.1 unchanged" in bumps[name].message, name


def test_approved_host_under_off_reports_nothing(tmp_path):
    """Under `diagrams.sections: off` an approved host gives no drawing result at all."""
    root = tmp_path / "p"
    files = old_project(root, ("domain",))
    _config(root, "off")
    before = files["domain"].read_bytes()
    assert dh.render_host(files["domain"], root) == []
    assert files["domain"].read_bytes() == before


@pytest.mark.parametrize("stale", ["tables changed", "not drawn"])
def test_stale_generated_concept_section_keeps_the_gate_passed(tmp_path, stale):
    """Final review, Minor 1. Under `suggested` a stale or not-drawn generated concept section is reported by the
    advisory `diagram.section-current` alone: `arch.diagram` adds no warning, so the gate state is `passed`."""
    root = tmp_path / "p"
    files = old_project(root)
    files["concept"].unlink()  # the concept of test_diagram_host_concept, drawn from its tables
    concept = tc._concept(root)
    for folder in ("shop", "db"):
        (root / "src" / folder).mkdir(parents=True, exist_ok=True)
    assert not _bad(dh.render_host(concept, root))
    _edit(concept, lambda t: t.replace("owner: TBD", "owner: Ann", 1).replace("sources: []", 'sources: ["interview"]', 1)
          .replace("review_by: 2026-07-01", "review_by: 2099-01-01"))
    if stale == "tables changed":  # the tables change and the check script has not drawn them again
        _edit(concept, lambda t: t.replace("| Web shop |", "| Storefront |", 1))
    else:  # the body the check script writes when the tables do not make a valid diagram
        body = dh._section_body("diagram", [], [])[:-1] + f"\n{dh.NOT_DRAWN}\n\n"
        _edit(concept, lambda t: _set(t, "diagram", body))
    assert dh.generated_current(dh.parse_artifact(concept), root, "diagram") is False
    os.utime(concept, (time.time() - 3600, time.time() - 3600))
    gate = run_gate(root, concept, "short")
    assert not _bad(gate), _bad(gate)
    assert [r.status for r in _ids(gate, SECTION)] == [CheckStatus.UNVERIFIED]
    assert [r.status for r in _ids(gate, "arch.diagram")] == [CheckStatus.PASSED]
    rel = concept.resolve().relative_to(root.resolve()).as_posix()
    assert _gate_state(root, rel, False, concept.read_bytes())[0] == "passed"


def test_old_project_hosts_approve_after_gate(tmp_path):
    """Gate then approve each old host file: the gate state is `passed` (an advisory `diagram.section-current`
    warning is not a missing verdict) and `approve.py` exits 0, also for the concept whose hand-written diagram
    keeps that warning for good. Nothing is drawn."""
    root = tmp_path / "p"
    files = old_project(root)
    spec = importlib.util.spec_from_file_location("approve_cli", REPO / "plugins" / "zavisha" / "scripts" / "approve.py")
    cli = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(cli)
    for name, host in files.items():
        _edit(host, lambda t: t.replace("owner: TBD", "owner: Ann", 1).replace("sources: []", 'sources: ["interview"]', 1))
        os.utime(host, (time.time() - 3600, time.time() - 3600))  # not just edited: no `approval.fast` note
        gate = run_gate(root, host, "short")
        assert not _bad(gate), (name, _bad(gate))
        assert [r.status for r in _ids(gate, SECTION)] == [CheckStatus.UNVERIFIED], name
        rel = host.resolve().relative_to(root.resolve()).as_posix()
        assert _gate_state(root, rel, False, host.read_bytes())[0] == "passed", name
        assert cli.main([str(host), "--by", "Ann"]) == 0, name
    assert not list(root.rglob("*.mmd")) and not list(root.rglob("*.drawio"))


# --- the check scripts draw ---------------------------------------------------------------------------

def _domain(root: Path) -> Path:
    shutil.copytree(KNOWLEDGE, root / "knowledge", dirs_exist_ok=True)
    _fresh(root)
    path = root / "knowledge" / "domain.md"
    return _edit(path, lambda t: _rows(_rows(t, "glossary", GLOSSARY), "relations", RELATIONS))


@pytest.mark.parametrize("script", ["analyst", "architect"])
def test_analyst_check_renders_domain(tmp_path, script):
    """Both plugins ship `domain.md`: either script draws it when it is named, after the knowledge lint."""
    _config(tmp_path)
    path = _domain(tmp_path)
    results = _cli(script).run(tmp_path, [path])
    model = tmp_path / "knowledge" / "domain-diagrams" / "domain-model.mmd"
    assert model.is_file() and model.read_text(encoding="utf-8").startswith("%% zavisha-host: knowledge/domain.md")
    assert "```mermaid\n%% zavisha-host: knowledge/domain.md#domain-model" in path.read_text(encoding="utf-8")
    assert [r.status for r in _ids(results, SECTION)] == [CheckStatus.PASSED]  # once, after drawing
    assert any(r.check_id == "diagram.render" and r.status is CheckStatus.PASSED for r in results)
    assert any(r.check_id.startswith("knowledge.") for r in results)
    assert not _bad(results), _bad(results)


def test_domain_not_drawn_when_its_lint_fails(tmp_path):
    _config(tmp_path)
    path = _edit(_domain(tmp_path), lambda t: t.replace("review_by: 2099-01-01", "review_by: 2020-01-01", 1))
    results = _cli("analyst").run(tmp_path, [path])
    assert _bad(results)
    assert not (tmp_path / "knowledge" / "domain-diagrams").exists()
    assert len(_ids(results, SECTION)) == 1


def _concept(root: Path, relations=CONCEPT_RELATIONS) -> Path:
    path, _ = create_arch_artifact(root, "solution-concept", ARCHITECTURE, TODAY, slug="shop")
    return _edit(path, lambda t: _set(_rows(_rows(_rows(t, "containers", CONTAINERS), "actors", ACTORS),
                                            "relations", relations), "diagram", HAND_WRITTEN))


def test_architect_check_renders_concept(tmp_path):
    """The hand-written section of a concept with relations is replaced by the generated one; the results describe
    the file as the script leaves it (no 'will be generated' warning, `diagram.section-current` once, passed)."""
    _config(tmp_path)
    path = _concept(tmp_path)
    results = _cli("architect").run(tmp_path, [path])
    base = path.parent / "shop"
    assert all(base.with_name(f"shop.{a}.{x}").is_file() for a in ("business", "tech") for x in ("mmd", "drawio"))
    text = path.read_text(encoding="utf-8")
    assert HAND_WRITTEN not in text and "%% zavisha-host: knowledge/architecture/concepts/shop.md#concept" in text
    assert [r.status for r in _ids(results, SECTION)] == [CheckStatus.PASSED]
    assert [r.status for r in _ids(results, "arch.diagram")] == [CheckStatus.PASSED]
    assert not _bad(results), _bad(results)
    again = _cli("architect").run(tmp_path, [path])
    assert path.read_text(encoding="utf-8") == text
    assert [r.status for r in _ids(again, SECTION)] == [CheckStatus.PASSED]


def test_check_script_does_not_draw_when_type_checks_fail(tmp_path):
    _config(tmp_path)
    path = _concept(tmp_path)
    _edit(path, lambda t: t.replace("| CNT-002 | Orders DB | PostgreSQL 16 | Keeps orders | SYS-001 | ASSUMPTION A-001 |",
                                    "| CNT-002 | Orders DB | PostgreSQL 16 | Keeps orders | SYS-001 | hearsay |"))
    results = _cli("architect").run(tmp_path, [path])
    assert any(r.check_id == "arch.source" and r.status is CheckStatus.FAILED for r in results)
    assert not list(path.parent.glob("shop.*.*"))
    assert HAND_WRITTEN in path.read_text(encoding="utf-8")
    assert [r.status for r in _ids(results, SECTION)] == [CheckStatus.UNVERIFIED]


def _proc(root: Path, rows=FLOW) -> Path:
    path, _ = create_artifact(root, "process-model", ANALYSIS, TODAY, proc_id="PROC-001")
    _edit(path, lambda t: _rows(t, "flow", rows))
    bpmn.render(path, root)
    return path


def test_analyst_check_renders_process_model(tmp_path):
    _config(tmp_path)
    path = _proc(tmp_path)
    results = _cli("analyst").run(tmp_path)
    assert (path.parent / "PROC-001.mmd").is_file() and (path.parent / "PROC-001.drawio").is_file()
    assert [r.status for r in _ids(results, SECTION)] == [CheckStatus.PASSED]
    assert not _bad(results), _bad(results)


def test_flow_failure_reported_once(tmp_path):
    """The process adapter's own checks repeat the `bpmn.*` failures of the type checks: each is reported once."""
    _config(tmp_path, "required")
    path = _proc(tmp_path, FLOW[:2] + ["| S3 | end | Done | ROLE-001 | S9 | ASSUMPTION |"])
    results = _cli("analyst").run(tmp_path, [path])
    failed = [(r.check_id, r.message, r.location) for r in results if r.status is CheckStatus.FAILED
              and r.check_id.startswith("bpmn.")]
    assert failed and len(failed) == len(set(failed)), failed
    assert not (path.parent / "PROC-001.mmd").exists()
    assert len(_ids(results, SECTION)) == 1


def test_off_draws_and_reports_nothing(tmp_path):
    """`diagrams.sections: off`: nothing drawn, no `diagram.*` result, and `arch.diagram` says nothing about a
    generated section that is not drawn."""
    _config(tmp_path, "off")
    path = _concept(tmp_path)
    not_drawn = dh._section_body("diagram", [], [])[:-1] + f"\n{dh.NOT_DRAWN}\n\n"
    _edit(path, lambda t: _set(t, "diagram", not_drawn))
    snapshot = path.read_bytes()
    results = _cli("architect").run(tmp_path, [path])
    assert path.read_bytes() == snapshot and not list(path.parent.glob("shop.*.*"))
    assert not [r for r in results if r.check_id.startswith("diagram.")], results
    assert [r.status for r in _ids(results, "arch.diagram")] == [CheckStatus.PASSED]
    domain = _domain(tmp_path)
    results = _cli("analyst").run(tmp_path, [domain])
    assert not (tmp_path / "knowledge" / "domain-diagrams").exists()
    assert not [r for r in results if r.check_id.startswith("diagram.")]


# --- the gates only check -----------------------------------------------------------------------------

def test_approve_does_not_render(tmp_path):
    """B1 (through `run_gate`) and `approve` report `diagram.section-current` and write no diagram."""
    root = tmp_path
    _config(root)
    proc = _proc(root)
    domain = _domain(root)
    _git(root, "init", "-b", "main")
    _git(root, "add", "-A")
    _git(root, "commit", "-m", "c")
    _edit(proc, lambda t: t.replace("owner: TBD", "owner: Ann", 1).replace("sources: []", 'sources: ["interview"]', 1))
    texts = {p: p.read_bytes() for p in (proc, domain)}
    for target in (proc, domain):
        results = run_gate(root, target, "short")
        assert [r.status for r in _ids(results, SECTION)] == [CheckStatus.UNVERIFIED], target.name
    approved = approve(proc, "Ann", "", NOW, root / "knowledge" / "log.md")
    assert any(r.check_id == "approval.approve" for r in approved), approved
    assert not (proc.parent / "PROC-001.mmd").exists() and not (proc.parent / "PROC-001.drawio").exists()
    assert not (root / "knowledge" / "domain-diagrams").exists()
    assert domain.read_bytes() == texts[domain]
    assert re.sub(rb"(?s)^---.*?---", b"", proc.read_bytes()) == re.sub(rb"(?s)^---.*?---", b"", texts[proc])


def test_b1_reports_section_current_once(tmp_path):
    _config(tmp_path, "required")
    proc = _proc(tmp_path)
    domain = _domain(tmp_path)
    shutil.copytree(OPENSPEC, tmp_path / "openspec")
    _git(tmp_path, "init", "-b", "main")
    results = run_b1(tmp_path, None, None, today=TODAY)
    found = _ids(results, SECTION)
    assert sorted(Path(r.location).name for r in found) == ["PROC-001-model.md", "domain.md"]
    assert {r.status for r in found} == {CheckStatus.FAILED}  # required: missing generated files fail
    named = run_b1(tmp_path, [proc, domain], None, today=TODAY)
    assert len(_ids(named, SECTION)) == 2
