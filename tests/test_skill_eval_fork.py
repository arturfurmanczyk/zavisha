"""skill_eval.py fork: copy a series to regrade its stored answers after case edits (task 15a).

Fakes only: the batch client is FakeBatchClient, git_info is patched, no subprocess starts."""
import json
import shutil

import pytest

from fakes.fake_batches import FakeBatchClient, succeeded
from test_skill_eval_cli import DEMO_PLUGINS, FAKE_KEY, _script, cli, env  # noqa: F401 (env is a fixture)
from zavisha_core.eval.budget import spent
from zavisha_core.eval.judges import _vote_id
from zavisha_core.eval.suite import RunKey

FAIL_JSON = '{"verdict": "fail", "reason": "does not meet the criterion"}'


def _series_with_grades(tmp_path, monkeypatch):
    """A copied plugin tree and a series run and graded (claude-batch) with fakes."""
    root = tmp_path / "plugins"
    shutil.copytree(DEMO_PLUGINS, root)
    series = tmp_path / "series"
    assert cli.main(["plan", "--out", str(series), "--plugins-root", str(root), "--runs", "1"]) == 0
    fake = FakeBatchClient(_script(series))
    monkeypatch.setattr(cli, "make_client", lambda api_key: fake)
    assert cli.main(["run", "--series", str(series), "--max-usd", "5", "--poll", "0"]) == 0
    assert cli.main(["grade", "--series", str(series), "--judge", "claude-batch", "--max-usd", "5",
                     "--poll", "0"]) == 0
    return root, series, fake


def _edit_case(root, case="valid", old="nothing is added.", new="nothing is added; no example is invented."):
    path = root / "demo" / "evals" / "extract-terms" / case / "case.yaml"
    text = path.read_text(encoding="utf-8")
    assert old in text
    path.write_text(text.replace(old, new), encoding="utf-8")


def _meta(series):
    return json.loads((series / "series.json").read_text(encoding="utf-8"))


def test_fork_refuses_when_a_skill_changed(tmp_path, env, monkeypatch, capsys):
    root, series, _ = _series_with_grades(tmp_path, monkeypatch)
    skill_md = root / "demo" / "skills" / "extract-terms" / "SKILL.md"
    skill_md.write_text(skill_md.read_text(encoding="utf-8") + "\nOne more line.\n", encoding="utf-8")
    out = tmp_path / "fork"
    capsys.readouterr()
    assert cli.main(["fork", "--from", str(series), "--out", str(out)]) == 2
    err = capsys.readouterr().err
    assert "demo/extract-terms" in err and "new paid series" in err
    assert not out.exists()


def test_fork_refuses_an_existing_out_and_a_folder_without_series(tmp_path, env, monkeypatch, capsys):
    _, series, _ = _series_with_grades(tmp_path, monkeypatch)
    taken = tmp_path / "taken"
    taken.mkdir()
    capsys.readouterr()
    assert cli.main(["fork", "--from", str(series), "--out", str(taken)]) == 2
    assert "already exists" in capsys.readouterr().err
    empty = tmp_path / "empty"
    empty.mkdir()
    assert cli.main(["fork", "--from", str(empty), "--out", str(tmp_path / "x")]) == 2
    assert "series.json" in capsys.readouterr().err
    assert not (tmp_path / "x").exists()


def test_fork_refuses_an_out_inside_a_repository(tmp_path, env, monkeypatch, capsys):
    _, series, _ = _series_with_grades(tmp_path, monkeypatch)
    (tmp_path / "repo" / ".git").mkdir(parents=True)
    capsys.readouterr()
    assert cli.main(["fork", "--from", str(series), "--out", str(tmp_path / "repo" / "fork")]) == 2
    assert "outside" in capsys.readouterr().err
    assert not (tmp_path / "repo" / "fork").exists()


def test_fork_refuses_while_a_round_is_open(tmp_path, env, monkeypatch, capsys):
    _, series, _ = _series_with_grades(tmp_path, monkeypatch)
    (series / "judge_rounds" / "99.json").write_text(json.dumps({"batch_id": "msgbatch_open", "applied": False}),
                                                     encoding="utf-8")
    capsys.readouterr()
    assert cli.main(["fork", "--from", str(series), "--out", str(tmp_path / "fork")]) == 2
    assert "open" in capsys.readouterr().err
    assert not (tmp_path / "fork").exists()


def test_fork_copies_the_series_and_records_its_origin(tmp_path, env, monkeypatch, capsys):
    root, series, _ = _series_with_grades(tmp_path, monkeypatch)
    old = _meta(series)
    (series / "native").mkdir(exist_ok=True)
    (series / "native" / "ledger.jsonl").write_text(
        '{"id": "demo-1", "status": "started", "cap_usd": 3.0, "cases": null}\n'
        '{"id": "demo-1", "status": "done", "cost_usd": 0.25}\n', encoding="utf-8")
    (series / "local" / "gemma").mkdir(parents=True)
    (series / "local" / "gemma" / "series.json").write_text("{}", encoding="utf-8")
    _edit_case(root)
    monkeypatch.setattr(cli, "git_info", lambda path: {"git_commit": "beef01", "git_dirty": True})
    out = tmp_path / "fork"
    capsys.readouterr()
    assert cli.main(["fork", "--from", str(series), "--out", str(out)]) == 0
    printed = capsys.readouterr().out
    assert "demo/extract-terms" in printed

    before = sorted(p.relative_to(series).as_posix() for p in series.rglob("*") if p.is_file()
                    and p != series / "series.json")
    after = sorted(p.relative_to(out).as_posix() for p in out.rglob("*") if p.is_file() and p != out / "series.json")
    assert before == after and any(p.startswith("runs/") for p in after)
    assert any(p.startswith("rounds/") for p in after) and any(p.startswith("judge_rounds/") for p in after)
    assert any(p.startswith("grades/") for p in after)
    assert "native/ledger.jsonl" in after and "local/gemma/series.json" in after

    meta = _meta(out)
    assert meta["forked_from"] == {"path": series.resolve().as_posix(), "git_commit": "c0ffee",
                                   "cases": old["evaluated"]["cases"]}
    assert meta["cases_changed"] == ["demo/extract-terms"]
    assert meta["evaluated"]["cases"]["demo/extract-terms"] != old["evaluated"]["cases"]["demo/extract-terms"]
    assert meta["evaluated"]["skills"] == old["evaluated"]["skills"]
    assert meta["evaluated"]["git_commit"] == "beef01" and meta["evaluated"]["git_dirty"] is True
    assert meta["keys"] == old["keys"] and meta["id"] == "fork"
    assert _meta(series) == old  # the source series is never changed

    # the same money, shown as spent in both; nothing new
    assert spent(out) == pytest.approx(spent(series)) and spent(out) > 0
    assert cli.main(["status", "--series", str(out)]) == 0
    status = capsys.readouterr().out
    assert cli.main(["status", "--series", str(series)]) == 0
    assert status.split("spent_usd:")[1].split()[0] == capsys.readouterr().out.split("spent_usd:")[1].split()[0]


def test_fork_without_case_changes_records_an_empty_list(tmp_path, env, monkeypatch):
    _, series, _ = _series_with_grades(tmp_path, monkeypatch)
    out = tmp_path / "fork"
    assert cli.main(["fork", "--from", str(series), "--out", str(out)]) == 0
    assert _meta(out)["cases_changed"] == []


def test_claude_batch_grade_on_a_fork_passes_the_digest_check_and_rejudges_only_changed_criteria(
        tmp_path, env, monkeypatch, capsys):
    root, series, _ = _series_with_grades(tmp_path, monkeypatch)
    _edit_case(root)
    # The source series now refuses a paid step (cases changed since plan); the fork does not.
    with pytest.raises(cli.Stop, match="changed since plan"):
        cli._check_digests(_meta(series), cli._cases(_meta(series)))
    out = tmp_path / "fork"
    assert cli.main(["fork", "--from", str(series), "--out", str(out)]) == 0
    cli._check_digests(_meta(out), cli._cases(_meta(out)))  # no Stop

    # Freshness before the regrade: the old verdict of the changed rubric is stale, so those runs are unverified.
    cli.main(["report", "--series", str(out)])
    stale = json.loads((out / "report.json").read_text(encoding="utf-8"))["meta"]["stale_grades"]
    valid_ids = {RunKey("demo", "extract-terms", "valid", arm, 1).custom_id for arm in ("with", "without")}
    assert sorted(stale) == sorted(f"grades/claude-batch/{cid}.json#rubric" for cid in valid_ids)

    script = {}
    for k in (RunKey("demo", "extract-terms", "valid", arm, 1) for arm in ("with", "without")):
        for v in (1, 2, 3):
            script[_vote_id(f"{k.custom_id}__rubric", v)] = [succeeded([{"type": "text", "text": FAIL_JSON}])]
    fake = FakeBatchClient(script)
    monkeypatch.setattr(cli, "make_client", lambda api_key: fake)
    capsys.readouterr()
    assert cli.main(["grade", "--series", str(out), "--judge", "claude-batch", "--max-usd", "5", "--poll", "0"]) == 0
    assert len(fake.created) == 1 and len(fake.created[0]) == 2 * 3  # only the changed criterion, both arms
    assert FAKE_KEY not in capsys.readouterr().out

    cli.main(["report", "--series", str(out)])
    report = json.loads((out / "report.json").read_text(encoding="utf-8"))
    assert report["meta"]["stale_grades"] == []
    assert report["per_skill"]["demo/extract-terms"]["pass_with"] < 1.0  # the new verdict counts
    # the source series keeps its own grades
    src = json.loads((series / "grades" / "claude-batch" / f"{RunKey('demo', 'extract-terms', 'valid', 'with', 1).custom_id}.json")
                     .read_text(encoding="utf-8"))
    assert src["verdicts"]["rubric"]["verdict"] == "pass"


def test_deterministic_grades_on_a_fork_follow_the_changed_graders(tmp_path, env, monkeypatch):
    root, series, _ = _series_with_grades(tmp_path, monkeypatch)
    _edit_case(root, old="pattern: 'backorder'", new="pattern: 'backorder-that-never-appears'")
    out = tmp_path / "fork"
    assert cli.main(["fork", "--from", str(series), "--out", str(out)]) == 0
    cli.main(["report", "--series", str(out)])
    stale = json.loads((out / "report.json").read_text(encoding="utf-8"))["meta"]["stale_grades"]
    valid_ids = {RunKey("demo", "extract-terms", "valid", arm, 1).custom_id for arm in ("with", "without")}
    assert sorted(stale) == sorted(f"grades/deterministic/{cid}.json" for cid in valid_ids)
    monkeypatch.setattr(cli, "make_client", lambda api_key: FakeBatchClient({}))
    assert cli.main(["grade", "--series", str(out), "--judge", "claude-batch", "--max-usd", "5", "--poll", "0"]) == 0
    cli.main(["report", "--series", str(out)])
    report = json.loads((out / "report.json").read_text(encoding="utf-8"))
    assert report["meta"]["stale_grades"] == []
    assert report["per_skill"]["demo/extract-terms"]["pass_with"] < 1.0


def test_report_of_a_fork_names_its_origin_and_claims_no_new_runs(tmp_path, env, monkeypatch):
    root, series, _ = _series_with_grades(tmp_path, monkeypatch)
    _edit_case(root)
    out = tmp_path / "fork"
    assert cli.main(["fork", "--from", str(series), "--out", str(out)]) == 0
    cli.main(["report", "--series", str(out)])
    md = (out / "report.md").read_text(encoding="utf-8")
    line = (f"Forked from {series.resolve().as_posix()} (commit c0ffee): stored answers graded again after case "
            "changes in: demo/extract-terms; skills unchanged.")
    assert line in md
    report = json.loads((out / "report.json").read_text(encoding="utf-8"))
    assert report["meta"]["forked_from"]["git_commit"] == "c0ffee"
    assert report["meta"]["cases_changed"] == ["demo/extract-terms"]
    cli.main(["report", "--series", str(series)])
    source = json.loads((series / "report.json").read_text(encoding="utf-8"))
    assert report["meta"]["runs"] == source["meta"]["runs"]  # the same stored runs, no new ones
    assert report["cost_usd"] == source["cost_usd"]
    assert "Forked from" not in (series / "report.md").read_text(encoding="utf-8")


# ----- fix round 1: native answers are graded deterministically like queue answers -------------------------------

from test_skill_eval_cli import NATIVE_ANSWER, LlmRunner  # noqa: E402
from zavisha_core.eval.native import native_dir  # noqa: E402

NATIVE_KEY = RunKey("demo", "extract-terms", "valid", "with", 1)


def _series_with_native(tmp_path, monkeypatch):
    root = tmp_path / "plugins"
    shutil.copytree(DEMO_PLUGINS, root)
    series = tmp_path / "series"
    assert cli.main(["plan", "--out", str(series), "--plugins-root", str(root), "--runs", "1",
                     "--skills", "extract-terms"]) == 0
    script = _script(series)
    for v in (1, 2, 3):
        script[_vote_id(f"{NATIVE_KEY.custom_id}__rubric", v)].append(
            succeeded([{"type": "text", "text": '{"verdict": "pass", "reason": "ok"}'}]))
    fake = FakeBatchClient(script)
    monkeypatch.setattr(cli, "make_client", lambda api_key: fake)
    monkeypatch.setattr(cli, "run_bounded", LlmRunner())
    monkeypatch.setattr(cli, "which", lambda name: {"claude": "C:/fake/claude.exe"}.get(name, cli.shutil.which(name)))
    assert cli.main(["run", "--series", str(series), "--max-usd", "5", "--poll", "0"]) == 0
    assert cli.main(["native", "--series", str(series), "--plugin", "demo", "--max-usd", "5",
                     "--cases", "extract-terms/valid"]) == 0
    assert cli.main(["grade", "--series", str(series), "--judge", "claude-batch", "--max-usd", "5", "--poll", "0"]) == 0
    return root, series


def _native_fidelity(series):
    cli.main(["report", "--series", str(series)])
    report = json.loads((series / "report.json").read_text(encoding="utf-8"))
    return report, next(c for c in report["fidelity"]["cases"] if c["case"].endswith("valid"))


def _det_file(series):
    return native_dir(series) / "grades" / "deterministic" / f"{NATIVE_KEY.custom_id}.json"


def test_grade_regrades_native_answers_deterministically(tmp_path, env, monkeypatch):
    _, series = _series_with_native(tmp_path, monkeypatch)
    data = json.loads(_det_file(series).read_text(encoding="utf-8"))
    names = {r["name"]: r["status"] for r in data["results"]}
    # every regex grader of the case, not only the ones the runner reported, graded on the stored answer
    assert names == {"first-line-format": "passed", "has-backorder": "passed", "has-return-window": "passed"}
    assert data["graders_digest"]
    _, fid = _native_fidelity(series)
    assert fid["native"] == "passed"
    assert "Native regex results come from `grade`" in (series / "report.md").read_text(encoding="utf-8")


def test_native_answer_flips_under_a_changed_regex_in_a_fork(tmp_path, env, monkeypatch, capsys):
    root, series = _series_with_native(tmp_path, monkeypatch)
    _edit_case(root, old="pattern: 'backorder'", new="pattern: 'backorder-that-never-appears'")
    out = tmp_path / "fork"
    assert cli.main(["fork", "--from", str(series), "--out", str(out)]) == 0
    # before the regrade the native grade file is stale: listed, and the run is not counted as passed
    report, fid = _native_fidelity(out)
    assert any(s.startswith("native/grades/deterministic/") for s in report["meta"]["stale_grades"])
    assert fid["native"] != "passed"
    capsys.readouterr()
    assert cli.main(["grade", "--series", str(out), "--judge", "claude-batch", "--max-usd", "5", "--poll", "0"]) == 0
    assert "native" in capsys.readouterr().out
    data = json.loads(_det_file(out).read_text(encoding="utf-8"))
    assert {r["name"]: r["status"] for r in data["results"]}["has-backorder"] == "failed"
    report, fid = _native_fidelity(out)
    assert fid["native"] == "failed" and report["meta"]["stale_grades"] == []
    # the source series keeps the runner's result and its own regraded file
    assert json.loads(_det_file(series).read_text(encoding="utf-8"))["results"][1]["status"] == "passed"


def test_report_prefers_the_regraded_native_file_and_falls_back_to_the_runner(tmp_path, env, monkeypatch):
    _, series = _series_with_native(tmp_path, monkeypatch)
    runner_file = native_dir(series) / "grades" / "native" / f"{NATIVE_KEY.custom_id}.json"
    data = json.loads(runner_file.read_text(encoding="utf-8"))
    for r in data["results"]:
        r["status"] = "failed"  # the runner said fail; the regraded file says pass
    runner_file.write_text(json.dumps(data), encoding="utf-8")
    _, fid = _native_fidelity(series)
    assert fid["native"] == "passed"
    _det_file(series).unlink()  # no regraded file: the runner's results are used
    _, fid = _native_fidelity(series)
    assert fid["native"] == "failed"


def test_native_record_without_a_stored_answer_keeps_the_runner_results(tmp_path, env, monkeypatch):
    from zavisha_core.eval.graders import grade_series_deterministic
    from zavisha_core.eval.suite import load_records, save_record
    _, series = _series_with_native(tmp_path, monkeypatch)
    sub = native_dir(series)
    _det_file(series).unlink()
    rec = load_records(sub)[NATIVE_KEY.id]
    save_record(sub, type(rec)(**{**rec.__dict__, "last_message": ""}))
    assert grade_series_deterministic(sub, cli._cases(_meta(series)), native=True) == 0
    assert not _det_file(series).exists()


def test_fork_does_not_copy_the_source_report(tmp_path, env, monkeypatch):
    _, series, _ = _series_with_grades(tmp_path, monkeypatch)
    cli.main(["report", "--series", str(series)])
    assert (series / "report.md").exists() and (series / "report.json").exists()
    out = tmp_path / "fork"
    assert cli.main(["fork", "--from", str(series), "--out", str(out)]) == 0
    assert not (out / "report.md").exists() and not (out / "report.json").exists()
    assert (series / "report.md").exists()  # the source keeps its own
    cli.main(["report", "--series", str(out)])
    assert (out / "report.md").exists()


def test_fork_counts_a_case_removed_since_plan_as_changed(tmp_path, env, monkeypatch):
    _, series, _ = _series_with_grades(tmp_path, monkeypatch)
    # the plan recorded a case digest that the plugin tree no longer has (its evals were removed)
    meta = _meta(series)
    meta["evaluated"]["cases"]["demo/removed-skill"] = "0" * 64
    (series / "series.json").write_text(json.dumps(meta), encoding="utf-8")
    out = tmp_path / "fork"
    assert cli.main(["fork", "--from", str(series), "--out", str(out)]) == 0
    assert _meta(out)["cases_changed"] == ["demo/removed-skill"]
    assert "demo/removed-skill" not in _meta(out)["evaluated"]["cases"]
