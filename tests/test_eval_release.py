"""Skill attestation (Task 16): digest, attest against the report's release bar, stale attestations, CLI."""
from __future__ import annotations

import hashlib
import importlib.util
import json
from dataclasses import asdict
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
import yaml

from zavisha_core.eval.release import (AttestationRefused, attest, attestation_path, plugin_release_status,
                                       skill_digest, stale)
from zavisha_core.eval.report import SkillStats
from zavisha_core.eval.suite import evaluated_digests, discover, tree_digest
from zavisha_core.results import CheckStatus

REPO = Path(__file__).resolve().parents[1]
NOW = datetime(2026, 12, 8, 10, 30, 0, tzinfo=timezone.utc)
CASE = """schema_version: '1.1'
name: {t}
description: a {t} case
tags:
- {t}
execution:
  prompt: Do the thing.
graders:
- name: g
  type: regex
  pattern: x
  match: contains
"""


def make_plugins(root: Path, plugin: str = "pl", skill: str = "sk", version: str = "1.0.0") -> Path:
    sd = root / plugin / "skills" / skill
    sd.mkdir(parents=True)
    (root / plugin / ".claude-plugin").mkdir(parents=True, exist_ok=True)
    (root / plugin / ".claude-plugin" / "plugin.json").write_text(json.dumps({"name": plugin, "version": version}),
                                                                   encoding="utf-8")
    (sd / "SKILL.md").write_text("---\nname: sk\ndescription: d. Do not use x.\n---\nbody\n", encoding="utf-8")
    (sd / "references").mkdir()
    (sd / "references" / "a.md").write_text("ref\n", encoding="utf-8")
    ev = root / plugin / "evals" / skill
    ev.mkdir(parents=True)
    (ev / "card.md").write_text("# card\n", encoding="utf-8")
    return root


def stats(ready: bool = True, critical: int = 0) -> dict:
    conditions = {"no_critical_failures": critical == 0, "pass_rate_at_least_0.8": ready,
                  "not_worse_than_without": True, "all_case_types_present": True,
                  "no_unverified_critical_graders": True, "no_unreadable_grade_files": True}
    return asdict(SkillStats(cases=4, runs_with=12, runs_without=12, pass_with=0.92 if ready else 0.5,
                             pass_without=0.4, delta=0.52 if ready else 0.1, unverified=0,
                             critical_failures=critical, flaky_cases=[], missing_types=[],
                             release_ready=ready and critical == 0, release_conditions=conditions))


def write_report(path: Path, plugins_root: Path, *, ready: bool = True, digest: str | None = "current",
                 forked: bool = False, skill_key: str = "pl/sk", uncovered: list | None = None) -> Path:
    if digest == "current":
        digest = skill_digest(plugins_root / "pl" / "skills" / "sk")
    evaluated = {"skills": {skill_key: digest} if digest else {}, "cases": {}, "git_commit": "abc123",
                 "git_dirty": False}
    meta = {"date": "2026-12-08", "series": "v0111-test", "evaluated": evaluated,
            "uncovered_cases": list(uncovered or [])}
    if forked:
        meta.update({"forked_from": {"path": "C:/Users/someone/eval-results/plan06/v0111",
                                     "git_commit": "abc000", "cases": {}}, "cases_changed": ["pl/sk"]})
    report = {"per_skill": {skill_key: stats(ready)}, "per_plugin": {}, "critical_failures": [],
              "judge_agreement": {}, "fidelity": {}, "cost_usd": {}, "meta": meta}
    path.mkdir(parents=True, exist_ok=True)
    out = path / "report.json"
    out.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    return out


# ----- digest ------------------------------------------------------------------------------------------


def test_digest_stable_and_order_independent(tmp_path):
    a = make_plugins(tmp_path / "a") / "pl" / "skills" / "sk"
    # the same files written in another order (and with a bytecode cache) give the same digest
    b = tmp_path / "b" / "pl" / "skills" / "sk"
    (b / "references").mkdir(parents=True)
    (b / "references" / "a.md").write_text("ref\n", encoding="utf-8")
    (b / "SKILL.md").write_text((a / "SKILL.md").read_text(encoding="utf-8"), encoding="utf-8")
    (b / "__pycache__").mkdir()
    (b / "__pycache__" / "x.cpython-314.pyc").write_bytes(b"\0")
    assert skill_digest(a) == skill_digest(b) == skill_digest(a)
    assert len(skill_digest(a)) == 64
    # the same rule the series records in series.json (evaluated.skills), so attestations can match it
    assert skill_digest(a) == tree_digest(a)
    # a byte change, or a moved file, changes the digest
    (b / "references" / "a.md").write_text("ref!\n", encoding="utf-8")
    assert skill_digest(a) != skill_digest(b)
    (b / "references" / "a.md").write_text("ref\n", encoding="utf-8")
    (b / "references" / "a.md").rename(b / "a.md")
    assert skill_digest(a) != skill_digest(b)


def test_digest_matches_series_record(tmp_path):
    root = make_plugins(tmp_path)
    for t in ("hard", "valid", "incomplete", "injection"):
        (root / "pl" / "evals" / "sk" / t).mkdir()
        (root / "pl" / "evals" / "sk" / t / "case.yaml").write_text(CASE.format(t=t), encoding="utf-8")
    recorded = evaluated_digests(root, discover(root))
    assert recorded["skills"]["pl/sk"] == skill_digest(root / "pl" / "skills" / "sk")
    # an attestation written into evals/<skill>/ is not part of the cases a series recorded
    (root / "pl" / "evals" / "sk" / "attestation.yml").write_text("skill: sk\n", encoding="utf-8")
    assert evaluated_digests(root, discover(root))["cases"] == recorded["cases"]


def test_skill_digest_of_missing_folder_is_an_error(tmp_path):
    with pytest.raises(FileNotFoundError):
        skill_digest(tmp_path / "nope")


# ----- attest ------------------------------------------------------------------------------------------


def test_attest_writes_attestation(tmp_path):
    root = make_plugins(tmp_path / "plugins")
    report = write_report(tmp_path / "series", root)
    path = attest(root, "pl", "sk", report, "1.0.0", "Ann", NOW)
    assert path == attestation_path(root, "pl", "sk") == root / "pl" / "evals" / "sk" / "attestation.yml"
    data = yaml.safe_load(path.read_text(encoding="utf-8"))
    assert data["skill"] == "sk" and data["plugin"] == "pl" and data["version"] == "1.0.0"
    assert data["skill_sha256"] == skill_digest(root / "pl" / "skills" / "sk")
    assert data["report"] == {"series": "v0111-test",
                              "sha256": hashlib.sha256(report.read_bytes()).hexdigest(),
                              "git_commit": "abc123"}
    assert data["pass_with"] == 0.92 and data["pass_without"] == 0.4 and data["critical_failures"] == 0
    assert data["decided_by"] == "Ann" and data["decided_at"] == "2026-12-08T10:30:00+00:00"
    # no local path is stored (it would hold the user's name)
    assert str(tmp_path) not in path.read_text(encoding="utf-8")
    assert stale(root)[0].status == CheckStatus.PASSED


def test_attest_refuses_below_threshold(tmp_path):
    root = make_plugins(tmp_path / "plugins")
    report = write_report(tmp_path / "series", root, ready=False)
    with pytest.raises(AttestationRefused) as exc:
        attest(root, "pl", "sk", report, "1.0.0", "Ann", NOW)
    assert exc.value.result.status == CheckStatus.FAILED
    assert "release bar" in exc.value.result.message and "pass_rate_at_least_0.8" in exc.value.result.message
    assert not attestation_path(root, "pl", "sk").exists()
    # a skill the report does not hold is refused too
    other = write_report(tmp_path / "other", root, skill_key="pl/else")
    with pytest.raises(AttestationRefused) as exc:
        attest(root, "pl", "sk", other, "1.0.0", "Ann", NOW)
    assert "not in the report" in exc.value.result.message
    assert not attestation_path(root, "pl", "sk").exists()


def test_attest_refuses_digest_mismatch(tmp_path):
    root = make_plugins(tmp_path / "plugins")
    report = write_report(tmp_path / "series", root)
    (root / "pl" / "skills" / "sk" / "SKILL.md").write_text("---\nname: sk\n---\nedited\n", encoding="utf-8")
    with pytest.raises(AttestationRefused) as exc:
        attest(root, "pl", "sk", report, "1.0.0", "Ann", NOW)
    assert exc.value.result.status == CheckStatus.FAILED
    assert "changed since the series" in exc.value.result.message
    assert not attestation_path(root, "pl", "sk").exists()
    # a series that recorded no digest cannot prove the evaluated version
    bare = write_report(tmp_path / "bare", root, digest=None)
    with pytest.raises(AttestationRefused) as exc:
        attest(root, "pl", "sk", bare, "1.0.0", "Ann", NOW)
    assert "no skill digest" in exc.value.result.message


def test_attest_accepts_forked_report_when_digests_match(tmp_path):
    root = make_plugins(tmp_path / "plugins")
    report = write_report(tmp_path / "series", root, forked=True)
    path = attest(root, "pl", "sk", report, "1.0.0", "Ann", NOW)
    text = path.read_text(encoding="utf-8")
    assert "someone" not in text  # forked_from.path of the report is never copied
    assert yaml.safe_load(text)["report"]["series"] == "v0111-test"


def test_attest_refuses_bad_input(tmp_path):
    root = make_plugins(tmp_path / "plugins")
    report = write_report(tmp_path / "series", root)
    for version, by in (("1.0", "Ann"), ("1.0.0", " ")):
        with pytest.raises(AttestationRefused):
            attest(root, "pl", "sk", report, version, by, NOW)
    with pytest.raises(AttestationRefused):
        attest(root, "pl", "nope", report, "1.0.0", "Ann", NOW)
    broken = tmp_path / "broken.json"
    broken.write_text("{not json", encoding="utf-8")
    with pytest.raises(AttestationRefused):
        attest(root, "pl", "sk", broken, "1.0.0", "Ann", NOW)


# ----- stale -------------------------------------------------------------------------------------------


def test_stale_detected_after_skill_edit(tmp_path):
    root = make_plugins(tmp_path / "plugins")
    attest(root, "pl", "sk", write_report(tmp_path / "series", root), "1.0.0", "Ann", NOW)
    assert [r.status for r in stale(root)] == [CheckStatus.PASSED]
    (root / "pl" / "skills" / "sk" / "references" / "a.md").write_text("changed\n", encoding="utf-8")
    rows = stale(root)
    assert [r.status for r in rows] == [CheckStatus.UNVERIFIED]
    assert rows[0].check_id == "attestation.pl.sk" and "changed since" in rows[0].message
    assert rows[0].location == "pl/evals/sk/attestation.yml"
    # an unreadable attestation is unverified too
    attestation_path(root, "pl", "sk").write_text(": [", encoding="utf-8")
    assert [r.status for r in stale(root)] == [CheckStatus.UNVERIFIED]


def test_plugin_release_status_needs_every_skill_with_cases(tmp_path):
    root = make_plugins(tmp_path / "plugins")
    for t in ("hard", "valid", "incomplete", "injection"):
        (root / "pl" / "evals" / "sk" / t).mkdir()
        (root / "pl" / "evals" / "sk" / t / "case.yaml").write_text(CASE.format(t=t), encoding="utf-8")
    assert plugin_release_status(root) == {"pl": {"target": "1.0.0", "skills_with_cases": ["sk"], "current": [],
                                                  "other_version": [], "stale": [], "missing": ["sk"],
                                                  "unreadable_cases": [], "release_ready": False}}
    attest(root, "pl", "sk", write_report(tmp_path / "series", root), "1.0.0", "Ann", NOW)
    assert plugin_release_status(root)["pl"]["release_ready"] is True
    (root / "pl" / "skills" / "sk" / "SKILL.md").write_text("edited\n", encoding="utf-8")
    st = plugin_release_status(root)["pl"]
    assert st["stale"] == ["sk"] and st["release_ready"] is False


# ----- CLI ---------------------------------------------------------------------------------------------


def _load(name: str):
    path = REPO / "plugins" / "zavisha" / "scripts" / f"{name}.py"
    spec = importlib.util.spec_from_file_location(f"{name}_under_test", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_release_cli_attest_and_refusal(tmp_path, capsys):
    cli = _load("skill_attest")
    root = make_plugins(tmp_path / "plugins")
    good = write_report(tmp_path / "series", root)
    args = ["attest", "--plugin", "pl", "--skill", "sk", "--version", "1.0.0", "--by", "Ann",
            "--plugins-root", str(root)]
    assert cli.main(args + ["--report", str(write_report(tmp_path / "low", root, ready=False))]) == 1
    assert "release bar" in capsys.readouterr().out
    assert cli.main(args + ["--report", str(good)]) == 0
    assert "attestation.yml" in capsys.readouterr().out
    assert attestation_path(root, "pl", "sk").is_file()


def test_skill_eval_status_attestations(tmp_path, capsys):
    cli = _load("skill_eval")
    root = make_plugins(tmp_path / "plugins")
    for t in ("hard", "valid", "incomplete", "injection"):
        (root / "pl" / "evals" / "sk" / t).mkdir()
        (root / "pl" / "evals" / "sk" / t / "case.yaml").write_text(CASE.format(t=t), encoding="utf-8")
    attest(root, "pl", "sk", write_report(tmp_path / "series", root), "1.0.0", "Ann", NOW)
    assert cli.main(["status", "--attestations", "--plugins-root", str(root)]) == 0
    out = capsys.readouterr().out
    assert "attestation.pl.sk" in out and "pl: 1.0.0 allowed" in out
    (root / "pl" / "skills" / "sk" / "SKILL.md").write_text("edited\n", encoding="utf-8")
    assert cli.main(["status", "--attestations", "--plugins-root", str(root)]) == 0
    out = capsys.readouterr().out
    assert "unverified" in out and "pl: not yet 1.0.0" in out and "stale: sk" in out
    assert cli.main(["status"]) == 2  # neither --series nor --attestations


def test_attest_refuses_partial_series(tmp_path):
    root = make_plugins(tmp_path / "plugins")
    report = write_report(tmp_path / "series", root, uncovered=["pl/sk/hard", "pl/other/valid"])
    with pytest.raises(AttestationRefused) as exc:
        attest(root, "pl", "sk", report, "1.0.0", "Ann", NOW)
    assert "partial" in exc.value.result.message and "pl/sk/hard" in exc.value.result.message
    assert "pl/other" not in exc.value.result.message
    assert not attestation_path(root, "pl", "sk").exists()
    # another skill's uncovered case does not block this one
    ok = write_report(tmp_path / "ok", root, uncovered=["pl/other/valid", "pl/sk2/valid"])
    assert attest(root, "pl", "sk", ok, "1.0.0", "Ann", NOW).is_file()


def test_report_bar_has_all_cases_run(tmp_path):
    from zavisha_core.eval.cases import EvalCase
    from zavisha_core.eval.report import build_report
    from zavisha_core.eval.suite import RunKey, RunRecord, SuiteCase, save_record

    cases = {}
    for t in ("hard", "valid", "incomplete", "injection", "valid-2"):
        typ = t.split("-")[0]
        cases[f"pl/sk/{t}"] = SuiteCase("pl", "sk", EvalCase(t, typ, [typ], "p", [{"name": "g", "type": "regex"}]))
    series = tmp_path / "s"
    for t in ("hard", "valid", "incomplete", "injection"):  # valid-2 never runs
        for arm, verdict in (("with", "passed"), ("without", "failed")):
            key = RunKey("pl", "sk", t, arm, 1)
            save_record(series, RunRecord(key, "batch", "claude-sonnet-5-5", "done", 1, "end_turn", "x", [], [], {}, 0.0, None))
            d = series / "grades" / "deterministic"
            d.mkdir(parents=True, exist_ok=True)
            (d / f"{key.custom_id}.json").write_text(json.dumps({"run": key.id, "results": [
                {"name": "g", "status": verdict, "explanation": "", "critical": False}]}), encoding="utf-8")
    s = build_report(series, cases=cases).per_skill["pl/sk"]
    assert s.release_conditions["all_cases_run"] is False and not s.release_ready


def test_attest_refuses_unsafe_names_and_malformed_reports(tmp_path):
    root = make_plugins(tmp_path / "plugins")
    report = write_report(tmp_path / "series", root)
    for plugin, skill in (("pl", "../../x/skills/y"), ("..", "sk"), ("PL", "sk"), ("pl", "sk/..")):
        with pytest.raises(AttestationRefused):
            attest(root, plugin, skill, report, "1.0.0", "Ann", NOW)
    good = json.loads(report.read_text(encoding="utf-8"))
    bad_shapes = [
        {**good, "meta": []},
        {**good, "meta": {**good["meta"], "evaluated": {"skills": ["x"]}}},
        {**good, "meta": {**good["meta"], "evaluated": {"skills": {"pl/sk": 5}}}},
        {**good, "meta": {**good["meta"], "uncovered_cases": None}},
        {**good, "per_skill": {"pl/sk": {**good["per_skill"]["pl/sk"], "release_ready": False,
                                         "release_conditions": ["x"]}}},
        [],
    ]
    for i, data in enumerate(bad_shapes):
        path = tmp_path / f"bad{i}.json"
        path.write_text(json.dumps(data), encoding="utf-8")
        with pytest.raises(AttestationRefused):
            attest(root, "pl", "sk", path, "1.0.0", "Ann", NOW)
    assert not attestation_path(root, "pl", "sk").exists()


def test_decided_at_is_utc(tmp_path):
    root = make_plugins(tmp_path / "plugins")
    local = datetime(2026, 12, 8, 12, 30, 0, tzinfo=timezone(timedelta(hours=2)))
    path = attest(root, "pl", "sk", write_report(tmp_path / "series", root), "1.0.0", "Ann", local)
    assert yaml.safe_load(path.read_text(encoding="utf-8"))["decided_at"] == "2026-12-08T10:30:00+00:00"


def test_release_status_honours_version_and_unreadable_cases(tmp_path):
    root = make_plugins(tmp_path / "plugins")
    for t in ("hard", "valid", "incomplete", "injection"):
        (root / "pl" / "evals" / "sk" / t).mkdir()
        (root / "pl" / "evals" / "sk" / t / "case.yaml").write_text(CASE.format(t=t), encoding="utf-8")
    attest(root, "pl", "sk", write_report(tmp_path / "series", root), "0.11.2", "Ann", NOW)
    st = plugin_release_status(root)["pl"]
    assert st["other_version"] == ["sk"] and st["release_ready"] is False
    bad = root / "pl" / "evals" / "broken" / "valid"
    bad.mkdir(parents=True)
    (bad / "case.yaml").write_text("schema_version: '9'\n", encoding="utf-8")
    st = plugin_release_status(root)["pl"]
    assert st["unreadable_cases"] == ["broken"] and st["release_ready"] is False


def test_clis_refuse_without_plugins_folder(tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(tmp_path)
    report = tmp_path / "report.json"
    report.write_text("{}", encoding="utf-8")
    assert _load("skill_attest").main(["attest", "--plugin", "pl", "--skill", "sk", "--report", str(report),
                                       "--version", "1.0.0", "--by", "Ann"]) == 2
    assert "repository root" in capsys.readouterr().err
    assert _load("skill_eval").main(["status", "--attestations"]) == 2
    assert "repository root" in capsys.readouterr().err
    # from a folder holding plugins/, the default is ./plugins
    make_plugins(tmp_path / "plugins")
    good = write_report(tmp_path / "series", tmp_path / "plugins")
    assert _load("skill_attest").main(["attest", "--plugin", "pl", "--skill", "sk", "--report", str(good),
                                       "--version", "1.0.0", "--by", "Ann"]) == 0
    assert attestation_path(tmp_path / "plugins", "pl", "sk").is_file()


def test_release_target_is_the_plugin_version_in_plugin_json(tmp_path, capsys):
    """I4: attesting at the version in plugin.json (1.1.0) makes the plugin "1.1.0 allowed"; an older attestation
    counts as another version, and an unreadable plugin.json allows nothing."""
    cli = _load("skill_eval")
    root = make_plugins(tmp_path / "plugins", version="1.1.0")
    for t in ("hard", "valid", "incomplete", "injection"):
        (root / "pl" / "evals" / "sk" / t).mkdir()
        (root / "pl" / "evals" / "sk" / t / "case.yaml").write_text(CASE.format(t=t), encoding="utf-8")
    report = write_report(tmp_path / "series", root)
    attest(root, "pl", "sk", report, "1.0.0", "Ann", NOW)
    st = plugin_release_status(root)["pl"]
    assert st["target"] == "1.1.0" and st["other_version"] == ["sk"] and st["release_ready"] is False
    assert cli.main(["status", "--attestations", "--plugins-root", str(root)]) == 0
    assert "pl: not yet 1.1.0" in capsys.readouterr().out
    attestation_path(root, "pl", "sk").unlink()
    attest(root, "pl", "sk", report, "1.1.0", "Ann", NOW)
    assert plugin_release_status(root)["pl"]["release_ready"] is True
    assert cli.main(["status", "--attestations", "--plugins-root", str(root)]) == 0
    assert "pl: 1.1.0 allowed" in capsys.readouterr().out
    (root / "pl" / ".claude-plugin" / "plugin.json").write_text("{", encoding="utf-8")
    st = plugin_release_status(root)["pl"]
    assert st["target"] is None and st["release_ready"] is False
