"""skill_eval.py grade --judge none: deterministic graders only, no key, no network, no --max-usd.

Fakes only: make_client refuses (env fixture) and no judge is built."""
import json
import shutil

import pytest

from fakes.fake_batches import FakeBatchClient
from test_skill_eval_cli import DEMO_PLUGINS, _script, cli, env  # noqa: F401 (env is a fixture)
from zavisha_core.eval.suite import RunKey


def _run_series(tmp_path, monkeypatch):
    root = tmp_path / "plugins"
    shutil.copytree(DEMO_PLUGINS, root)
    series = tmp_path / "series"
    assert cli.main(["plan", "--out", str(series), "--plugins-root", str(root), "--runs", "1"]) == 0
    fake = FakeBatchClient(_script(series))
    monkeypatch.setattr(cli, "make_client", lambda api_key: fake)
    assert cli.main(["run", "--series", str(series), "--max-usd", "5", "--poll", "0"]) == 0
    monkeypatch.setattr(cli, "make_client", lambda api_key: pytest.fail("grade --judge none must not build a client"))
    return root, series


def test_judge_none_needs_no_key_and_no_budget_and_judges_nothing(tmp_path, env, monkeypatch, capsys):
    _, series = _run_series(tmp_path, monkeypatch)
    monkeypatch.delenv("ZAVISHA", raising=False)
    capsys.readouterr()
    assert cli.main(["grade", "--series", str(series), "--judge", "none"]) == 0
    out = capsys.readouterr().out
    assert "Deterministic graders: 8 run(s) graded" in out and "Judge none" in out
    det = list((series / "grades" / "deterministic").glob("*.json"))
    assert len(det) == 8
    assert not (series / "judge_rounds").exists() or not list((series / "judge_rounds").glob("*.json"))
    assert not (series / "grades" / "claude-batch").exists()
    assert not (series / ".paid.lock").exists()


def test_judge_none_regrades_changed_deterministic_graders_only(tmp_path, env, monkeypatch):
    root, series = _run_series(tmp_path, monkeypatch)
    assert cli.main(["grade", "--series", str(series), "--judge", "none"]) == 0
    path = root / "demo" / "evals" / "extract-terms" / "valid" / "case.yaml"
    path.write_text(path.read_text(encoding="utf-8").replace("pattern: 'backorder'",
                                                              "pattern: 'backorder-never-appears'"),
                    encoding="utf-8")
    out = tmp_path / "fork"
    assert cli.main(["fork", "--from", str(series), "--out", str(out)]) == 0
    assert cli.main(["grade", "--series", str(out), "--judge", "none"]) == 0
    cid = RunKey("demo", "extract-terms", "valid", "with", 1).custom_id
    grade = json.loads((out / "grades" / "deterministic" / f"{cid}.json").read_text(encoding="utf-8"))
    assert {r["name"]: r["status"] for r in grade["results"]}["has-backorder"] == "failed"
    cli.main(["report", "--series", str(out)])
    stale = json.loads((out / "report.json").read_text(encoding="utf-8"))["meta"]["stale_grades"]
    assert not any("deterministic" in s for s in stale)  # the llm rubric verdicts are untouched here


def test_judge_none_help_names_it(capsys):
    with pytest.raises(SystemExit):
        cli.main(["grade", "--help"])
    text = capsys.readouterr().out
    assert "none" in text and "deterministic" in text
