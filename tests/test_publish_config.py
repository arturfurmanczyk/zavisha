import importlib.util
import json
from pathlib import Path

import pytest

from zavisha_core.config import WorkshopConfig, load_config
from zavisha_core.publish_config import Destination, destination, validate_identity_field
from zavisha_core.results import CheckResult, CheckStatus

REPO = Path(__file__).resolve().parents[1]
SCRIPT = REPO / "plugins" / "publish" / "scripts" / "publish.py"

CLICKUP_FIELDS = [
    {"id": "f-text", "name": "Zavisha ID", "type": "short_text"},
    {"id": "f-long", "name": "Notes", "type": "text"},
    {"id": "f-drop", "name": "Kind", "type": "drop_down"},
]
JIRA_FIELDS = {"fields": [
    {"fieldId": "customfield_10042", "name": "Zavisha ID", "schema": {"type": "string"}},
    {"fieldId": "customfield_10043", "name": "Kind", "schema": {"type": "option"}},
    {"fieldId": "customfield_10044", "name": "Flat", "type": "string"},
]}


def _cli():
    spec = importlib.util.spec_from_file_location("publish_cli", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _cfg(publish: dict) -> WorkshopConfig:
    return WorkshopConfig(publish_target=publish.get("target", "none"), publish=publish)


def test_destination_none_is_skipped():
    r = destination(WorkshopConfig())
    assert isinstance(r, CheckResult) and r.status is CheckStatus.SKIPPED


def test_destination_missing_key_names_setup():
    r = destination(_cfg({"target": "clickup", "clickup": {"workspace_id": "1"}}))
    assert isinstance(r, CheckResult) and r.status is CheckStatus.ERROR
    assert "publish.clickup.list_id" in r.message and "/publish:publish setup" in r.message
    r = destination(_cfg({"target": "clickup", "clickup": {"list_id": "9"}}))
    assert r.status is CheckStatus.ERROR and "publish.field_map.identity" in r.message


def test_destination_ok():
    d = destination(_cfg({"target": "jira", "jira": {"cloud_id": "c1", "project_key": "ABC"},
                          "field_map": {"identity": "customfield_10042"}}))
    assert d == Destination("jira", {"cloud_id": "c1", "project_key": "ABC", "issue_type": "Story"},
                            "customfield_10042")
    d = destination(_cfg({"target": "clickup", "clickup": {"list_id": "9", "workspace_id": "7"},
                          "field_map": {"identity": "f-text"}}))
    assert d.container == {"list_id": "9", "workspace_id": "7"}


@pytest.mark.parametrize("target,fields,field_id,status", [
    ("clickup", CLICKUP_FIELDS, "f-text", CheckStatus.PASSED),
    ("clickup", CLICKUP_FIELDS, "f-long", CheckStatus.PASSED),
    ("clickup", {"fields": CLICKUP_FIELDS}, "f-text", CheckStatus.PASSED),
    # the live clickup_get_custom_fields result for one list (Task 13)
    ("clickup", {"list_fields": CLICKUP_FIELDS}, "f-text", CheckStatus.PASSED),
    ("clickup", CLICKUP_FIELDS, "f-drop", CheckStatus.FAILED),
    ("clickup", CLICKUP_FIELDS, "nope", CheckStatus.FAILED),
    ("jira", JIRA_FIELDS, "customfield_10042", CheckStatus.PASSED),
    ("jira", JIRA_FIELDS["fields"], "customfield_10042", CheckStatus.PASSED),
    ("jira", JIRA_FIELDS, "customfield_10044", CheckStatus.PASSED),
    ("jira", JIRA_FIELDS, "customfield_10043", CheckStatus.FAILED),
    ("jira", JIRA_FIELDS, "customfield_99999", CheckStatus.FAILED),
    ("jira", {"unexpected": 1}, "customfield_10042", CheckStatus.FAILED),
])
def test_identity_field_must_be_text(target, fields, field_id, status):
    assert validate_identity_field(target, fields, field_id).status is status


def _config(tmp_path, text=None):
    d = tmp_path / ".zavisha"
    d.mkdir()
    if text is not None:
        (d / "config.yml").write_text(text, encoding="utf-8")
    return d / "config.yml"


def _setup(tmp_path, monkeypatch, fields, *extra, target="clickup", container=("list_id=901",), identity="f-text"):
    import io
    monkeypatch.setattr("sys.stdin", io.StringIO(json.dumps(fields)))
    argv = ["setup", "--root", str(tmp_path), "--target", target, "--identity", identity]
    for c in container:
        argv += ["--container", c]
    return _cli().main(argv + list(extra))


def test_setup_without_write_changes_nothing(tmp_path, monkeypatch, capsys):
    cfg = _config(tmp_path, "language: en  # keep\n")
    before = cfg.read_bytes()
    assert _setup(tmp_path, monkeypatch, CLICKUP_FIELDS) == 0
    assert cfg.read_bytes() == before
    out = capsys.readouterr().out
    assert "list_id" in out and "f-text" in out and "Zavisha ID" in out


def test_setup_write_preserves_comments(tmp_path, monkeypatch):
    cfg = _config(tmp_path, "# top comment\nlanguage: en  # inline\n\npublish:\n  target: none  # old\n"
                            "\n# models section\nmodels:\n  local: llama3  # c\n")
    assert _setup(tmp_path, monkeypatch, CLICKUP_FIELDS, "--write") == 0
    text = cfg.read_text(encoding="utf-8")
    for keep in ("# top comment", "language: en  # inline", "# models section", "local: llama3  # c"):
        assert keep in text
    c = load_config(tmp_path)
    assert c.publish_target == "clickup" and c.publish["clickup"] == {"list_id": "901"}
    assert c.publish["field_map"] == {"identity": "f-text"}
    assert c.models_local == "llama3"
    assert text.count("publish:") == 1


def test_setup_write_creates_and_appends(tmp_path, monkeypatch):
    cfg = _config(tmp_path)
    assert _setup(tmp_path, monkeypatch, CLICKUP_FIELDS, "--write") == 0
    assert load_config(tmp_path).publish["clickup"]["list_id"] == "901"
    cfg.write_text("language: en", encoding="utf-8")  # no trailing newline
    assert _setup(tmp_path, monkeypatch, CLICKUP_FIELDS, "--write") == 0
    c = load_config(tmp_path)
    assert c.language == "en" and c.publish_target == "clickup"


def test_setup_write_flow_style_block_is_error(tmp_path, monkeypatch):
    original = "language: en\npublish: {target: none}\n"
    cfg = _config(tmp_path, original)
    assert _setup(tmp_path, monkeypatch, CLICKUP_FIELDS, "--write") == 2
    assert cfg.read_text(encoding="utf-8") == original


def test_setup_jira(tmp_path, monkeypatch):
    cfg = _config(tmp_path, "language: en\n")
    code = _setup(tmp_path, monkeypatch, JIRA_FIELDS, "--write", target="jira", identity="customfield_10042",
                  container=("cloud_id=c1", "project_key=ABC"))
    assert code == 0
    c = load_config(tmp_path)
    assert c.publish["jira"] == {"cloud_id": "c1", "project_key": "ABC"}
    assert destination(c).container["issue_type"] == "Story"


@pytest.mark.parametrize("target,container,identity,fields,code", [
    ("clickup", ("bogus=1",), "f-text", CLICKUP_FIELDS, 2),            # unknown container key
    ("clickup", ("list_id=abc",), "f-text", CLICKUP_FIELDS, 2),        # invalid value
    ("clickup", ("cloud_id=1",), "f-text", CLICKUP_FIELDS, 2),         # key of the other target
    ("clickup", (), "f-text", CLICKUP_FIELDS, 2),                      # missing required key
    ("clickup", ("list_id=901",), "f-drop", CLICKUP_FIELDS, 1),        # wrong field type
    ("clickup", ("list_id=901",), "missing", CLICKUP_FIELDS, 1),       # field not found
])
def test_setup_failures_do_not_write(tmp_path, monkeypatch, target, container, identity, fields, code):
    cfg = _config(tmp_path, "language: en\n")
    assert _setup(tmp_path, monkeypatch, fields, "--write", target=target, container=container,
                  identity=identity) == code
    assert cfg.read_text(encoding="utf-8") == "language: en\n"


def test_setup_bad_stdin_is_error(tmp_path, monkeypatch):
    import io
    _config(tmp_path, "language: en\n")
    monkeypatch.setattr("sys.stdin", io.StringIO("not json"))
    assert _cli().main(["setup", "--root", str(tmp_path), "--target", "clickup", "--identity", "x",
                        "--container", "list_id=1"]) == 2


def test_setup_write_keeps_comments_inside_publish_block(tmp_path, monkeypatch):
    original = ("language: en\n"
                "publish:  # tracker settings\n"
                "  # which tracker\n"
                "  target: none  # old value\n"
                "  clickup:\n"
                "    # the list\n"
                "    list_id: '111'  # was here\n"
                "\n"
                "# models section\nmodels:\n  local: llama3\n")
    cfg = _config(tmp_path, original)
    assert _setup(tmp_path, monkeypatch, CLICKUP_FIELDS, "--write") == 0
    text = cfg.read_text(encoding="utf-8")
    for keep in ("publish:  # tracker settings", "  # which tracker", "# the list", "# was here",
                 "target: clickup  # old value", "# models section"):
        assert keep in text, keep
    c = load_config(tmp_path)
    assert c.publish["clickup"] == {"list_id": "901"} and c.publish["field_map"] == {"identity": "f-text"}


def test_setup_write_adds_nested_keys_at_block_indent(tmp_path, monkeypatch):
    cfg = _config(tmp_path, "publish:\n    target: none  # four-space block\n")
    assert _setup(tmp_path, monkeypatch, CLICKUP_FIELDS, "--write") == 0
    text = cfg.read_text(encoding="utf-8")
    assert "    target: clickup  # four-space block" in text
    assert load_config(tmp_path).publish["clickup"]["list_id"] == "901"


def test_setup_reads_utf8_stdin(tmp_path, monkeypatch, capsys):
    import io
    _config(tmp_path, "language: en\n")
    fields = [{"id": "f-text", "name": "Zavisha ID ąę", "type": "short_text"}]
    data = json.dumps(fields, ensure_ascii=False).encode("utf-8")
    monkeypatch.setattr("sys.stdin", io.TextIOWrapper(io.BytesIO(data), encoding="ascii"))
    assert _cli().main(["setup", "--root", str(tmp_path), "--target", "clickup", "--identity", "f-text",
                        "--container", "list_id=1"]) == 0
    assert "Zavisha ID ąę" in capsys.readouterr().out


def test_setup_undecodable_stdin_is_error(tmp_path, monkeypatch):
    import io
    _config(tmp_path, "language: en\n")
    monkeypatch.setattr("sys.stdin", io.TextIOWrapper(io.BytesIO(b"\xff\xfe[1]"), encoding="utf-8"))
    assert _cli().main(["setup", "--root", str(tmp_path), "--target", "clickup", "--identity", "x",
                        "--container", "list_id=1"]) == 2


def test_failed_write_prints_no_config_change(tmp_path, monkeypatch, capsys):
    _config(tmp_path, "publish: {target: none}\n")
    assert _setup(tmp_path, monkeypatch, CLICKUP_FIELDS, "--write") == 2
    out = capsys.readouterr().out
    assert "Config change" not in out and "Zavisha ID'" not in out
