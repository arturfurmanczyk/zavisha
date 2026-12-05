import importlib.util
from datetime import date
from pathlib import Path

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
    assert a.cells == ["A-001", "Poland only", "user", "scope of rollout", "CH-001", "unverified"]
    qid2, _ = _ask(tmp_path)
    aid2, _ = chain.answer(tmp_path, qid2, "Weekly", "default", "report cadence", NOW)
    assert table_rows(_reg(tmp_path), "assumptions")[1].cells[2] == "default (question_mode: defaults)"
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
    assert "| A-001 | A | user | B | CH-001 | unverified |" in new
    assert "| A-NNN | <assumption> | Q-NNN | <what changes if wrong> | CH-001 | unverified |" not in new
    assert len(new) == len(old)  # placeholder row replaced by the real one; all else untouched
