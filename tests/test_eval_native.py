import json
import shutil
from pathlib import Path

import pytest

from zavisha_core.eval.native import MissingKey, import_native, native_command, native_env, scratch_copy
from zavisha_core.eval.suite import RunKey, load_records

REPO = Path(__file__).resolve().parents[1]
FIXTURE = REPO / "tests" / "fixtures" / "native" / "aggregate-result.json"
DEMO = REPO / "tests" / "fixtures" / "demo-plugin" / "plugins" / "demo"
SECRET = "sk-ant-synthetic-secret-value-123"


def test_command_has_no_permission_widening_flags(tmp_path):
    cmd = native_command(tmp_path / "copy", tmp_path / "out.json", 3.5, runs=2, concurrency=3)
    assert cmd[:3] == ["claude", "plugin", "eval"]
    assert cmd[3] == str(tmp_path / "copy")
    flags = {"--runs": "2", "--ablation": "none", "--model": "claude-sonnet-5-5", "--max-cost-usd": "3.5",
             "--json": str(tmp_path / "out.json"), "-j": "3"}
    for flag, value in flags.items():
        assert cmd[cmd.index(flag) + 1] == value
    assert "--no-publish" in cmd and "--trust-plugin" in cmd
    for banned in ("--allow-tools", "--scaffold", "--mocks", "--dangerously-skip-permissions"):
        assert banned not in cmd


def test_missing_key_raises_without_leaking(caplog):
    for base in ({"PATH": "x", "ZAVISHA": "  "}, {"PATH": "x", "ANTHROPIC_API_KEY": SECRET}):
        with pytest.raises(MissingKey) as exc:
            native_env(base)
        assert "ZAVISHA" in str(exc.value)
        assert SECRET not in str(exc.value) and SECRET not in caplog.text


def test_child_env_gets_anthropic_key_from_zavisha():
    base = {"PATH": "x", "ZAVISHA": " " + SECRET + " ", "ANTHROPIC_API_KEY": "other-value"}
    env = native_env(base)
    assert env["ANTHROPIC_API_KEY"] == SECRET and env["PATH"] == "x"
    assert base["ANTHROPIC_API_KEY"] == "other-value"  # base untouched
    assert native_env({"MY": SECRET}, key_var="MY")["ANTHROPIC_API_KEY"] == SECRET


def test_import_maps_runs_and_last_message(tmp_path):
    recs = import_native(FIXTURE, "demo", tmp_path)
    by_id = {r.key.id: r for r in recs}
    assert sorted(by_id) == ["demo/alpha/valid/with/1", "demo/alpha/valid/with/2", "demo/beta/hard/with/1",
                             "demo/beta/valid/with/1"]
    first = by_id["demo/alpha/valid/with/1"]
    assert first.executor == "native" and first.key.arm == "with" and first.status == "done"
    assert first.last_message.startswith("# Options")
    assert first.cost_usd == pytest.approx(0.052) and first.usage == {} and first.turns == 3
    assert by_id["demo/alpha/valid/with/2"].last_message.endswith("hunter2")
    assert by_id["demo/beta/valid/with/1"].last_message == ""  # no llm grader: not in the file
    errored = by_id["demo/beta/hard/with/1"]
    assert errored.status == "error" and "timed out" in errored.error
    assert set(load_records(tmp_path)) == set(by_id)
    cid = first.key.custom_id
    det = json.loads((tmp_path / "grades" / "native" / f"{cid}.json").read_text(encoding="utf-8"))
    assert det["run"] == first.key.id
    assert [(r["name"], r["status"], r["critical"]) for r in det["results"]] == [
        ("has-heading", "passed", False), ("critical-no-secret", "passed", True)]
    cid2 = by_id["demo/alpha/valid/with/2"].key.custom_id
    det2 = json.loads((tmp_path / "grades" / "native" / f"{cid2}.json").read_text(encoding="utf-8"))
    assert det2["results"][1]["status"] == "failed"
    judge = json.loads((tmp_path / "grades" / "native-haiku" / f"{cid}.json").read_text(encoding="utf-8"))
    assert judge["judge"] == "native-haiku" and judge["run"] == first.key.id
    assert judge["verdicts"]["rubric"] == {"verdict": "pass", "votes": ["pass", "pass", "fail"],
                                           "reason": "judge votes: PASS PASS FAIL"}
    judge2 = json.loads((tmp_path / "grades" / "native-haiku" / f"{cid2}.json").read_text(encoding="utf-8"))
    assert judge2["verdicts"]["rubric"]["verdict"] == "fail"
    assert not (tmp_path / "grades" / "native-haiku" / f"{by_id['demo/beta/valid/with/1'].key.custom_id}.json").exists()
    assert RunKey("demo", "alpha", "valid", "with", 1).custom_id == cid


def test_scratch_copy_filters_cases(tmp_path):
    full = scratch_copy(DEMO, tmp_path / "full")
    assert (full / "evals" / "extract-terms" / "hard" / "case.yaml").exists()
    assert (full / "skills" / "extract-terms" / "SKILL.md").exists()
    sub = scratch_copy(DEMO, tmp_path / "sub", ["extract-terms/valid"])
    cases = sorted(p.name for p in (sub / "evals" / "extract-terms").iterdir() if p.is_dir())
    assert cases == ["valid"]
    assert (sub / "evals" / "extract-terms" / "card.md").exists()
    assert (sub / "skills" / "extract-terms" / "SKILL.md").exists()
    with pytest.raises(ValueError):
        scratch_copy(DEMO, tmp_path / "bad", ["extract-terms/nope"])
    src = tmp_path / "src"
    shutil.copytree(DEMO, src)
    (src / ".git").mkdir()
    (src / ".git" / "HEAD").write_text("x", encoding="utf-8")
    assert not (scratch_copy(src, tmp_path / "nogit") / ".git").exists()
    with pytest.raises(ValueError):
        scratch_copy(src, src / "inside")
