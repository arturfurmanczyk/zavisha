import importlib.util
import json
from pathlib import Path

from zavisha_core.results import CheckStatus

REPO = Path(__file__).resolve().parents[1]
_spec = importlib.util.spec_from_file_location("sync_core", REPO / "scripts" / "sync_core.py")
sync_core = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(sync_core)


def make_repo(root: Path, plugins=("alpha", "beta")) -> Path:
    (root / ".claude-plugin").mkdir(parents=True)
    manifest = {"plugins": [{"name": p, "source": f"./plugins/{p}"} for p in plugins]}
    (root / ".claude-plugin" / "marketplace.json").write_text(json.dumps(manifest), encoding="utf-8")
    core = root / "core" / "zavisha_core"
    (core / "i18n").mkdir(parents=True)
    (core / "__init__.py").write_bytes(b"VALUE = 1\n")
    (core / "i18n" / "pl.yml").write_bytes(b"a: b\n")
    (core / "__pycache__").mkdir()
    (core / "__pycache__" / "x.cpython-311.pyc").write_bytes(b"junk")
    for p in plugins:
        (root / "plugins" / p).mkdir(parents=True)
    return root


FLAG_SOURCES = ("templates/analysis/flags.md", "scripts/flags.py", "references/consequence-areas.md")


def _flag_sources(repo: Path) -> None:
    for rel in FLAG_SOURCES:
        path = repo / "plugins" / "zavisha" / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b"# flags\n")


def test_flag_files_vendoring(tmp_path):
    repo = make_repo(tmp_path, plugins=("analyst", "architect"))
    _flag_sources(repo)
    sync_core.sync(repo)
    for name in ("analyst", "architect"):
        for rel in FLAG_SOURCES:
            assert (repo / "plugins" / name / rel).read_bytes() == b"# flags\n"
    results = {r.check_id: r for r in sync_core.check(repo)}
    assert results["sync.analyst.flags"].status is CheckStatus.PASSED
    (repo / "plugins" / "analyst" / "templates" / "analysis" / "flags.md").write_bytes(b"other\n")
    results = {r.check_id: r for r in sync_core.check(repo)}
    assert results["sync.analyst.flags"].status is CheckStatus.FAILED


def test_sync_copies_and_removes_stale(tmp_path):
    repo = make_repo(tmp_path)
    stale = repo / "plugins" / "alpha" / "lib" / "zavisha_core" / "old" / "gone.py"
    stale.parent.mkdir(parents=True)
    stale.write_bytes(b"stale")

    changed = sync_core.sync(repo)

    for p in ("alpha", "beta"):
        dest = repo / "plugins" / p / "lib" / "zavisha_core"
        assert (dest / "__init__.py").read_bytes() == b"VALUE = 1\n"
        assert (dest / "i18n" / "pl.yml").read_bytes() == b"a: b\n"
        assert not (dest / "__pycache__").exists()
    assert not stale.exists()
    assert not stale.parent.exists()
    assert changed
    assert sync_core.sync(repo) == []


def test_check_detects_drift(tmp_path):
    repo = make_repo(tmp_path)
    sync_core.sync(repo)
    assert all(r.status is CheckStatus.PASSED for r in sync_core.check(repo))

    (repo / "plugins" / "beta" / "lib" / "zavisha_core" / "__init__.py").write_bytes(b"VALUE = 2\n")
    results = {r.check_id: r for r in sync_core.check(repo)}
    assert results["sync.alpha"].status is CheckStatus.PASSED
    assert results["sync.beta"].status is CheckStatus.FAILED
    assert "__init__.py" in results["sync.beta"].message


def test_repo_is_in_sync():
    failed = [r for r in sync_core.check(REPO) if r.status is not CheckStatus.PASSED]
    assert failed == [], "run `uv run python scripts/sync_core.py`"


def test_sync_refuses_missing_core_before_touching_plugins(tmp_path):
    import shutil
    import pytest
    repo = make_repo(tmp_path)
    sync_core.sync(repo)
    vendored = repo / "plugins" / "alpha" / "lib" / "zavisha_core" / "__init__.py"
    shutil.rmtree(repo / "core" / "zavisha_core")
    with pytest.raises(SystemExit, match="core/zavisha_core"):
        sync_core.sync(repo)
    assert vendored.read_bytes() == b"VALUE = 1\n"
    with pytest.raises(SystemExit):
        sync_core.check(repo)


def test_sync_refuses_plugin_outside_repo(tmp_path):
    import pytest
    repo = make_repo(tmp_path / "repo", plugins=("alpha",))
    manifest = repo / ".claude-plugin" / "marketplace.json"
    manifest.write_text(json.dumps({"plugins": [{"name": "evil", "source": "../outside"}]}), encoding="utf-8")
    with pytest.raises(SystemExit, match="outside"):
        sync_core.sync(repo)
    assert not (tmp_path / "outside").exists()


def test_knowledge_templates_vendored_to_analyst(tmp_path):
    repo = make_repo(tmp_path, plugins=("analyst",))
    src = repo / "plugins" / "zavisha" / "templates" / "knowledge"
    src.mkdir(parents=True)
    for n in ("index", "domain", "product"):
        (src / f"{n}.md").write_bytes(f"# {n}\n".encode())
    _flag_sources(repo)
    sync_core.sync(repo)
    dest = repo / "plugins" / "analyst" / "templates" / "knowledge"
    for n in ("index", "domain", "product"):
        assert (dest / f"{n}.md").read_bytes() == src.joinpath(f"{n}.md").read_bytes()
    assert all(r.status is CheckStatus.PASSED for r in sync_core.check(repo))
    (src / "index.md").write_bytes(b"# changed\n")
    results = sync_core.check(repo)
    assert any(r.status is CheckStatus.FAILED and "index.md" in r.message for r in results)


def test_knowledge_templates_main_check_exit_code(tmp_path, monkeypatch):
    repo = make_repo(tmp_path, plugins=("analyst",))
    src = repo / "plugins" / "zavisha" / "templates" / "knowledge"
    src.mkdir(parents=True)
    for n in ("index", "domain", "product"):
        (src / f"{n}.md").write_bytes(b"x\n")
    _flag_sources(repo)
    sync_core.sync(repo)
    monkeypatch.setattr(sync_core, "REPO", repo)
    assert sync_core.main(["--check"]) == 0
    (src / "domain.md").write_bytes(b"y\n")
    assert sync_core.main(["--check"]) == 1


def test_missing_knowledge_template_source_fails_check(tmp_path):
    repo = make_repo(tmp_path, plugins=("analyst",))
    src = repo / "plugins" / "zavisha" / "templates" / "knowledge"
    src.mkdir(parents=True)
    for n in ("index", "domain", "product"):
        (src / f"{n}.md").write_bytes(b"x\n")
    _flag_sources(repo)
    sync_core.sync(repo)
    (src / "product.md").unlink()
    results = sync_core.check(repo)
    failed = [r for r in results if r.status is CheckStatus.FAILED]
    assert any("restore plugins/zavisha/templates/knowledge/product.md" in r.message for r in failed)
    assert not any("run scripts/sync_core.py" in r.message for r in failed
                   if r.check_id == "sync.analyst.knowledge-templates")
    sync_core.sync(repo)  # must not crash on a missing source
    assert (repo / "plugins" / "analyst" / "templates" / "knowledge" / "product.md").is_file()
    assert sync_core.missing_template_sources(repo) == ["plugins/zavisha/templates/knowledge/product.md"]


def test_main_sync_reports_missing_source(tmp_path, monkeypatch, capsys):
    repo = make_repo(tmp_path, plugins=("analyst",))
    (repo / "plugins" / "zavisha" / "templates" / "knowledge").mkdir(parents=True)
    _flag_sources(repo)
    monkeypatch.setattr(sync_core, "REPO", repo)
    assert sync_core.main([]) == 1
    assert "restore plugins/zavisha/templates/knowledge/index.md" in capsys.readouterr().err


def test_architect_vendoring(tmp_path):
    repo = make_repo(tmp_path, plugins=("analyst", "architect"))
    k_src = repo / "plugins" / "zavisha" / "templates" / "knowledge"
    k_src.mkdir(parents=True)
    for n in ("index", "domain", "product", "architecture"):
        (k_src / f"{n}.md").write_bytes(f"# {n}\n".encode())
    rules = repo / "plugins" / "analyst" / "references" / "standing-rules.md"
    rules.parent.mkdir(parents=True)
    rules.write_bytes(b"# rules\n")
    chain_src = repo / "plugins" / "analyst" / "scripts" / "chain.py"
    chain_src.parent.mkdir(parents=True)
    chain_src.write_bytes(b"# chain\n")
    asm = repo / "plugins" / "analyst" / "templates" / "analysis" / "assumptions.md"
    asm.parent.mkdir(parents=True)
    asm.write_bytes(b"# assumptions\n")
    _flag_sources(repo)
    sync_core.sync(repo)
    arch = repo / "plugins" / "architect"
    assert (arch / "lib" / "zavisha_core" / "__init__.py").read_bytes() == b"VALUE = 1\n"
    for n in ("index", "architecture"):
        assert (arch / "templates" / "knowledge" / f"{n}.md").read_bytes() == f"# {n}\n".encode()
    assert (arch / "templates" / "knowledge" / "domain.md").read_bytes() == b"# domain\n"
    assert (arch / "scripts" / "chain.py").read_bytes() == b"# chain\n"
    assert (arch / "templates" / "analysis" / "assumptions.md").read_bytes() == b"# assumptions\n"
    assert (arch / "references" / "standing-rules.md").read_bytes() == b"# rules\n"
    assert all(r.status is CheckStatus.PASSED for r in sync_core.check(repo))
    assert sync_core.sync(repo) == []
    rules.write_bytes(b"# changed\n")
    failed = {r.check_id for r in sync_core.check(repo) if r.status is CheckStatus.FAILED}
    assert failed == {"sync.architect.standing-rules"}
    chain_src.write_bytes(b"# chain v2\n")
    failed = {r.check_id for r in sync_core.check(repo) if r.status is CheckStatus.FAILED}
    assert "sync.architect.chain" in failed
    sync_core.sync(repo)
    assert (arch / "scripts" / "chain.py").read_bytes() == b"# chain v2\n"


def test_architect_vendoring_main_check_exit_code(tmp_path, monkeypatch):
    repo = make_repo(tmp_path, plugins=("architect",))
    k_src = repo / "plugins" / "zavisha" / "templates" / "knowledge"
    k_src.mkdir(parents=True)
    for n in ("index", "domain", "architecture"):
        (k_src / f"{n}.md").write_bytes(b"x\n")
    for rel in ("scripts/chain.py", "templates/analysis/assumptions.md"):
        f = repo / "plugins" / "analyst" / rel
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_bytes(b"c\n")
    rules = repo / "plugins" / "analyst" / "references" / "standing-rules.md"
    rules.parent.mkdir(parents=True)
    rules.write_bytes(b"r\n")
    _flag_sources(repo)
    sync_core.sync(repo)
    monkeypatch.setattr(sync_core, "REPO", repo)
    assert sync_core.main(["--check"]) == 0
    (k_src / "architecture.md").write_bytes(b"y\n")
    assert sync_core.main(["--check"]) == 1


def test_legal_vendoring(tmp_path):
    repo = make_repo(tmp_path, plugins=("legal",))
    k_src = repo / "plugins" / "zavisha" / "templates" / "knowledge"
    k_src.mkdir(parents=True)
    for n in ("index", "domain", "product", "architecture"):
        (k_src / f"{n}.md").write_bytes(f"# {n}\n".encode())
    rules = repo / "plugins" / "analyst" / "references" / "standing-rules.md"
    rules.parent.mkdir(parents=True)
    rules.write_bytes(b"# rules\n")
    chain_src = repo / "plugins" / "analyst" / "scripts" / "chain.py"
    chain_src.parent.mkdir(parents=True)
    chain_src.write_bytes(b"# chain\n")
    asm = repo / "plugins" / "analyst" / "templates" / "analysis" / "assumptions.md"
    asm.parent.mkdir(parents=True)
    asm.write_bytes(b"# assumptions\n")
    _flag_sources(repo)
    sync_core.sync(repo)
    legal = repo / "plugins" / "legal"
    assert (legal / "lib" / "zavisha_core" / "__init__.py").read_bytes() == b"VALUE = 1\n"
    for rel in FLAG_SOURCES:
        assert (legal / rel).read_bytes() == b"# flags\n"
    for n in ("index", "domain", "architecture"):
        assert (legal / "templates" / "knowledge" / f"{n}.md").read_bytes() == f"# {n}\n".encode()
    assert not (legal / "templates" / "knowledge" / "product.md").exists()
    assert (legal / "scripts" / "chain.py").read_bytes() == b"# chain\n"
    assert (legal / "templates" / "analysis" / "assumptions.md").read_bytes() == b"# assumptions\n"
    assert (legal / "references" / "standing-rules.md").read_bytes() == b"# rules\n"
    results = {r.check_id: r for r in sync_core.check(repo)}
    for check_id in ("sync.legal.flags", "sync.legal.knowledge-templates",
                     "sync.legal.standing-rules", "sync.legal.chain"):
        assert results[check_id].status is CheckStatus.PASSED
    assert sync_core.sync(repo) == []
    rules.write_bytes(b"# changed\n")
    failed = {r.check_id for r in sync_core.check(repo) if r.status is CheckStatus.FAILED}
    assert failed == {"sync.legal.standing-rules"}
    chain_src.write_bytes(b"# chain v2\n")
    failed = {r.check_id for r in sync_core.check(repo) if r.status is CheckStatus.FAILED}
    assert "sync.legal.chain" in failed
    sync_core.sync(repo)
    assert (legal / "scripts" / "chain.py").read_bytes() == b"# chain v2\n"
    (k_src / "architecture.md").write_bytes(b"# changed\n")
    failed = {r.check_id for r in sync_core.check(repo) if r.status is CheckStatus.FAILED}
    assert failed == {"sync.legal.knowledge-templates"}
    (legal / "templates" / "analysis" / "flags.md").write_bytes(b"other\n")
    failed = {r.check_id for r in sync_core.check(repo) if r.status is CheckStatus.FAILED}
    assert "sync.legal.flags" in failed


def test_diagram_vendoring(tmp_path):
    repo = make_repo(tmp_path, plugins=("diagram",))
    rules = repo / "plugins" / "analyst" / "references" / "standing-rules.md"
    rules.parent.mkdir(parents=True)
    rules.write_bytes(b"# rules\n")
    sync_core.sync(repo)
    diagram = repo / "plugins" / "diagram"
    assert (diagram / "lib" / "zavisha_core" / "__init__.py").read_bytes() == b"VALUE = 1\n"
    assert (diagram / "references" / "standing-rules.md").read_bytes() == b"# rules\n"
    assert all(r.status is CheckStatus.PASSED for r in sync_core.check(repo))
    rules.write_bytes(b"# changed\n")
    failed = {r.check_id for r in sync_core.check(repo) if r.status is CheckStatus.FAILED}
    assert failed == {"sync.diagram.standing-rules"}


def test_prototype_change_template_vendoring(tmp_path):
    repo = make_repo(tmp_path, plugins=("prototype",))
    src = repo / "plugins" / "zavisha" / "templates" / "change" / "change.md"
    src.parent.mkdir(parents=True)
    src.write_bytes(b"# change\n")
    sync_core.sync(repo)
    copy = repo / "plugins" / "prototype" / "templates" / "change" / "change.md"
    assert copy.read_bytes() == b"# change\n"
    assert all(r.status is CheckStatus.PASSED for r in sync_core.check(repo))
    src.write_bytes(b"# change v2\n")
    failed = {r.check_id for r in sync_core.check(repo) if r.status is CheckStatus.FAILED}
    assert failed == {"sync.prototype.change-template"}
    sync_core.sync(repo)
    assert copy.read_bytes() == b"# change v2\n"


# AC-1
def test_estimate_vendoring(tmp_path):
    repo = make_repo(tmp_path, plugins=("estimate",))
    _flag_sources(repo)
    rules = repo / "plugins" / "analyst" / "references" / "standing-rules.md"
    rules.parent.mkdir(parents=True)
    rules.write_bytes(b"# rules\n")
    chain_src = repo / "plugins" / "analyst" / "scripts" / "chain.py"
    chain_src.parent.mkdir(parents=True)
    chain_src.write_bytes(b"# chain\n")
    assumptions = repo / "plugins" / "analyst" / "templates" / "analysis" / "assumptions.md"
    assumptions.parent.mkdir(parents=True)
    assumptions.write_bytes(b"# assumptions\n")
    knowledge = repo / "plugins" / "zavisha" / "templates" / "knowledge"
    knowledge.mkdir(parents=True)
    for n in ("index", "domain"):
        (knowledge / f"{n}.md").write_bytes(f"# {n}\n".encode())
    sync_core.sync(repo)
    estimate = repo / "plugins" / "estimate"
    for rel in FLAG_SOURCES:
        assert (estimate / rel).read_bytes() == b"# flags\n"
    assert (estimate / "references" / "standing-rules.md").read_bytes() == b"# rules\n"
    assert (estimate / "scripts" / "chain.py").read_bytes() == b"# chain\n"
    assert (estimate / "templates" / "analysis" / "assumptions.md").read_bytes() == b"# assumptions\n"
    for n in ("index", "domain"):
        assert (estimate / "templates" / "knowledge" / f"{n}.md").read_bytes() == f"# {n}\n".encode()
    assert all(r.status is CheckStatus.PASSED for r in sync_core.check(repo))
    cases = [
        ("sync.estimate.flags", estimate / "templates" / "analysis" / "flags.md"),
        ("sync.estimate.standing-rules", estimate / "references" / "standing-rules.md"),
        ("sync.estimate.chain", estimate / "scripts" / "chain.py"),
        ("sync.estimate.chain", estimate / "templates" / "analysis" / "assumptions.md"),
        ("sync.estimate.knowledge-templates", estimate / "templates" / "knowledge" / "index.md"),
        ("sync.estimate.knowledge-templates", estimate / "templates" / "knowledge" / "domain.md"),
    ]
    for check_id, copy in cases:
        original = copy.read_bytes()
        copy.write_bytes(b"# changed\n")
        failed = {r.check_id for r in sync_core.check(repo) if r.status is CheckStatus.FAILED}
        assert failed == {check_id}
        copy.write_bytes(original)
    assert all(r.status is CheckStatus.PASSED for r in sync_core.check(repo))
