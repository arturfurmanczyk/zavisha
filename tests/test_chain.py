import importlib.util
from datetime import date
from pathlib import Path

import pytest

from zavisha_core import chain
from zavisha_core.knowledge_checks import table_rows
from zavisha_core.results import CheckStatus

REPO = Path(__file__).resolve().parents[1]
NOW = date(2026, 3, 1)


def _reg(root):
    return root / "knowledge" / "analysis" / "assumptions.md"


def _ask(root, skill="s1", q="Which region?", d="Poland"):
    return chain.ask(root, skill, q, d, NOW)


def _cli():
    spec = importlib.util.spec_from_file_location("chain_cli", REPO / "plugins" / "analyst" / "scripts" / "chain.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_first_use_creates_register(tmp_path):
    assert chain.current_chain(tmp_path) == "CH-001"
    assert _reg(tmp_path).is_file()
    assert chain.asked(tmp_path) == 0


def test_ask_increments_and_returns_id(tmp_path):
    # the domain.md template already defines Q-101, so the first chain question is Q-102
    qid, res = _ask(tmp_path)
    assert qid == "Q-102" and res.status is CheckStatus.PASSED
    qid2, _ = _ask(tmp_path)
    assert qid2 == "Q-103"
    assert chain.asked(tmp_path) == 2
    rows = table_rows(_reg(tmp_path), "questions")
    assert [r.cells[0] for r in rows] == ["Q-102", "Q-103"]  # placeholder row removed
    assert rows[0].cells[3:] == ["s1", "CH-001", "open"]


def test_budget_across_skills(tmp_path, capsys):
    for skill in ("interview-plan", "interview-plan", "process-model", "process-model", "user-stories"):
        assert _ask(tmp_path, skill)[0] is not None
    before = _reg(tmp_path).read_bytes()
    qid, res = _ask(tmp_path, "requirements-spec")
    assert qid is None and res.status is CheckStatus.FAILED and res.check_id == "chain.budget"
    assert res.message == ("question budget for chain CH-001 used (5/5): use defaults, record them as assumptions, "
                           "or start a new chain with the user's consent")
    assert _reg(tmp_path).read_bytes() == before
    code = _cli().main(["--root", str(tmp_path), "ask", "--skill", "x", "--question", "q", "--default", "d"])
    assert code == 1
    assert "5/5" in capsys.readouterr().out
    assert _reg(tmp_path).read_bytes() == before


def test_new_chain_resets_budget(tmp_path):
    for _ in range(5):
        _ask(tmp_path)
    assert chain.new_chain(tmp_path, date(2026, 4, 1)) == "CH-002"
    assert chain.current_chain(tmp_path) == "CH-002"
    assert "chain_started: 2026-04-01" in _reg(tmp_path).read_text(encoding="utf-8")
    assert chain.asked(tmp_path) == 0 and chain.asked(tmp_path, "CH-001") == 5
    qid, res = _ask(tmp_path)
    assert qid == "Q-107" and res.status is CheckStatus.PASSED


def test_answer_creates_assumption_with_origin(tmp_path):
    qid, _ = _ask(tmp_path)
    aid, res = chain.answer(tmp_path, qid, "Poland only", "user", "scope of rollout", NOW)
    assert aid == "A-001" and res.status is CheckStatus.PASSED
    q = table_rows(_reg(tmp_path), "questions")[0]
    assert q.cells[5] == "answered"
    a = table_rows(_reg(tmp_path), "assumptions")[0]
    assert a.cells == ["A-001", "Poland only", "user (Q-102)", "scope of rollout", "CH-001", "unverified"]
    qid2, _ = _ask(tmp_path)
    aid2, _ = chain.answer(tmp_path, qid2, "Weekly", "default", "report cadence", NOW)
    assert table_rows(_reg(tmp_path), "assumptions")[1].cells[2] == "default (question_mode: defaults; Q-103)"
    assert aid2 == "A-002"
    # an answered question cannot be answered twice
    assert chain.answer(tmp_path, qid, "x", "user", "y", NOW)[1].status is CheckStatus.FAILED


def test_default_answer_with_number_refused(tmp_path):
    qid, _ = _ask(tmp_path)
    before = _reg(tmp_path).read_bytes()
    aid, res = chain.answer(tmp_path, qid, "about 500 orders", "default", "volume", NOW)
    assert aid == "" and res.status is CheckStatus.FAILED and res.check_id == "chain.default-number"
    assert _reg(tmp_path).read_bytes() == before
    assert chain.answer(tmp_path, qid, "about 500 orders", "user", "volume", NOW)[1].status is CheckStatus.PASSED


def test_withdrawn_not_counted(tmp_path):
    for _ in range(5):
        _ask(tmp_path)
    path = _reg(tmp_path)
    text = path.read_text(encoding="utf-8").replace("| Q-106 | Which region? | Poland | s1 | CH-001 | open |",
                                                    "| Q-106 | Which region? | Poland | s1 | CH-001 | withdrawn |")
    path.write_bytes(text.encode("utf-8"))
    assert chain.asked(tmp_path) == 4
    assert _ask(tmp_path)[1].status is CheckStatus.PASSED


def test_ids_unique_with_domain_questions(tmp_path):
    (tmp_path / "knowledge").mkdir()
    (tmp_path / "knowledge" / "domain.md").write_text(
        "# Domain\n\n| ID | Question |\n|----|----|\n| Q-101 | Existing? |\n", encoding="utf-8")
    qid, _ = _ask(tmp_path)
    assert qid == "Q-102"


def test_polish_text_roundtrip(tmp_path):
    qid, _ = chain.ask(tmp_path, "analityk", "Czy płatność | przed\nwysyłką?", "Tak, zażółć gęślą jaźń", NOW)
    aid, _ = chain.answer(tmp_path, qid, "Płatność przed wysyłką", "user", "wpływ na łańcuch dostaw", NOW)
    raw = _reg(tmp_path).read_bytes()
    assert b"\r\n" not in raw
    q = table_rows(_reg(tmp_path), "questions")[0]
    assert q.cells[1] == "Czy płatność | przed wysyłką?" and q.cells[2] == "Tak, zażółć gęślą jaźń"
    a = table_rows(_reg(tmp_path), "assumptions")[0]
    assert a.cells[1] == "Płatność przed wysyłką" and a.cells[3] == "wpływ na łańcuch dostaw"


def test_status_change_touches_only_one_cell(tmp_path):
    qid, _ = _ask(tmp_path)
    before = _reg(tmp_path).read_text(encoding="utf-8")
    chain.answer(tmp_path, qid, "A", "user", "B", NOW)
    after = _reg(tmp_path).read_text(encoding="utf-8")
    old, new = before.splitlines(), after.splitlines()
    changed = [(o, n) for o, n in zip(old, new) if o != n]
    assert any(n == o.replace("| open |", "| answered |") for o, n in changed)
    assert "| A-001 | A | user (Q-102) | B | CH-001 | unverified |" in new
    assert "| A-NNN | <assumption> | Q-NNN | <what changes if wrong> | CH-001 | unverified |" not in new
    assert len(new) == len(old)  # placeholder row replaced by the real one; all else untouched


def _register_text(tmp_path):
    return _reg(tmp_path).read_text(encoding="utf-8")


def _put(tmp_path, text):
    _reg(tmp_path).write_bytes(text.encode("utf-8"))


def test_malformed_row_is_an_error_not_skipped(tmp_path, capsys):
    _ask(tmp_path)
    bad = _register_text(tmp_path).replace("| Q-102 |", "| Q-102 | extra |", 1)  # 7 cells
    _put(tmp_path, bad)
    before = _reg(tmp_path).read_bytes()
    qid, res = _ask(tmp_path)
    assert qid is None and res.status is CheckStatus.ERROR and res.check_id == "chain.register"
    assert "line" in res.message
    assert chain.answer(tmp_path, "Q-102", "x", "user", "y", NOW)[1].status is CheckStatus.ERROR
    with pytest.raises(chain.RegisterError):
        chain.asked(tmp_path)
    assert _cli().main(["--root", str(tmp_path), "status"]) == 2
    assert _reg(tmp_path).read_bytes() == before
    # a row whose first cell is not an id is malformed too
    _put(tmp_path, _register_text(tmp_path).replace("extra |", "", 1).replace("| Q-102 |", "| junk |", 1))
    assert _ask(tmp_path)[1].status is CheckStatus.ERROR
    capsys.readouterr()


@pytest.mark.parametrize("value", ["", "CH-1", "CH-0001x", "chain-001", "TBD"])
def test_malformed_chain_is_an_error(tmp_path, value):
    chain.current_chain(tmp_path)
    _put(tmp_path, _register_text(tmp_path).replace("chain: CH-001", f"chain: {value}", 1))
    before = _reg(tmp_path).read_bytes()
    with pytest.raises(chain.RegisterError):
        chain.current_chain(tmp_path)
    with pytest.raises(chain.RegisterError):
        chain.new_chain(tmp_path, NOW)
    assert _ask(tmp_path)[1].status is CheckStatus.ERROR
    assert _reg(tmp_path).read_bytes() == before


def test_missing_chain_key_is_an_error(tmp_path):
    chain.current_chain(tmp_path)
    _put(tmp_path, _register_text(tmp_path).replace("chain: CH-001\n", "", 1))
    with pytest.raises(chain.RegisterError):
        chain.current_chain(tmp_path)


def test_failed_answers_leave_file_identical(tmp_path):
    qid, _ = _ask(tmp_path)
    chain.answer(tmp_path, qid, "done", "user", "i", NOW)
    before = _reg(tmp_path).read_bytes()
    for args in ((qid, "again", "user"), ("Q-999", "x", "user"), (qid, "7", "default")):
        aid, res = chain.answer(tmp_path, args[0], args[1], args[2], "i", NOW)
        assert aid == "" and res.status is CheckStatus.FAILED
        assert _reg(tmp_path).read_bytes() == before


def test_append_leaves_rest_byte_identical(tmp_path):
    _ask(tmp_path)
    before = _reg(tmp_path).read_bytes()
    _ask(tmp_path, q="Second?")
    after = _reg(tmp_path).read_bytes()
    row = b"| Q-103 | Second? | Poland | s1 | CH-001 | open |" + bytes([10])
    assert after.count(row) == 1
    assert after.replace(row, b"", 1) == before


def test_placeholder_removal_only_literal_nnn(tmp_path):
    _ask(tmp_path)
    assert "| Q-NNN | <question>" not in _register_text(tmp_path)
    assert "| A-NNN | <assumption>" in _register_text(tmp_path)  # other table untouched until its first row


def test_cli_commands(tmp_path, capsys):
    cli = _cli()
    root = ["--root", str(tmp_path)]
    assert cli.main(root + ["status"]) == 0
    assert capsys.readouterr().out.startswith("CH-001 asked 0/5")
    assert cli.main(["ask", "--skill", "s", "--question", "Q?", "--default", "D", *root]) == 0
    out = capsys.readouterr().out
    assert "CH-001 asked 1/5" in out and "Q-102" in out
    assert cli.main(root + ["answer", "Q-102", "--answer", "Yes", "--origin", "user", "--impact", "I"]) == 0
    assert "A-001" in capsys.readouterr().out
    assert cli.main(root + ["new"]) == 0
    assert capsys.readouterr().out.startswith("CH-002 asked 0/5")


@pytest.mark.parametrize("script,args", [
    ("chain.py", ["status"]), ("chain.py", ["new"]),
    ("chain.py", ["ask", "--skill", "s", "--question", "q?", "--default", "d"]),
    ("analysis_new.py", ["user-stories"]),
])
def test_cli_root_is_a_file_gives_error_without_traceback(tmp_path, script, args):
    import subprocess
    import sys
    not_a_dir = tmp_path / "file.txt"
    not_a_dir.write_text("x", encoding="utf-8")
    proc = subprocess.run([sys.executable, str(REPO / "plugins" / "analyst" / "scripts" / script), *args,
                           "--root", str(not_a_dir)], capture_output=True, text=True, encoding="utf-8")
    assert proc.returncode == 2, proc.stdout + proc.stderr
    assert "Traceback" not in proc.stderr and "error" in proc.stdout


def test_ensure_reports_a_failed_create_as_an_error(tmp_path):
    with pytest.raises(chain.RegisterError) as info:
        chain.current_chain(tmp_path, tmp_path / "no-templates", NOW)
    assert info.value.result.status is CheckStatus.ERROR and "assumptions" in info.value.result.message
    assert not _reg(tmp_path).exists()
