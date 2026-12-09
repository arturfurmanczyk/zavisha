import importlib.util
import json
import re
from pathlib import Path

from zavisha_core.eval import suite
from zavisha_core.eval.suite import RunKey, RunRecord, discover, load_records, run_keys, save_record
from zavisha_core.results import CheckStatus

REPO = Path(__file__).resolve().parents[1]
DEMO_PLUGINS = REPO / "tests" / "fixtures" / "demo-plugin" / "plugins"


def test_discover_filters_plugins_and_skills():
    found = discover(DEMO_PLUGINS)
    assert [(s.plugin, s.skill, s.case.id) for s in found] == [
        ("demo", "extract-terms", "hard"),
        ("demo", "extract-terms", "incomplete"),
        ("demo", "extract-terms", "injection"),
        ("demo", "extract-terms", "valid"),
    ]
    assert len(discover(DEMO_PLUGINS, plugins=["demo"], skills=["extract-terms"])) == 4
    assert discover(DEMO_PLUGINS, plugins=["other"]) == []
    assert discover(DEMO_PLUGINS, skills=["nope"]) == []


def test_run_keys_count():
    cases = discover(DEMO_PLUGINS)[:2]
    keys = run_keys(cases, 3, ["with", "without"])
    assert len(keys) == 12
    assert len({k.id for k in keys}) == 12
    assert all(re.fullmatch(r"[a-zA-Z0-9_-]{1,64}", k.custom_id) for k in keys)
    k = keys[0]
    assert k.id == f"{k.plugin}/{k.skill}/{k.case}/{k.arm}/{k.n}"
    assert len(k.custom_id) == 41 and k.custom_id.startswith("r")


def _record(n=1, status="done"):
    return RunRecord(
        key=RunKey("demo", "extract-terms", "valid", "with", n), executor="batch",
        model="claude-sonnet-5-5", status=status, turns=2, stop="end_turn",
        last_message="TERM-01: a — b", tool_calls=["Read"],
        messages=[{"role": "user", "content": "hi"}],
        usage={"input": 1, "output": 2, "cache_write": 3, "cache_read": 4},
        cost_usd=0.01, error=None,
    )


def test_record_roundtrip_atomic(tmp_path):
    series = tmp_path / "series"
    rec = _record()
    path = save_record(series, rec)
    assert path == series / "runs" / f"{rec.key.custom_id}.json"
    assert json.loads(path.read_text(encoding="utf-8"))["key"]["case"] == "valid"
    save_record(series, _record(n=2))
    save_record(series, _record(n=1, status="error"))  # overwrite
    assert not list((series / "runs").glob("*.tmp"))
    loaded = load_records(series)
    assert set(loaded) == {_record(1).key.id, _record(2).key.id}
    assert loaded[rec.key.id].status == "error"
    assert loaded[_record(2).key.id] == _record(2)
    assert load_records(tmp_path / "missing") == {}


def test_approve_skipped_with_reason():
    spec = importlib.util.spec_from_file_location("check_all", REPO / "scripts" / "check_all.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    (res,) = mod.case_checks(REPO / "plugins" / "zavisha" / "skills" / "approve")
    assert res.status is CheckStatus.SKIPPED
    assert "human-only approval; covered by tests/test_approval.py" in res.message


def test_suite_module_exports():
    assert suite.Arm is not None
