"""The flag script and register template are the same in three plugins and work from each plugin folder."""
import os
import subprocess
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[1]
PLUGINS = ("zavisha", "analyst", "architect")


@pytest.mark.parametrize("rel", ["scripts/flags.py", "templates/analysis/flags.md"])
def test_copies_are_identical(rel):
    source = (REPO / "plugins" / "zavisha" / rel).read_bytes()
    for name in PLUGINS:
        assert (REPO / "plugins" / name / rel).read_bytes() == source, name


def _run(plugin, root, *args):
    env = {k: v for k, v in os.environ.items() if k not in ("PYTHONPATH", "CLAUDE_PROJECT_DIR")}
    return subprocess.run([sys.executable, str(REPO / "plugins" / plugin / "scripts" / "flags.py"), *args],
                          cwd=root, env=env, capture_output=True, text=True, encoding="utf-8")


ADD = ("add", "--area", "law", "--fact", "Form collects PESEL", "--source", "S-001#page-1", "--found-by", "start: change.md")


@pytest.mark.parametrize("plugin", PLUGINS)
def test_add_from_each_plugin_creates_the_register(plugin, tmp_path):
    proc = _run(plugin, tmp_path, *ADD)
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert "FLAG-001" in proc.stdout
    assert (tmp_path / "knowledge" / "analysis" / "flags.md").is_file()


def test_polish_project_has_polish_headings_and_english_values(tmp_path):
    (tmp_path / ".zavisha").mkdir()
    (tmp_path / ".zavisha" / "config.yml").write_text("language: pl\n", encoding="utf-8")
    assert _run("analyst", tmp_path, *ADD).returncode == 0
    text = (tmp_path / "knowledge" / "analysis" / "flags.md").read_text(encoding="utf-8")
    assert "## Sygnały konsekwencji" in text and "## Pokrycie" in text
    assert "| law |" in text and "| open |" in text


def test_options_before_the_subcommand_are_refused(tmp_path):
    assert _run("zavisha", tmp_path, "--root", str(tmp_path), "list").returncode == 2
    assert _run("zavisha", tmp_path, "list", "--root", str(tmp_path)).returncode == 0


def _change_folder(tmp_path, name="CH-1"):
    folder = tmp_path / ".zavisha" / "changes" / name
    folder.mkdir(parents=True)
    return folder


def test_add_with_existing_change(tmp_path):
    _change_folder(tmp_path, "20261222-x")
    proc = _run("zavisha", tmp_path, *(ADD + ("--change", "20261222-x")))
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert "FLAG-001" in proc.stdout
    text = (tmp_path / "knowledge" / "analysis" / "flags.md").read_text(encoding="utf-8")
    assert "| 20261222-x |" in text


def test_add_with_unknown_change_writes_no_register(tmp_path):
    proc = _run("zavisha", tmp_path, *(ADD + ("--change", "no-such-change")))
    assert proc.returncode == 1
    assert "no-such-change" in proc.stdout
    assert "flags.add" in proc.stdout and "| failed |" in proc.stdout
    assert not (tmp_path / "knowledge" / "analysis" / "flags.md").exists()


def test_link_with_existing_change(tmp_path):
    _change_folder(tmp_path)
    assert _run("zavisha", tmp_path, *ADD).returncode == 0
    proc = _run("zavisha", tmp_path, "link", "FLAG-001", "--change", "CH-1")
    assert proc.returncode == 0, proc.stdout + proc.stderr
    text = (tmp_path / "knowledge" / "analysis" / "flags.md").read_text(encoding="utf-8")
    assert "| CH-1 |" in text


def test_link_with_unknown_change(tmp_path):
    assert _run("zavisha", tmp_path, *ADD).returncode == 0
    proc = _run("zavisha", tmp_path, "link", "FLAG-001", "--change", "no-such-change")
    assert proc.returncode == 1
    assert "no-such-change" in proc.stdout
    assert "flags.link" in proc.stdout and "| failed |" in proc.stdout
    listed = _run("zavisha", tmp_path, "list", "--unassigned")
    assert "FLAG-001 | law | open | Form collects PESEL | S-001#page-1 | -" in listed.stdout.splitlines()


def test_list_line_format_and_unassigned_filter(tmp_path):
    _change_folder(tmp_path)
    assert _run("zavisha", tmp_path, *ADD).returncode == 0
    linked = ("add", "--area", "money", "--fact", "Charging VAT", "--source", "S-002#page-2",
              "--found-by", "start: change.md", "--change", "CH-1")
    assert _run("zavisha", tmp_path, *linked).returncode == 0
    proc = _run("zavisha", tmp_path, "list")
    assert proc.returncode == 0, proc.stdout + proc.stderr
    lines = proc.stdout.splitlines()
    assert "FLAG-001 | law | open | Form collects PESEL | S-001#page-1 | -" in lines
    assert "FLAG-002 | money | open | Charging VAT | S-002#page-2 | CH-1" in lines
    unassigned = _run("zavisha", tmp_path, "list", "--unassigned")
    assert unassigned.returncode == 0, unassigned.stdout + unassigned.stderr
    assert "FLAG-001 | law |" in unassigned.stdout
    assert "FLAG-002 |" not in unassigned.stdout


def test_list_with_change_prints_coverage_lines(tmp_path):
    _change_folder(tmp_path)
    assert _run("zavisha", tmp_path, *(ADD + ("--change", "CH-1"))).returncode == 0
    looked = ("looked", "--for", "CH-1", "--stage", "explore", "--material", "change.md",
              "--result", "law=nothing seen", "--result", "money=cannot tell")
    assert _run("zavisha", tmp_path, *looked).returncode == 0
    proc = _run("zavisha", tmp_path, "list", "--change", "CH-1")
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert "FLAG-001 | law | open | Form collects PESEL | S-001#page-1 | CH-1" in proc.stdout.splitlines()
    assert "coverage law: looked" in proc.stdout.splitlines()
    assert "coverage money: cannot tell" in proc.stdout.splitlines()
    assert "coverage security: missing" in proc.stdout.splitlines()


def test_list_without_register(tmp_path):
    proc = _run("zavisha", tmp_path, "list")
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert "no register: nothing has been looked at yet" in proc.stdout.splitlines()


def test_looked_with_two_result_values(tmp_path):
    from zavisha_core import flags as core_flags

    looked = ("looked", "--for", "CH-1", "--stage", "explore", "--material", "change.md",
              "--material", "S-001#page-1", "--result", "law=nothing seen",
              "--result", "money=cannot tell")
    proc = _run("zavisha", tmp_path, *looked)
    assert proc.returncode == 0, proc.stdout + proc.stderr
    register = core_flags.load(tmp_path)
    assert {(look.area, look.result) for look in register.looks} == {
        ("law", "nothing seen"), ("money", "cannot tell")}
    assert all(look.material == ("change.md", "S-001#page-1") for look in register.looks)


def test_decide_reopen_and_unlink_record_by_reason_and_evidence(tmp_path):
    from zavisha_core import flags as core_flags

    _change_folder(tmp_path)
    assert _run("zavisha", tmp_path, *(ADD + ("--change", "CH-1"))).returncode == 0
    decided = _run("zavisha", tmp_path, "decide", "FLAG-001", "--status", "accepted",
                   "--by", "product owner", "--reason", "low volume", "--evidence", "risk note")
    assert decided.returncode == 0, decided.stdout + decided.stderr
    reopened = _run("zavisha", tmp_path, "reopen", "FLAG-001", "--source", "S-004#page-3",
                    "--reason", "volume grew")
    assert reopened.returncode == 0, reopened.stdout + reopened.stderr
    unlinked = _run("zavisha", tmp_path, "unlink", "FLAG-001", "--change", "CH-1",
                    "--by", "analyst", "--reason", "change dropped")
    assert unlinked.returncode == 0, unlinked.stdout + unlinked.stderr
    register = core_flags.load(tmp_path)
    assert [(d.status, d.by, d.reason, d.evidence) for d in register.decisions] == [
        ("accepted", "product owner", "low volume", "risk note"),
        ("open", "agent", "volume grew", "S-004#page-3"),
        ("unlinked", "analyst", "change dropped", "CH-1"),
    ]
    assert register.flags[0].status == "open" and register.flags[0].changes == ()


def test_unlink_without_change_is_refused(tmp_path):
    _change_folder(tmp_path)
    assert _run("zavisha", tmp_path, *(ADD + ("--change", "CH-1"))).returncode == 0
    proc = _run("zavisha", tmp_path, "unlink", "FLAG-001",
                "--by", "analyst", "--reason", "change dropped")
    assert proc.returncode == 2, proc.stdout + proc.stderr
    assert "--change" in proc.stderr
    listed = _run("zavisha", tmp_path, "list")
    assert "FLAG-001 | law | open | Form collects PESEL | S-001#page-1 | CH-1" in listed.stdout.splitlines()
