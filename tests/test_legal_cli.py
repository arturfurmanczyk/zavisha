"""Command line of the legal plugin: legal.py and `law.py recheck`."""
import importlib.util
import json
from datetime import date
from pathlib import Path

import pytest

from zavisha_core import flags

SCRIPTS = Path(__file__).resolve().parents[1] / "plugins" / "legal" / "scripts"


def _load(name: str):
    spec = importlib.util.spec_from_file_location(f"legal_cli_{name}", SCRIPTS / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


legal = _load("legal")
law = _load("law")


@pytest.fixture
def project(tmp_path):
    root = tmp_path / "project"
    root.mkdir()
    return root


def _data(path: Path, values: dict) -> Path:
    path.write_text(json.dumps(values), encoding="utf-8")
    return path


def _run(op: str, data: Path, root: Path) -> int:
    return legal.main([op, "--slug", "idea", "--data", str(data), "--root", str(root)])


def test_data_file_deleted_only_after_success(tmp_path, project):
    bad = _data(tmp_path / "bad.json", {"stage": "idea", "unknown": "x"})
    assert _run("new", bad, project) == 1
    assert bad.exists()

    good = _data(tmp_path / "good.json", {"stage": "idea"})
    assert _run("new", good, project) == 0
    assert not good.exists()


def test_data_file_inside_project_is_refused(project, capsys):
    data = _data(project / "data.json", {"stage": "idea"})
    assert _run("new", data, project) == 1
    assert data.exists()
    assert "outside the project" in capsys.readouterr().out
    assert not (project / "knowledge").exists()


def test_status_of_a_new_case(tmp_path, project, capsys):
    assert _run("new", _data(tmp_path / "new.json", {"stage": "idea"}), project) == 0
    capsys.readouterr()
    assert legal.main(["status", "--slug", "idea", "--root", str(project)]) == 0
    assert "personal-data: not-checked" in capsys.readouterr().out


def test_status_prints_a_later_oral_answer_only_when_there_is_one(tmp_path, project, capsys):
    def write(op, values):
        assert _run(op, _data(tmp_path / "data.json", values), project) == 0

    def shown():
        capsys.readouterr()
        assert legal.main(["status", "--slug", "idea", "--root", str(project)]) == 0
        return capsys.readouterr().out

    write("new", {"stage": "idea"})
    flag, _ = flags.add(project, "law", "e-mails are collected", "note", "test", [], date(2026, 3, 1))
    write("question", {"flag": flag, "question": "Is consent needed?", "needed_by": "before-build",
                       "asks_about": "basis of collection"})
    write("answer", {"question": "LQ-001", "form": "written-outside", "by": "external counsel",
                     "answer": "Yes, with conditions", "outcome": "conditional", "reference": "OP/1/2026"})
    out = shown()
    assert "Yes, with conditions [conditional]" in out
    assert "later oral answer" not in out

    write("answer", {"question": "LQ-001", "form": "oral", "by": "external counsel", "answer": "No conditions",
                     "outcome": "clear"})
    out = shown()
    assert "Yes, with conditions [conditional]" in out
    assert "later oral answer LA-002: No conditions [clear]" in out


@pytest.mark.parametrize("command", ["new", "status"])
def test_slug_is_required(tmp_path, project, command):
    data = _data(tmp_path / "data.json", {"stage": "idea"})
    extra = [] if command == "status" else ["--data", str(data)]
    with pytest.raises(SystemExit) as stopped:
        legal.main([command, *extra, "--root", str(project)])
    assert stopped.value.code == 2
    assert data.exists()


def test_recheck_without_a_case_fails(project, capsys):
    def get(url, accept, language):
        raise AssertionError("nothing may be asked")

    assert law.main(["recheck", "--case", "idea", "--root", str(project)], get=get) == 1
    assert "there is no case file" in capsys.readouterr().out
