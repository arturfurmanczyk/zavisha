"""The /analyst:reference-review skill text: both steps, stop points, capture, decisions, next steps and checks."""
import re
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
SKILL = REPO / "plugins" / "analyst" / "skills" / "reference-review" / "SKILL.md"
GAPS = REPO / "plugins" / "analyst" / "skills" / "gaps" / "SKILL.md"

DESCRIPTION = (
    "Zavisha workshop (the user may write Zawisza). Review one slice of an existing product the client points at, "
    "say how each feature is known and record what the client decided about it, in "
    "knowledge/analysis/references/<slug>.md (przegląd wzorca, chcemy coś takiego jak, decyzje klienta o funkcjach). "
    "Use when the user runs /analyst:reference-review or says the client wants something like an existing "
    "application, system or website. Do not use to copy or clone a product, to document the client's own old system "
    "(use /architect:as-is-architecture), for market research or pricing comparisons, or to approve the review.")


def _text() -> str:
    return SKILL.read_text(encoding="utf-8")


def _flat() -> str:
    return re.sub(r"\s+", " ", _text())


def _section(flat: str, start: str, end: str) -> str:
    return flat[flat.index(start):flat.index(end)]


def _description() -> str:
    for line in _text().splitlines():
        if line.startswith("description:"):
            return line[len("description:"):].strip().strip('"')
    raise AssertionError("no description")


def test_reference_review_description():
    desc = _description()
    assert desc == DESCRIPTION
    assert len(desc) <= 1024
    assert "name: reference-review" in _text()


def test_reference_review_has_both_steps_and_later_rounds():
    flat = _flat()
    which = _section(flat, "## 1. Which step", "## 2.")
    assert "`pending`" in which and "go to step 5" in which and "go to step 2" in which
    assert "later round" in which and "never picks a mode" in which
    later = _section(flat, "## 6. A later round", "## 7.")
    for phrase in ("An approved review is never edited", "`<slug>-2.md`", "--slug <slug>-2",
                   "Continues booking.md.", "keeps its `FEA-` id, once per file", "new `Q-` numbers",
                   "The latest approved round governs", "stays `unverified` until approved"):
        assert phrase in later, phrase
    rules = _section(flat, "## 0.", "## 1.")
    assert "next free `Q-` number in `knowledge/`" in rules and "never reuse a chain Q-id" in rules
    assert "--skill reference-review" in rules and "chain.py" in rules


def test_reference_review_stop_points_and_login():
    flat = _flat()
    limits = flat[flat.index("## Limits"):flat.index("## Next steps")]
    for phrase in ("Stop before logging in, creating an account, entering data, sending a form, booking or paying",
                   "name the place where you stopped", "only when the user asks", "the user's own account",
                   "The user logs in", "still stop before any confirmation", "replaced before `capture`",
                   "Decline optional cookies", "Never work around a bot check or a block",
                   "Copy no code, graphics, brand or longer texts", "not legal advice"):
        assert phrase in limits, phrase
    rules = flat[flat.index("## Hard rules"):]
    assert "Never log in, create an account, send a form, book or pay" in rules


def test_reference_review_capture_and_people():
    flat = _flat()
    collect = _section(flat, "## 3. Collect the sources", "## 4.")
    for phrase in ("`capture`", "[person]", "Links alone", "web-sources.md", "/analyst:source-import",
                   "one at a time", "no crawling", "ask for screenshots or a recording", "stay `described`",
                   "its own evidence"):
        assert phrase in collect, phrase


def test_reference_review_user_date_only_in_decisions():
    flat = _flat()
    decide = _section(flat, "## 5. Record the decisions", "## 6.")
    assert "`user YYYY-MM-DD`" in decide
    assert "exists only in this `Source` column" in decide
    assert "needs no `chain.py` question" in decide
    assert "never written for something the user did not say" in decide
    assert "never invent a reason" in decide
    assert "`unknown` adds an open question naming the `FEA-`" in decide
    assert "Features not discussed stay `pending`" in decide
    # The form is named nowhere else outside the hard rules.
    assert "user YYYY-MM-DD" not in flat[:flat.index("## 5.")]
    assert "user YYYY-MM-DD" not in flat[flat.index("## 6."):]
    assert "Never write `user` and a date for something the user did not say" in flat[flat.index("## Hard rules"):]


def test_reference_review_next_steps():
    flat = _flat()
    nxt = flat[flat.index("## Next steps"):flat.index("## Hard rules")]
    for phrase in ("/analyst:interview-plan", "/analyst:user-stories", "/analyst:gaps", "/prototype:mockup",
                   "`product.md`", "/analyst:reference-review"):
        assert phrase in nxt, phrase
    gaps = re.sub(r"\s+", " ", GAPS.read_text(encoding="utf-8"))
    gaps_first = gaps[gaps.index("## Next steps"):].split("\n")[0]
    gaps_para = re.sub(r"\s+", " ", GAPS.read_text(encoding="utf-8").split("## Next steps\n\n")[1].split("\n\n")[0])
    ref_para = re.sub(r"\s+", " ", _text().split("## Next steps\n\n")[1].split("\n\n")[0])
    assert ref_para == gaps_para and gaps_first
    rules = flat[flat.index("## Hard rules"):]
    assert "Never write `product.md`" in rules
    sentences = [s for s in re.split(r"(?<=[.!?])\s+", flat) if "status: approved" in s]
    assert sentences and all("never" in s.lower() for s in sentences), sentences
    for banned in ("for the user to run", "a human runs it", "commit or stash", "merg"):
        assert banned not in flat, banned


def test_reference_review_check_command_and_ids():
    text = _text()
    flat = _flat()
    assert "analyst_check.py\" knowledge/analysis/references/<slug>.md" in text
    assert "analysis_new.py\" reference-review --slug <slug>" in text
    for phrase in ("analysis.feature-certainty", "analysis.reference-decision", "FEA-", "Example Booking",
                   "| Source | Shows | Checked |", "| ID | Feature | Certainty | Source |",
                   "| Feature | Question | Decision | Why | Source |", "| Need | Source |",
                   "Show the output unchanged", "/zavisha:approve"):
        assert phrase in flat, phrase


def test_reference_review_headings_in_order():
    text = _text()
    headings = ["## 0. Read the rules first", "## 1. Which step", "## 2. Problem and slice",
                "## 3. Collect the sources", "## 4. Write the review", "## 5. Record the decisions",
                "## 6. A later round", "## 7. Check", "## Limits", "## Next steps", "## Hard rules"]
    positions = [text.index(h) for h in headings]
    assert positions == sorted(positions)
