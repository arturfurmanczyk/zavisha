"""TP-4: gate.py run and b2 take --passes 2."""
from __future__ import annotations

import importlib.util
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[1] / "plugins" / "zavisha" / "scripts" / "gate.py"


@pytest.fixture
def gate(monkeypatch, tmp_path):
    spec = importlib.util.spec_from_file_location("zavisha_gate_cli", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    calls: dict[str, tuple[tuple, dict]] = {}

    def fake(name):
        def record(*args, **kwargs):
            calls[name] = (args, kwargs)
            return []

        return record

    monkeypatch.setattr(module, "run_gate", fake("run_gate"))
    monkeypatch.setattr(module, "run_b2", fake("run_b2"))
    monkeypatch.chdir(tmp_path)
    (tmp_path / "a.md").write_text("# A\n", encoding="utf-8")
    module.calls = calls
    return module


def test_tp4_run_two_passes_uses_full_path(gate, tmp_path):
    gate.main(["run", "a.md", "--passes", "2", "--root", str(tmp_path)])
    args, kwargs = gate.calls["run_gate"]
    assert args[2] == "full"
    assert kwargs["passes"] == 2


def test_tp4_run_defaults_to_one_pass(gate, tmp_path):
    gate.main(["run", "a.md", "--root", str(tmp_path)])
    args, kwargs = gate.calls["run_gate"]
    assert args[2] is None
    assert kwargs["passes"] == 1


@pytest.mark.parametrize(("command", "target"), [("run", "run_gate"), ("b2", "run_b2")])
def test_tp4_explicit_one_pass_is_accepted(gate, tmp_path, command, target):
    gate.main([command, "a.md", "--passes", "1", "--root", str(tmp_path)])
    _, kwargs = gate.calls[target]
    assert kwargs["passes"] == 1


def test_tp4_run_two_passes_rejects_short_path(gate, tmp_path):
    with pytest.raises(SystemExit) as exc:
        gate.main(["run", "a.md", "--passes", "2", "--path", "short", "--root", str(tmp_path)])
    assert exc.value.code == 2
    assert not gate.calls


def test_tp4_b2_passes_two_passes(gate, tmp_path):
    gate.main(["b2", "a.md", "--passes", "2", "--root", str(tmp_path)])
    _, kwargs = gate.calls["run_b2"]
    assert kwargs["passes"] == 2
