import importlib.util
import re
from datetime import date
from pathlib import Path

from zavisha_core.architecture_spec import create_arch_artifact

REPO = Path(__file__).resolve().parents[1]
SCRIPT = REPO / "plugins" / "architect" / "scripts" / "architect_check.py"
TEMPLATES = REPO / "plugins" / "architect" / "templates" / "architecture"


def _cli():
    spec = importlib.util.spec_from_file_location("architect_check", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _debt(tmp_path, evidence):
    path, _ = create_arch_artifact(tmp_path, "tech-debt", TEMPLATES, date(2026, 3, 1),
                                   knowledge_templates=REPO / "plugins" / "architect" / "templates" / "knowledge")
    text = re.sub(r"(?m)^\| TD-NNN .*$", f"| TD-001 | thing | src/ | M | M | {evidence} | should |",
                  path.read_text(encoding="utf-8"))
    path.write_text(text, encoding="utf-8")
    return path


def test_exit_codes(tmp_path, capsys):
    cli = _cli()
    path = _debt(tmp_path, "ASSUMPTION A-001")
    assert cli.main([str(path), "--root", str(tmp_path)]) == 0
    _debt_bad = path.read_text(encoding="utf-8").replace("ASSUMPTION A-001", "hearsay")
    path.write_text(_debt_bad, encoding="utf-8")
    assert cli.main([str(path), "--root", str(tmp_path)]) == 1
    assert cli.main([str(tmp_path / "missing.md"), "--root", str(tmp_path)]) == 2
    assert "arch.source" in capsys.readouterr().out


def test_default_scans_architecture_dir_and_layer_file_lints_once(tmp_path):
    cli = _cli()
    _debt(tmp_path, "ASSUMPTION A-001")
    assert cli.run(tmp_path)
    layer = tmp_path / "knowledge" / "architecture.md"
    results = cli.run(tmp_path, [layer, layer])
    assert results and not any(r.check_id.startswith("arch.") for r in results)
    assert cli.main([str(tmp_path / "knowledge" / "index.md"), "--root", str(tmp_path)]) in (0, 1, 2)


def test_non_architect_file_is_error(tmp_path):
    cli = _cli()
    path = tmp_path / "x.md"
    path.write_text("---\nlayer: domain\nartifact: user-stories\n---\n", encoding="utf-8")
    assert [r.check_id for r in cli.run(tmp_path, [path])] == ["architecture.type"]
