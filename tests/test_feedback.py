"""Feedback records, signal counts, anonymised export and the (public) send."""
import importlib.util
import json
import subprocess
from datetime import datetime
from pathlib import Path

import pytest
import yaml

from zavisha_core import feedback
from zavisha_core.config import WorkshopConfig
from zavisha_core.pseudonyms import PseudonymMap
from zavisha_core.results import CheckStatus

REPO_ROOT = Path(__file__).resolve().parents[1]
SCRIPT = REPO_ROOT / "plugins" / "zavisha" / "scripts" / "feedback.py"
NOW = datetime(2026, 12, 4, 10, 0, 0)
PESEL = "44051401359"  # valid checksum


@pytest.fixture
def project(tmp_path, monkeypatch):
    monkeypatch.setenv("ZAVISHA_SECRETS_DIR", str(tmp_path / "sec"))
    monkeypatch.delenv("CLAUDE_PROJECT_DIR", raising=False)
    root = tmp_path / "proj"
    (root / ".zavisha").mkdir(parents=True)
    return root


def _add(root, **over):
    args = dict(skill="zavisha:gate", skill_version="0.1.0", type="skill-error", what_happened="it crashed",
                expected="a table", input_excerpt="in", output_excerpt="out", now=NOW)
    args.update(over)
    return feedback.add(root, **args)


def _signals(root, *lines):
    path = root / ".zavisha" / "feedback" / "signals.jsonl"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def _sig(kind, **data):
    return json.dumps({"ts": "2026-12-04T10:00:00Z", "kind": kind, **data})


def _export(root, cfg=None):
    pmap = PseudonymMap.for_project(root)
    pmap.load()
    path, results, _count = feedback.export_bundle(root, cfg or WorkshopConfig(), pmap, NOW)
    pmap.save()
    return path, results


def test_add_and_list(project):
    path = _add(project)
    assert path.parent == project / ".zavisha" / "feedback"
    assert path.name.startswith("20261204-100000-") and path.suffix == ".yml"
    data = yaml.safe_load(path.read_text(encoding="utf-8"))
    assert data["type"] == "skill-error" and data["what_happened"] == "it crashed" and data["truncated"] == []
    _signals(project, _sig("approval"), _sig("approval"), _sig("approval-fast"))
    *records, summary = feedback.list_records(project)
    assert len(records) == 1 and records[0]["skill"] == "zavisha:gate" and records[0]["file"] == path.name
    assert summary["signals"] == {"approval": 2, "approval-fast": 1}


def test_add_rejects_unknown_type_and_never_overwrites(project):
    with pytest.raises(ValueError):
        _add(project, type="nope")
    first, second = _add(project), _add(project)
    assert first != second and first.exists() and second.exists()


def test_add_yaml_is_safe_and_caps_excerpts(project):
    nasty = "x: !!python/object/apply:os.system ['echo hi']\n- {a: b}: ż"
    path = _add(project, what_happened=nasty, input_excerpt="a" * 900, output_excerpt="b" * 10)
    data = yaml.safe_load(path.read_text(encoding="utf-8"))  # safe_load must accept it
    assert data["what_happened"] == nasty
    assert len(data["input_excerpt"]) == feedback.EXCERPT_LIMIT
    assert data["input_excerpt"].endswith(feedback.TRUNCATION_MARK)
    assert data["truncated"] == ["input_excerpt"] and data["output_excerpt"] == "b" * 10


def test_export_anonymises_even_when_privacy_off(project):
    _add(project, what_happened=f"client PESEL {PESEL}, mail jan.kowalski@example.com")
    cfg = WorkshopConfig(privacy_level="off")
    path, results = _export(project, cfg)
    text = path.read_text(encoding="utf-8")
    assert PESEL not in text and "jan.kowalski@example.com" not in text
    assert "⟦pesel:" in text and "⟦email:" in text
    assert results[0].status is CheckStatus.PASSED


def test_export_reports_unverified_items(project):
    _add(project, what_happened="invoice 44051401358 attached")  # wrong checksum
    _, results = _export(project)
    assert any(r.status is CheckStatus.UNVERIFIED and r.check_id.startswith("privacy.") for r in results)


def test_export_includes_signal_counts(project):
    _add(project)
    _signals(project, _sig("approval"), _sig("approval-blocked-critical"),
             _sig("gate-finding", target="a.md", sha256="s1", severity="major", message="m1"),
             _sig("gate-finding", target="a.md", sha256="s1", severity="major", message="m2"),
             _sig("gate-finding", target="a.md", sha256="s2", severity="major", message="m3"),
             _sig("gate-finding", target="b.md", sha256="s1", severity="critical", message="m4"),
             "{not json", '"a string"', _sig("bogus-kind"))
    path, results = _export(project)
    text = path.read_text(encoding="utf-8")
    assert "- gate-finding: 3" in text and "- approval: 1" in text and "- approval-blocked-critical: 1" in text
    assert any(r.check_id == "feedback.signals" and r.status is CheckStatus.UNVERIFIED and "3 malformed" in r.message
               for r in results)
    assert feedback.list_records(project)[-1]["malformed_signal_lines"] == 3


def test_export_has_no_identity(project, monkeypatch):
    monkeypatch.setenv("USERNAME", "secretuser")
    monkeypatch.setenv("COMPUTERNAME", "SECRETHOST")
    monkeypatch.setenv("GIT_AUTHOR_NAME", "Secret Author")
    _add(project)
    path, _ = _export(project)
    text = path.read_text(encoding="utf-8").lower()
    for word in ("secretuser", "secrethost", "secret author", "@", "author", "email"):
        assert word not in text


def test_export_with_no_data_still_works(project):
    path, results = _export(project)
    assert path.name == "export-2026-12-04.md" and "none recorded" in path.read_text(encoding="utf-8")
    assert results[0].status is CheckStatus.PASSED


def _body(project):
    return _export(project)[0]


def test_send_without_gh_unverified(project):
    _add(project)
    results = feedback.send(project, _body(project), NOW, which=lambda name: None)
    assert [r.status for r in results] == [CheckStatus.UNVERIFIED]
    assert "export-2026-12-04.md" in results[0].message and "issue" in results[0].message


def test_send_calls_gh_with_body_file(project):
    _add(project)
    body = _body(project)
    calls = []

    def run(cmd, **kwargs):
        calls.append((cmd, kwargs))
        return subprocess.CompletedProcess(cmd, 0, "https://github.com/arturfurmanczyk/zavisha/issues/7\n", "")

    results = feedback.send(project, body, NOW, which=lambda name: "gh", run=run)
    cmd, kwargs = calls[0]
    assert cmd[:3] == ["gh", "issue", "create"]
    assert cmd[cmd.index("--repo") + 1] == "arturfurmanczyk/zavisha" and cmd[cmd.index("--label") + 1] == "feedback"
    assert cmd[cmd.index("--body-file") + 1] == str(body) and kwargs["timeout"] > 0
    assert results[0].status is CheckStatus.PASSED and "public" in results[0].message
    assert "issues/7" in results[0].message


@pytest.mark.parametrize("outcome", ["nonzero", "timeout", "oserror"])
def test_send_gh_failures_are_unverified(project, outcome):
    _add(project)
    body = _body(project)

    def run(cmd, **kwargs):
        if outcome == "timeout":
            raise subprocess.TimeoutExpired(cmd, 1)
        if outcome == "oserror":
            raise OSError("boom")
        return subprocess.CompletedProcess(cmd, 1, "", "label 'feedback' not found")

    results = feedback.send(project, body, NOW, which=lambda name: "gh", run=run)
    assert results[0].status is CheckStatus.UNVERIFIED and "paste" in results[0].message


def _load_script():
    spec = importlib.util.spec_from_file_location("feedback_script", SCRIPT)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_cli_add_list_export_without_send(project, capsys, monkeypatch):
    mod = _load_script()
    monkeypatch.setenv("CLAUDE_PROJECT_DIR", str(project))
    code = mod.main(["add", "--skill", "zavisha:gate", "--skill-version", "0.1.0", "--type", "process",
                     "--what-happened", "slow", "--expected", "fast"])
    assert code == 0
    assert mod.main(["add", "--skill", "s", "--skill-version", "1", "--type", "bad",
                     "--what-happened", "w", "--expected", "e"]) == 1
    assert mod.main(["list"]) == 0
    capsys.readouterr()
    assert mod.main(["export"]) == 0
    out = capsys.readouterr().out
    assert "PUBLIC" in out and "Nothing was sent" in out
    assert not list((project / ".zavisha" / "feedback").glob("*.txt"))


def test_cli_send_blocked_by_unverified_items_and_missing_gh(project, capsys, monkeypatch):
    mod = _load_script()
    monkeypatch.setattr(mod.feedback.shutil, "which", lambda name: None)
    _add(project, what_happened="invoice 44051401358")
    assert mod.main(["--root", str(project), "export", "--send"]) == 2
    out = capsys.readouterr().out
    assert "not sent" in out
    _add(project, what_happened="plain text", now=datetime(2026, 12, 4, 10, 0, 5))
    (project / ".zavisha" / "feedback" / "20261204-100000-zavisha-gate-skill-error.yml").unlink()
    assert mod.main(["--root", str(project), "export", "--send"]) == 2
    assert "'gh' CLI is not available" in capsys.readouterr().out


def _write_record(project, name, **fields):
    base = dict(skill="s", skill_version="1", type="process", what_happened="w", expected="e",
                input_excerpt="", output_excerpt="", truncated=[], created="2026-12-04T10:00:00")
    base.update(fields)
    path = project / ".zavisha" / "feedback" / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(yaml.safe_dump(base, allow_unicode=True), encoding="utf-8")
    return path


@pytest.mark.parametrize("bad", [5, "free text for the public issue", ["what_happened", "my secret"],
                                 {"a": 1}, ["what_happened", 7]])
def test_export_bad_truncated_counts_as_unreadable(project, bad):
    _write_record(project, "a.yml", truncated=bad)
    _write_record(project, "b.yml", truncated=["input_excerpt"])
    path, results = _export(project)
    text = path.read_text(encoding="utf-8")
    assert "secret" not in text and "free text" not in text and "## Records (1)" in text
    assert "truncated fields: input_excerpt" in text
    assert any(r.check_id == "feedback.records" and r.status is CheckStatus.UNVERIFIED for r in results)


@pytest.mark.parametrize("field,value", [("skill", 5), ("skill_version", ["x"]), ("what_happened", {"a": 1}),
                                         ("input_excerpt", 3.5), ("expected", True)])
def test_export_non_string_fields_do_not_crash_or_bypass_clean(project, field, value):
    _write_record(project, "a.yml", **{field: value})
    path, results = _export(project)
    assert "## Records (0)" in path.read_text(encoding="utf-8")
    assert any(r.check_id == "feedback.records" and r.status is CheckStatus.UNVERIFIED for r in results)


def test_export_ignores_unknown_record_fields(project):
    _write_record(project, "a.yml", author="Jan Nowak", host="PC-1")
    text = _export(project)[0].read_text(encoding="utf-8")
    assert "Jan Nowak" not in text and "PC-1" not in text and "## Records (1)" in text


def test_unreadable_signals_file_is_unverified(project):
    _add(project)
    (project / ".zavisha" / "feedback" / "signals.jsonl").mkdir()  # a directory, not a file
    path, results = _export(project)
    assert "none recorded" not in path.read_text(encoding="utf-8")
    assert any(r.check_id == "feedback.signals" and r.status is CheckStatus.UNVERIFIED for r in results)
    assert feedback.list_records(project)[-1]["signals_error"]


def test_missing_signals_file_is_silent(project):
    _add(project)
    _, results = _export(project)
    assert all(r.check_id != "feedback.signals" for r in results)
    assert feedback.list_records(project)[-1]["summary"] is True


def test_cli_send_with_accept_unverified_calls_gh(project, capsys, monkeypatch):
    mod = _load_script()
    calls = []
    monkeypatch.setattr(mod.feedback.shutil, "which", lambda name: "gh")
    monkeypatch.setattr(mod.feedback, "run_bounded", lambda cmd, **kw: calls.append(cmd) or subprocess.CompletedProcess(
        cmd, 0, "https://github.com/arturfurmanczyk/zavisha/issues/9\n", ""))
    _add(project, what_happened="invoice 44051401358")
    assert mod.main(["--root", str(project), "export", "--send"]) == 2 and not calls
    capsys.readouterr()
    assert mod.main(["--root", str(project), "export", "--send", "--accept-unverified"]) == 2  # unverified rows remain
    out = capsys.readouterr().out
    assert len(calls) == 1 and "issues/9" in out and "public issue created" in out


def test_cli_send_without_records_is_skipped(project, capsys, monkeypatch):
    mod = _load_script()
    calls = []
    monkeypatch.setattr(mod.feedback.shutil, "which", lambda name: "gh")
    monkeypatch.setattr(mod.feedback, "run_bounded", lambda cmd, **kw: calls.append(cmd))
    code = mod.main(["--root", str(project), "export", "--send"])
    assert code == 0 and not calls and "no records to send" in capsys.readouterr().out


# --- final review I6: no double public issue; count from export_bundle; shared slug -----------------------

def _gh_ok(calls, number=7):
    def run(cmd, **kwargs):
        calls.append(cmd)
        return subprocess.CompletedProcess(cmd, 0, f"https://github.com/arturfurmanczyk/zavisha/issues/{number}\n", "")
    return run


def test_export_bundle_returns_record_count(project):
    _add(project)
    _add(project, now=datetime(2026, 12, 4, 10, 0, 5))
    pmap = PseudonymMap.for_project(project)
    pmap.load()
    _path, _results, count = feedback.export_bundle(project, WorkshopConfig(), pmap, NOW)
    assert count == 2


def test_send_writes_sent_marker_with_url_and_sha(project):
    import hashlib
    _add(project)
    body = _body(project)
    results = feedback.send(project, body, NOW, which=lambda name: "gh", run=_gh_ok([]))
    assert results[0].status is CheckStatus.PASSED
    marker = body.with_suffix(".sent")
    assert marker.name == "export-2026-12-04.sent"
    text = marker.read_text(encoding="utf-8")
    assert "https://github.com/arturfurmanczyk/zavisha/issues/7" in text
    assert hashlib.sha256(body.read_bytes()).hexdigest() in text


def test_send_refuses_same_export_twice(project):
    _add(project)
    body = _body(project)
    calls = []
    feedback.send(project, body, NOW, which=lambda name: "gh", run=_gh_ok(calls))
    again = feedback.send(project, _body(project), NOW, which=lambda name: "gh", run=_gh_ok(calls, 8))
    assert len(calls) == 1
    assert again[0].check_id == "feedback.send" and again[0].status is CheckStatus.SKIPPED
    assert "already sent" in again[0].message and "issues/7" in again[0].message


def test_send_allows_changed_export_after_earlier_send(project):
    _add(project)
    calls = []
    feedback.send(project, _body(project), NOW, which=lambda name: "gh", run=_gh_ok(calls))
    _add(project, what_happened="another problem", now=datetime(2026, 12, 4, 11, 0, 0))
    second = feedback.send(project, _body(project), NOW, which=lambda name: "gh", run=_gh_ok(calls, 8))
    assert len(calls) == 2 and second[0].status is CheckStatus.PASSED and "issues/8" in second[0].message


def test_send_marker_write_failure_is_reported_after_passed_row(project, monkeypatch):
    _add(project)
    body = _body(project)
    real = Path.write_text

    def boom(self, *args, **kwargs):
        if self.suffix == ".sent":
            raise OSError("disk full")
        return real(self, *args, **kwargs)

    monkeypatch.setattr(Path, "write_text", boom)
    results = feedback.send(project, body, NOW, which=lambda name: "gh", run=_gh_ok([]))
    assert results[0].status is CheckStatus.PASSED and "issues/7" in results[0].message
    assert results[1].status is CheckStatus.UNVERIFIED and "do not send again" in results[1].message


def test_cli_second_send_does_not_call_gh(project, capsys, monkeypatch):
    mod = _load_script()
    calls = []
    monkeypatch.setattr(mod.feedback.shutil, "which", lambda name: "gh")
    monkeypatch.setattr(mod.feedback, "run_bounded", _gh_ok(calls, 9))
    _add(project)
    assert mod.main(["--root", str(project), "export", "--send"]) == 0
    capsys.readouterr()
    mod.main(["--root", str(project), "export", "--send"])
    out = capsys.readouterr().out
    assert len(calls) == 1 and "already sent" in out and "issues/9" in out


def test_cli_has_no_message_parsing_count():
    assert not hasattr(_load_script(), "_exported_count")


def test_slug_reuses_shared_slugify():
    from zavisha_core.spec_engine import slugify
    for text in ("zavisha:gate-skill-error", "Zażółć gęślą jaźń-łódź", "---x---"):
        assert feedback._slug(text) == (slugify(text)[:40].strip("-") or "record")
    assert feedback._slug("ł-skill") == "l-skill"


# --- ruling R24: level full masks the export with an offline local NER -----------------------------------

def _ner_factory(run, made):
    from zavisha_core.ner import SubprocessNer

    def factory(model_id, allow_download):
        made.append(allow_download)
        return SubprocessNer(model_id, allow_download, run=run)
    return factory


def _fake_ner_run(name):
    def run(cmd, **kwargs):
        text = json.loads(kwargs["input"])["text"]
        at = text.find(name)
        spans = [{"start": at, "end": at + len(name), "label": "person", "score": 0.9}] if at >= 0 else []
        assert "--offline" in cmd and kwargs["env"]["HF_HUB_OFFLINE"] == "1"
        return subprocess.CompletedProcess(cmd, 0, json.dumps({"spans": spans}), "")
    return run


def test_export_full_uses_offline_ner(project):
    _add(project, what_happened="Zoe Example reported a crash")
    made = []
    pmap = PseudonymMap.for_project(project)
    pmap.load()
    path, results, count = feedback.export_bundle(project, WorkshopConfig(privacy_level="full"), pmap, NOW,
                                                  ner_factory=_ner_factory(_fake_ner_run("Zoe Example"), made))
    text = path.read_text(encoding="utf-8")
    assert count == 1 and "Zoe" not in text and "⟦person:" in text
    assert made and not any(made)  # never allow_download


def test_export_full_unavailable_ner_writes_nothing(project):
    _add(project)

    def unavailable(cmd, **kwargs):
        return subprocess.CompletedProcess(cmd, 3, "", "model unavailable: OSError")

    pmap = PseudonymMap.for_project(project)
    pmap.load()
    path, results, count = feedback.export_bundle(project, WorkshopConfig(privacy_level="full"), pmap, NOW,
                                                  ner_factory=_ner_factory(unavailable, []))
    assert count == 0 and not path.exists()
    row = results[0]
    assert row.status is CheckStatus.FAILED and row.check_id == "feedback.export"
    assert "--allow-ner-download" in row.message and "MB" in row.message


def test_cli_export_full_without_ner_is_failed_not_crash(project, capsys, monkeypatch):
    from zavisha_core import ner as ner_mod

    (project / ".zavisha" / "config.yml").write_text("privacy:\n  level: full\n", encoding="utf-8")
    _add(project)
    monkeypatch.setenv("CLAUDE_PROJECT_DIR", str(project))
    monkeypatch.setattr(ner_mod, "run_bounded",
                        lambda cmd, **kw: subprocess.CompletedProcess(cmd, 3, "", "model unavailable"))
    mod = _load_script()
    assert mod.main(["export"]) == 1
    assert "failed" in capsys.readouterr().out
    assert not list((project / ".zavisha" / "feedback").glob("export-*.md"))


def test_export_rules_level_does_not_build_ner(project):
    _add(project)
    made = []
    pmap = PseudonymMap.for_project(project)
    pmap.load()
    feedback.export_bundle(project, WorkshopConfig(), pmap, NOW, ner_factory=_ner_factory(None, made))
    assert made == []
