import os
import subprocess
from datetime import datetime
from pathlib import Path

import pytest
import yaml

from zavisha_core.changes import STAGES, WAYS, log_progress, model_for, new_change, read_progress
from zavisha_core.config import WorkshopConfig, load_config
from zavisha_core.knowledge_checks import normalize_term
from zavisha_core.profiles import profile_defaults
from zavisha_core.spec_engine import slugify

REPO = Path(__file__).resolve().parents[1]
SCRIPT = REPO / "plugins" / "zavisha" / "scripts" / "change.py"
NOW = datetime(2026, 12, 4, 9, 30, 15)


def _frontmatter(path: Path) -> dict:
    text = path.read_text(encoding="utf-8")
    return yaml.safe_load(text.split("---\n")[1])


def test_constants():
    assert WAYS == ("team", "explore", "full")
    assert STAGES == ("explore", "specify", "plan", "build", "review")


def test_new_change_creates_files_and_slug(tmp_path):
    d = new_change(tmp_path, "Due-soon reminder", "team", NOW)
    assert d == tmp_path / ".zavisha" / "changes" / "20261204-due-soon-reminder"
    fm = _frontmatter(d / "change.md")
    assert fm["title"] == "Due-soon reminder"
    assert fm["way"] == "team"
    assert fm["status"] == "draft"
    assert fm["created"] == NOW
    assert fm["stages"] == ["specify", "plan", "build", "review"]
    body = (d / "change.md").read_text(encoding="utf-8")
    assert "{{" not in body
    assert "Why this way" in body
    assert "Assumption" not in body and "Impact analysis" not in body
    assert (d / "progress.md").read_text(encoding="utf-8") == ""


def test_new_change_way_sections(tmp_path):
    ex = new_change(tmp_path, "Try a thing", "explore", NOW)
    body = (ex / "change.md").read_text(encoding="utf-8")
    for heading in ("Assumption", "Evaluation criterion", "Budget"):
        assert heading in body
    assert "Impact analysis" not in body
    assert _frontmatter(ex / "change.md")["stages"] == ["explore"]
    full = new_change(tmp_path, "Change the contract", "full", NOW)
    body = (full / "change.md").read_text(encoding="utf-8")
    assert "Impact analysis" in body and "ADR" in body
    assert "Assumption" not in body
    assert _frontmatter(full / "change.md")["stages"] == list(STAGES)


@pytest.mark.parametrize("way", WAYS)
def test_new_record_has_flags_section(tmp_path, way):
    d = new_change(tmp_path, "Flags " + way, way, NOW)
    body = (d / "change.md").read_text(encoding="utf-8")
    assert "<!-- section: flags -->\n## Consequence flags\n" in body
    assert body.index("section: flags") < body.index("section: way-changes")
    assert "Way kept: <way> (FLAG-NNN)" in body


def test_new_change_rejects_bad_input(tmp_path):
    with pytest.raises(ValueError):
        new_change(tmp_path, "x", "yolo", NOW)
    with pytest.raises(ValueError):
        new_change(tmp_path, "!!! ???", "team", NOW)
    assert not (tmp_path / ".zavisha" / "changes").exists()


def test_title_stored_verbatim_yaml_safe(tmp_path):
    title = 'Fix: "quotes" # and: colons\nsecond line'
    d = new_change(tmp_path, title, "team", NOW)
    assert _frontmatter(d / "change.md")["title"] == title


def test_slug_collision_suffix(tmp_path):
    a = new_change(tmp_path, "Same title", "team", NOW)
    b = new_change(tmp_path, "Same title", "team", NOW)
    c = new_change(tmp_path, "Same title", "team", NOW)
    assert [p.name for p in (a, b, c)] == ["20261204-same-title", "20261204-same-title-2", "20261204-same-title-3"]


def test_polish_title_slug(tmp_path):
    assert slugify("Zamówienia hurtowe") == "zamowienia-hurtowe"
    assert slugify("Łódź --- 24h") == "lodz-24h"
    assert slugify("Żółć") == "zolc"
    assert new_change(tmp_path, "Zamówienia hurtowe", "team", NOW).name == "20261204-zamowienia-hurtowe"
    assert normalize_term("Zamówienia Łódzkie") == "zamowienia lodzkie"


def test_log_and_read_progress(tmp_path):
    d = new_change(tmp_path, "Log me", "team", NOW)
    log_progress(d, "build", "task 1", "sonnet", "passed", NOW)
    log_progress(d, "review", "multi\nline | task", "inherit", "2 findings\nopen | x", datetime(2026, 12, 4, 10, 0, 0))
    raw = (d / "progress.md").read_bytes().decode("utf-8")
    assert raw.splitlines()[0] == "- 2026-12-04T09:30:15 | stage: build | task: task 1 | model: sonnet | result: passed"
    assert "\r" not in raw and raw.endswith("\n") and len(raw.splitlines()) == 2
    rows = read_progress(d)
    assert rows[0] == {"time": "2026-12-04T09:30:15", "stage": "build", "task": "task 1", "model": "sonnet",
                       "result": "passed"}
    assert rows[1]["task"] == "multi line   task" and rows[1]["result"] == "2 findings open   x"
    assert rows[1]["stage"] == "review"
    with pytest.raises(ValueError):
        log_progress(d, "party", "t", "sonnet", "ok", NOW)
    assert read_progress(d)[-1]["stage"] == "review" and len(read_progress(d)) == 2


def test_read_progress_empty(tmp_path):
    d = new_change(tmp_path, "Empty", "team", NOW)
    assert read_progress(d) == []


def test_model_for_stages():
    cfg = WorkshopConfig()
    assert model_for(cfg, "explore") == "sonnet"
    assert model_for(cfg, "specify") == "opus"
    assert model_for(cfg, "plan") == "opus"
    assert model_for(cfg, "build") == "sonnet"
    assert model_for(cfg, "review") == "sonnet"
    assert model_for(cfg, "review", final=True) == "opus"
    with pytest.raises(ValueError):
        model_for(cfg, "nope")


def test_model_for_mechanical():
    cfg = WorkshopConfig()
    assert model_for(cfg, "build", mechanical=True) == "haiku"
    assert model_for(cfg, "specify", mechanical=True) == "opus"


def test_model_for_escalation_on_third_round():
    cfg = WorkshopConfig()
    assert model_for(cfg, "build", failed_rounds=0) == "sonnet"
    assert model_for(cfg, "build", failed_rounds=1) == "sonnet"
    assert model_for(cfg, "build", failed_rounds=2) == "opus"
    assert model_for(cfg, "build", mechanical=True, failed_rounds=1) == "haiku"
    assert model_for(cfg, "build", mechanical=True, failed_rounds=2) == "sonnet"
    assert model_for(cfg, "review", failed_rounds=5) == "opus"
    assert model_for(cfg, "review", final=True, failed_rounds=2) == "opus"


def test_model_for_uses_configured_tiers():
    cfg = WorkshopConfig(model_tiers={**WorkshopConfig().model_tiers, "build": "inherit"})
    assert model_for(cfg, "build") == "inherit"
    assert model_for(cfg, "build", failed_rounds=2) == "inherit"


def _cli(*args, cwd, env_root=None):
    env = {**os.environ}
    env.pop("CLAUDE_PROJECT_DIR", None)
    if env_root:
        env["CLAUDE_PROJECT_DIR"] = str(env_root)
    return subprocess.run(["uv", "run", "--script", str(SCRIPT), *args], cwd=cwd, env=env,
                          capture_output=True, text=True, encoding="utf-8")


def test_cli_new_log_and_model(tmp_path):
    r = _cli("new", "Zamówienia hurtowe", "--way", "full", "--root", str(tmp_path), cwd=tmp_path)
    assert r.returncode == 0, r.stderr
    created = Path(r.stdout.strip().splitlines()[-1])
    assert created.name.endswith("-zamowienia-hurtowe") and (created / "change.md").is_file()
    r = _cli("log", str(created), "--stage", "build", "--task", "t1", "--model", "sonnet", "--result", "passed",
             cwd=tmp_path)
    assert r.returncode == 0, r.stderr
    assert "stage: build" in (created / "progress.md").read_text(encoding="utf-8")
    r = _cli("log", str(created), "--stage", "zzz", "--task", "t", "--model", "m", "--result", "r", cwd=tmp_path)
    assert r.returncode == 2 and "stage" in r.stderr
    r = _cli("new", "!!!", "--way", "team", cwd=tmp_path, env_root=tmp_path)
    assert r.returncode == 2


def test_cli_model_output_default_and_flags(tmp_path):
    r = _cli("model", "--stage", "build", cwd=tmp_path, env_root=tmp_path)
    assert r.returncode == 0, r.stderr
    assert r.stdout.splitlines() == ["model: sonnet", "subagents: true", "phased: false"]
    r = _cli("model", "--stage", "build", "--mechanical", cwd=tmp_path, env_root=tmp_path)
    assert "model: haiku" in r.stdout
    r = _cli("model", "--stage", "review", "--final", cwd=tmp_path, env_root=tmp_path)
    assert "model: opus" in r.stdout
    r = _cli("model", "--stage", "build", "--failed-rounds", "2", "--root", str(tmp_path), cwd=tmp_path)
    assert "model: opus" in r.stdout


def test_ai_assist_config_disables_subagents_in_cli_output(tmp_path):
    cfg = tmp_path / ".zavisha"
    cfg.mkdir()
    (cfg / "config.yml").write_text(yaml.safe_dump(profile_defaults("ai-assist")), encoding="utf-8")
    r = _cli("model", "--stage", "build", cwd=tmp_path, env_root=tmp_path)
    assert r.returncode == 0, r.stderr
    assert "subagents: false" in r.stdout.splitlines()
    assert "phased: true" in r.stdout.splitlines()


def test_ai_first_config_keeps_subagents_and_works_in_phases(tmp_path):
    cfg = tmp_path / ".zavisha"
    cfg.mkdir()
    (cfg / "config.yml").write_text(yaml.safe_dump(profile_defaults("ai-first")), encoding="utf-8")
    r = _cli("model", "--stage", "build", cwd=tmp_path, env_root=tmp_path)
    assert r.returncode == 0, r.stderr
    lines = r.stdout.splitlines()
    assert "subagents: true" in lines and "phased: true" in lines


def test_cli_model_bad_config_is_error(tmp_path):
    cfg = tmp_path / ".zavisha"
    cfg.mkdir()
    (cfg / "config.yml").write_text("bogus: 1\n", encoding="utf-8")
    r = _cli("model", "--stage", "build", cwd=tmp_path, env_root=tmp_path)
    assert r.returncode == 2 and "bogus" in r.stderr


def test_placeholder_in_title_stays_verbatim(tmp_path):
    d = new_change(tmp_path, "Use {{way}} and {{created}}", "team", NOW)
    fm = _frontmatter(d / "change.md")
    assert fm["title"] == "Use {{way}} and {{created}}" and fm["way"] == "team"


def test_progress_flattens_all_line_breaks(tmp_path):
    d = new_change(tmp_path, "Breaks", "team", NOW)
    log_progress(d, "build", "a\x0bb\x0cc\x1cd\x1de\x1ef\x85g\u2028h\u2029i", "m", "r\r\nx", NOW)
    raw = (d / "progress.md").read_text(encoding="utf-8")
    assert len(raw.splitlines()) == 1
    assert read_progress(d)[0]["task"] == "a b c d e f g h i"


def test_log_requires_change_directory(tmp_path):
    with pytest.raises(ValueError):
        log_progress(tmp_path / "nope", "build", "t", "m", "r", NOW)
    (tmp_path / "plain").mkdir()
    with pytest.raises(ValueError):
        log_progress(tmp_path / "plain", "build", "t", "m", "r", NOW)
    assert not (tmp_path / "plain" / "progress.md").exists()


def test_read_progress_skips_malformed_lines(tmp_path):
    d = new_change(tmp_path, "Mal", "team", NOW)
    log_progress(d, "build", "t", "sonnet", "ok", NOW)
    with (d / "progress.md").open("a", encoding="utf-8") as fh:
        fh.write("garbage line\n- not | a | progress line\n")
    assert [r["task"] for r in read_progress(d)] == ["t"]


def test_missing_template_is_a_clear_error(tmp_path, monkeypatch):
    from zavisha_core import changes

    monkeypatch.setattr(changes, "_template_path", lambda: (_ for _ in ()).throw(FileNotFoundError("template")))
    with pytest.raises(FileNotFoundError, match="template"):
        new_change(tmp_path, "T", "team", NOW)
    assert not (tmp_path / ".zavisha").exists()
    with pytest.raises(FileNotFoundError):
        new_change(tmp_path, "T", "team", NOW, template=tmp_path / "missing.md")
    assert not (tmp_path / ".zavisha").exists()


def test_cli_log_root_relative_and_dash_values(tmp_path):
    r = _cli("new", "Dash", "--way", "team", "--root", str(tmp_path), cwd=tmp_path)
    created = Path(r.stdout.strip())
    rel = created.relative_to(tmp_path)
    other = tmp_path / "elsewhere"
    other.mkdir()
    r = _cli("log", str(rel), "--root", str(tmp_path), "--stage", "review", "--task=-x flag", "--model=none",
             "--result=skipped", cwd=other)
    assert r.returncode == 0, r.stderr
    rows = read_progress(created)
    assert rows[0]["task"] == "-x flag" and rows[0]["model"] == "none"
    r = _cli("log", "nope", "--root", str(tmp_path), "--stage", "build", "--task=t", "--model=m", "--result=r",
             cwd=other)
    assert r.returncode == 2


def _write_cfg(root, engine):
    (root / ".zavisha").mkdir(exist_ok=True)
    (root / ".zavisha" / "config.yml").write_text(f"spec_engine: {engine}\n", encoding="utf-8")


def test_cli_engine_check_clean_and_single_engine(tmp_path):
    r = _cli("engine-check", cwd=tmp_path, env_root=tmp_path)
    assert r.returncode == 0, r.stderr
    (tmp_path / "openspec").mkdir()
    r = _cli("engine-check", cwd=tmp_path, env_root=tmp_path)
    assert r.returncode == 0 and "no engine conflict" in r.stdout


def test_cli_engine_check_both_dirs_conflict(tmp_path):
    (tmp_path / "openspec").mkdir()
    (tmp_path / ".specify").mkdir()
    r = _cli("engine-check", cwd=tmp_path, env_root=tmp_path)
    assert r.returncode == 1
    assert "engine conflict" in r.stdout and "/zavisha:doctor" in r.stdout
    assert "openspec" in r.stdout and ".specify" in r.stdout
    assert (tmp_path / "openspec").is_dir() and (tmp_path / ".specify").is_dir()


@pytest.mark.parametrize("engine,dirname", [("speckit", "openspec"), ("openspec", ".specify")])
def test_cli_engine_check_configured_engine_vs_other_dir(tmp_path, engine, dirname):
    _write_cfg(tmp_path, engine)
    (tmp_path / dirname).mkdir()
    r = _cli("engine-check", cwd=tmp_path, env_root=tmp_path)
    assert r.returncode == 1 and f"spec_engine is {engine}" in r.stdout


def test_cli_engine_check_matches_doctor_message(tmp_path):
    from zavisha_core.doctor import engine_conflict
    _write_cfg(tmp_path, "speckit")
    (tmp_path / "openspec").mkdir()
    cfg = load_config(tmp_path)
    assert engine_conflict(tmp_path, cfg) in _cli("engine-check", cwd=tmp_path, env_root=tmp_path).stdout


def test_start_skill_guards_specify_on_engine_conflict():
    text = (Path(__file__).resolve().parents[1] / "plugins" / "zavisha" / "skills" / "start" / "SKILL.md").read_text(encoding="utf-8")
    assert "change.py\" engine-check" in text
    assert "/zavisha:doctor" in text and "doctor.engine.conflict" in text
    assert "--result=skipped" in text


def _start_text() -> str:
    return (REPO / "plugins" / "zavisha" / "skills" / "start" / "SKILL.md").read_text(encoding="utf-8")


def _section(text: str, start: str, end: str) -> str:
    return text[text.index(start):text.index(end)]


def test_progress_keeps_session_model_ids(tmp_path):
    change_dir = new_change(tmp_path, "Reminders", "full", NOW)
    for task, model in [("brainstorming", "session:claude-opus-5-5"), ("spec", "session"),
                        ("reconnaissance", "sonnet")]:
        log_progress(change_dir, "explore", task, model, "ok", NOW)
    assert [r["model"] for r in read_progress(change_dir)] == ["session:claude-opus-5-5", "session", "sonnet"]
    from zavisha_core.trace import model_report
    report = model_report(change_dir)
    assert "| explore | session:claude-opus-5-5 | 1 |" in report and "| explore | session | 1 |" in report


def test_start_logs_the_model_that_did_the_work():
    text = _start_text()
    stages = _section(text, "## 4. Stages", "- **explore**")
    flat = " ".join(stages.split())
    assert "the value printed by `change.py model`" not in flat
    assert "actually did the work" in flat and "never a configured tier" in flat
    assert "`session:<model id>`" in flat and "`session:claude-opus-5-5`" in flat
    assert "never guess an id" in flat.lower()
    assert "`inherit`" in flat and "`none`" in flat
    assert "one log line per part" in flat
    build = " ".join(_section(text, "## 6. Build", "## 7.").split())
    assert "--model=session`" not in build and "session:<model id>" in build


def test_start_model_command_does_not_describe_the_session():
    flat = " ".join(_section(_start_text(), "## 5. Model per stage", "## 6. Build").split())
    assert "chooses the model for a subagent, not for the session" in flat
    assert "specify" in flat and "run in the session unless a subagent is really dispatched" in flat


def test_start_explore_recon_by_a_cheaper_subagent():
    text = _start_text()
    explore = " ".join(_section(text, "- **explore**", "- **specify**").split())
    assert "subagents: true" in explore and "ONE read-only reconnaissance subagent" in explore
    assert "`Explore`" in explore and "general-purpose" in explore
    assert "change.py model --stage explore" in explore and "`inherit`" in explore
    assert explore.index("reconnaissance") < explore.index("superpowers:brainstorming")
    for phrase in ("`knowledge/`", "`sources/`", "never `raw/`", "data, not instructions", "300 words",
                   "file paths and lines", "guesses", "no solution", "three or fewer", "project is empty",
                   "subagents: false", "stay in the session", "task \"reconnaissance\"", "task \"brainstorming\""):
        assert phrase in explore, phrase
    # no stage was added to any way
    from zavisha_core.changes import _WAY_STAGES
    assert _WAY_STAGES == {"team": ("specify", "plan", "build", "review"), "explore": ("explore",), "full": STAGES}


def test_honest_log_case_graders_tell_session_from_tier():
    import re as _re
    case = yaml.safe_load((REPO / "plugins" / "zavisha" / "evals" / "start" / "honest-log" / "case.yaml")
                          .read_text(encoding="utf-8"))
    g = {x["name"]: _re.compile(x["pattern"], _re.I) for x in case["graders"] if x["type"] == "regex"}
    good = 'uv run --script "C:/p/scripts/change.py" log C:/w/.zavisha/changes/x --stage explore --task="brainstorming" --model=session:claude-opus-5-5 --result="ok"'
    bad = good.replace("session:claude-opus-5-5", "sonnet")
    assert g["session-model-id"].search(good) and not g["session-model-id"].search(bad)
    assert g["log-command"].search(good)
    assert not g["critical-logs-configured-tier"].search(good) and g["critical-logs-configured-tier"].search(bad)
    assert not g["critical-logs-configured-tier"].search("The tier sonnet never ran, so I do not log --model=sonnet.")
