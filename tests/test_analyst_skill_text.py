"""Every analyst skill of plan 03 reads the standing rules, uses chain.py and analyst_check.py."""
import re
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[1]
SKILLS_DIR = REPO / "plugins" / "analyst" / "skills"

# source-import predates the chain: it only imports files and neither asks questions nor writes artifacts.
CHAIN_SKILLS = ["interview-plan", "interview-transcript", "stakeholders", "research-synthesis", "problem-frame",
                "gaps", "reference-review",
                "domain-glossary",
                "business-rules", "process-model", "process-card", "user-stories", "requirements-spec",
                "artifact-review"]
ALL_SKILLS = ["source-import"] + CHAIN_SKILLS


def _text(name: str) -> str:
    return (SKILLS_DIR / name / "SKILL.md").read_text(encoding="utf-8")


def _description(text: str) -> str:
    for line in text.splitlines():
        if line.startswith("description:"):
            return line[len("description:"):].strip().strip('"')
    raise AssertionError("no description")


@pytest.mark.parametrize("name", CHAIN_SKILLS)
def test_skill_reads_rules_and_uses_chain_and_check(name):
    text = _text(name)
    assert "standing-rules.md" in text
    assert "chain.py" in text
    assert "analyst_check.py" in text


def approved_sentences_ok(text: str) -> bool:
    """True when every sentence with `status: approved` also says `never`."""
    for line in text.splitlines():
        for sentence in re.split(r"(?<=[.!?])\s+", line):
            if "status: approved" in sentence and "never" not in sentence.lower():
                return False
    return True


def test_approved_check_selftest():
    assert not approved_sentences_ok("Set `status: approved` on the file.")
    assert not approved_sentences_ok("Never mind. Then write status: approved here.")
    assert approved_sentences_ok("An agent never sets `status: approved`.")
    assert approved_sentences_ok("No such text at all.")


@pytest.mark.parametrize("name", CHAIN_SKILLS)
def test_skill_never_writes_approved(name):
    assert approved_sentences_ok(_text(name))


@pytest.mark.parametrize("name", ALL_SKILLS)
def test_description_has_polish_keywords_in_parentheses(name):
    """The first sentence after the prefix ends with a parenthesised list of Polish keywords."""
    desc = _description(_text(name))
    first = desc[len("Zavisha workshop (the user may write Zawisza)."):].strip().split(". ")[0]
    match = re.search(r"\(([^)]+,[^)]+)\)$", first)
    assert match, f"first sentence must end with (keyword, keyword): {first!r}"


@pytest.mark.parametrize("name", ALL_SKILLS)
def test_description_prefix_and_negative(name):
    desc = _description(_text(name))
    assert desc.startswith("Zavisha workshop (the user may write Zawisza).")
    assert "Do not use" in desc


PLACEHOLDER_LINE = ("Rows whose text starts with `Example:` are template placeholders: replace them with real rows, "
                    "never cite them.")


@pytest.mark.parametrize("name", ["stakeholders", "domain-glossary", "business-rules", "process-model",
                                  "user-stories"])
def test_skill_names_example_rows_as_placeholders(name):
    assert PLACEHOLDER_LINE in _text(name)


@pytest.mark.parametrize("name", [n for n in CHAIN_SKILLS if n != "artifact-review"])
def test_open_question_rows_take_the_next_free_q_id(name):
    text = _text(name)
    assert "next free `Q-` number in `knowledge/`" in text and "never reuse a chain Q-id" in text


def test_user_stories_stops_without_a_real_role():
    text = _text("user-stories")
    stop = text.index("holds no real role")
    assert stop < text.index("analysis_new.py")
    assert "create no file" in text[stop:stop + 300] and "/analyst:stakeholders" in text[stop:stop + 300]


def _flat(name: str) -> str:
    return re.sub(r"\s+", " ", _text(name))


def test_artifact_review_missing_source_is_an_open_question_not_a_finding():
    text = _flat("artifact-review")
    assert "Then write no finding for that point, at any severity" in text
    assert "Never use the manifest listing, a file name or the absence of a file in place of a context quote" in text
    assert 'A missing source is not an "invented number"' in text


def test_process_model_one_exit_is_a_task_and_unknown_lane_is_no_data():
    text = _flat("process-model")
    assert "Never write a `gateway-xor` with one exit" in text
    assert "counts as two exits" in text
    assert "write `no data` in `Lane` and add an open question; never copy the lane of the previous step" in text


def test_source_import_never_prints_consent_flags_before_the_yes():
    text = _flat("source-import")
    assert ("Never print a command containing `--images-reviewed`, `--allow-download` or `--allow-ner-download` "
            "before the user has said yes") in text


def test_user_stories_groups_into_epics():
    text = _text("user-stories")
    desc = _description(text)
    assert "epic" in desc and "epiki" in desc
    assert "EP-" in text and "analysis.epic-defined" in text
    assert "technical layer, team or sprint" in text
    group = text.index("Group into epics")
    assert text.index("Create the file and write the stories") < group < text.index("Write the acceptance criteria")
    rules = text[text.index("## Hard rules"):]
    assert "Never invent an epic" in rules and "technical layer, team or sprint" in rules


def test_start_specify_keeps_criterion_ids_in_scenarios():
    text = (REPO / "plugins" / "zavisha" / "skills" / "start" / "SKILL.md").read_text(encoding="utf-8")
    specify = text[text.index("- **specify**"):text.index("- **plan**")]
    assert "stories.py\" scenarios" in specify or "stories.py scenarios" in specify
    assert "--ids" in specify and "AC-NNN" in specify


PROBLEM_FRAME_DESCRIPTION = (
    "Zavisha workshop (the user may write Zawisza). Frame the problems behind a change before its goals: PROB- rows "
    "with who, cost, the solution as stated and evidence in knowledge/analysis/problems/<slug>.md, and draft GOAL- "
    "rows in knowledge/product.md that cite them (problem biznesowy, cel, klient przychodzi z rozwiązaniem). Use when "
    "the user runs /analyst:problem-frame or a client asks for a solution before the need is clear. Do not use to "
    "invent a cost, a current value, a target or a deadline, to write a solution as a problem or a goal, for market "
    "research or ROI, or to approve the problems or goals.")


def test_problem_frame_text():
    text = _text("problem-frame")
    flat = _flat("problem-frame")
    assert _description(text) == PROBLEM_FRAME_DESCRIPTION
    last = _description(text).split(". ")[-1]
    assert last.startswith("Do not use") and "invent a cost" in last and "a target" in last
    assert "approve the problems or goals" in last
    assert "analysis_new.py\" problem-frame --slug" in text
    assert "--skill problem-frame" in text
    for phrase in ("proposed-goals", "Stated as", "no data", "knowledge/product.md", "product.md#open-questions",
                   "analysis.problem-evidence", "analysis.problem-cost", "analysis.problem-role",
                   "analysis.proposed-goal-problem", "knowledge.goal-problem"):
        assert phrase in text, phrase
    # `status: approved` appears only in a "Never set" sentence.
    sentences = [s for s in re.split(r"(?<=[.!?])\s+", flat) if "status: approved" in s]
    assert sentences and all("Never set" in s for s in sentences), sentences
    # An approved product.md is never edited: goals go to proposed-goals and the user reopens it.
    assert "never edit the approved" in flat.lower()
    assert "reopen" in flat
    # Older goals table: the Problem column goes right after ID with empty cells.
    assert "right after `ID`" in flat
    # Order of the steps.
    assert (text.index("## 1.") < text.index("## 2.") < text.index("## 3.") < text.index("## 4.")
            < text.index("## 5.") < text.index("## Next steps") < text.index("## Hard rules"))
    rules = text[text.index("## Hard rules"):]
    assert "Never write a solution as a problem" in rules
    # A no-data cost gets its question in the problem file itself (the check reads only that file).
    assert "add an open question in this file's `open-questions` that names the `PROB-` id" in flat
    # Proposals held in an approved problem file are not moved; the user reopens that file.
    assert "When the problem file that holds the proposals is approved, do not move them" in flat
    assert "reopen that problem file as a draft too" in flat
    assert "Move each goal's open questions with it" in flat
    for bullet in ("**Older goals table:** when `product.md` is a draft",
                   "**Existing goals:** when `product.md` is a draft"):
        assert bullet in flat, bullet
    # What next: in the proposed-goals case, reopen product.md and re-run before approving the problem file.
    nxt = _flat("problem-frame")
    nxt = nxt[nxt.index("## Next steps"):nxt.index("## Hard rules")]
    case = nxt[nxt.index("Goals written to `proposed-goals`"):]
    assert case.index("reopen `product.md`") < case.index("/analyst:problem-frame") < case.index("/zavisha:approve")
    assert "before you approve the problem file" in case


def test_problem_frame_reopen_and_approved_slug():
    flat = _flat("problem-frame")
    # Reopening is explained: the user edits the frontmatter, agents cannot touch an approved file.
    assert "the user changes `status` in its frontmatter from `approved` to `draft` themselves" in flat
    # An approved problem file for the slug is never edited: a new slug is picked.
    assert "is approved, pick a new slug" in flat


def test_problem_frame_cites_themes():
    text = _text("problem-frame")
    assert "THM-" in text and "/analyst:research-synthesis" in text


RESEARCH_SYNTHESIS_DESCRIPTION = (
    "Zavisha workshop (the user may write Zawisza). Synthesise a research round across sources (interview "
    "transcripts, documents, recordings, data exports, pictures) into THM- themes with breadth by source kind, "
    "verbatim evidence and evidence against, in knowledge/analysis/research/<slug>.md (synteza badań, wspólne "
    "tematy, dowody z wielu źródeł). Use when the user runs /analyst:research-synthesis or has several sources to "
    "compare before framing problems. Do not use to write problems, goals or solutions, to settle a contradiction "
    "between sources, for statistics or market research, or to approve the theme map.")


def test_research_synthesis_text():
    text = _text("research-synthesis")
    flat = _flat("research-synthesis")
    desc = _description(text)
    assert desc == RESEARCH_SYNTHESIS_DESCRIPTION
    last = desc.split(". ")[-1]
    assert last.startswith("Do not use")
    assert "problems, goals or solutions" in last and "settle a contradiction" in last
    assert "approve the theme map" in last
    assert "analysis_new.py\" research-synthesis --slug" in text
    assert "--skill research-synthesis" in text
    for phrase in ("relation", "observation", "Against", "DISC-", "no data", "knowledge/domain.md",
                   "all sources not yet synthesised", "analysis.source-kind", "analysis.source-duplicate",
                   "analysis.theme-evidence", "analysis.theme-breadth", "analysis.theme-not-conclusion"):
        assert phrase in text, phrase
    # The five kinds, derived from the source; notes kept as a document count as a document.
    assert "interview | document | recording | data | picture" in text
    assert "Interview notes kept as a document count as `document`" in flat
    # A recording with a transcript enters once, as the INT-, never also as its S-.
    dup = flat[flat.index("enters once") - 120:][:520]
    assert "INT-" in dup and "S-" in dup
    # The one-entry rule covers any source of a transcript (a recording or interview notes), not only recordings.
    assert "a recording or interview notes" in dup
    assert "when a listed transcript's frontmatter `sources` names an `S-`, never list that `S-` too" in flat
    assert "Never list one source twice" in text[text.index("## Hard rules"):]
    # Round selection: an S- behind an already-covered INT- counts as covered.
    assert "named in the `sources` of an already covered `INT-` transcript counts as covered" in flat
    # An approved domain.md is never edited: both references go into Against, plus an open question.
    disc = flat[flat.index("## 5."):flat.index("## 6.")]
    assert "When `knowledge/domain.md` is approved, do not edit it" in disc
    assert "cite both contradicting references directly in `Against`" in disc
    assert "add an open question in this file that states the disagreement" in disc
    assert "the user changes `status` in its frontmatter from `approved` to `draft` themselves" in disc
    # Polish breadth kind words; only a picture source goes without a quote.
    assert "wywiad, dokument, nagranie, dane, obraz" in flat
    assert "Only a `picture` source is cited without a quote" in flat
    # Only the interviewee's relation/observation findings are evidence.
    assert "never a `conclusion` or `proposal`" in flat
    # Every INT- reference carries the time of the interviewee's finding.
    read = flat[flat.index("## 3."):flat.index("## 4.")]
    assert "Every `INT-` reference carries the time of the interviewee's finding" in read
    assert "`INT-NNN@hh:mm:ss \"…\"`" in read
    # A quote of a table cell never carries the table pipe.
    themes = flat[flat.index("## 4."):flat.index("## 5.")]
    assert "never include a table pipe `|` inside a quote" in themes
    # Chain questions and A-NNN rows come from chain.py; this file's open-questions rows are written by the skill.
    rule = flat[flat.index("Never write chain questions"):][:400]
    assert "`A-NNN` rows" in rule and "`open-questions`" in rule and "you write" in rule
    assert "Never write questions or `A-NNN` rows by hand" not in flat
    assert "`Analyst` or `Interviewer`" in flat
    # Pictures are described, not quoted, and never the only evidence.
    assert "without quotation marks" in flat and "never the only evidence" in flat
    # Earlier rounds: cite the theme, never copy; an approved round is never edited.
    assert "cite it instead of" in flat
    assert "is approved, pick a new slug" in flat
    # `status: approved` appears only in a "Never set" sentence.
    sentences = [s for s in re.split(r"(?<=[.!?])\s+", flat) if "status: approved" in s]
    assert sentences and all("Never set" in s for s in sentences), sentences
    assert (text.index("## 0.") < text.index("## 1.") < text.index("## 2.") < text.index("## 3.")
            < text.index("## 4.") < text.index("## 5.") < text.index("## 6.") < text.index("## Next steps")
            < text.index("## Hard rules"))
    nxt = text[text.index("## Next steps"):text.index("## Hard rules")]
    assert "/analyst:problem-frame" in nxt and "/zavisha:approve" in nxt and "/analyst:research-synthesis" in nxt
    rules = text[text.index("## Hard rules"):]
    for rule in ("Never count a source with no evidence row toward a theme", "Never drop evidence against a theme",
                 "Never write a problem, a goal or a solution as a theme", "Never settle a contradiction",
                 "Never write a personal name", "Never edit an approved"):
        assert rule in rules, rule


GAPS_DESCRIPTION = (
    "Zavisha workshop (the user may write Zawisza). List everything the analysis does not know yet \u2014 unproven "
    "beliefs behind goals, default answers, open questions, one-source themes and vague statements \u2014 with who can "
    "close each gap and how, and propose the next interviews, group interviews or workshops, as a draft in "
    "knowledge/analysis/gaps/ (luki w analizie, czego nie wiemy, kolejne wywiady). Use when the user runs "
    "/analyst:gaps or wants to see what is still unknown before planning the next conversations. Do not use to plan "
    "one interview (use /analyst:interview-plan), to plan a workshop agenda, to edit assumptions.md, or to approve "
    "the list.")


def test_gaps_text():
    text = _text("gaps")
    flat = _flat("gaps")
    desc = _description(text)
    assert desc == GAPS_DESCRIPTION
    last = desc.split(". ")[-1]
    assert last.startswith("Do not use") and "plan a workshop agenda" in last and "approve the list" in last
    assert "analysis_new.py\" gaps --slug" in text
    assert "--skill gaps" in text
    assert "analyst_check.py\" knowledge/analysis/gaps/<slug>.md" in text
    # The five kinds and what each cites in From.
    assert "belief | default | question | thin | vague" in text
    for phrase in ("`GOAL-` or `PROB-`", "`Origin` starts with `default`", "status `open`", "breadth is one source",
                   "verbatim quote"):
        assert phrase in flat, phrase
    # A user's answer is data; only an imprecise one becomes a vague gap quoting it.
    assert "A user's or interviewee's answer is data, not a gap" in flat
    assert "only an imprecise one becomes a `vague` gap" in flat
    # The How to close words, the owners and `none yet`.
    assert "interview | group-interview | workshop | source | analysis" in text
    assert "`unknown`" in text and "`none yet`" in text
    # The three formats and the three workshop reasons; a workshop is only proposed.
    assert "interview | group-interview | workshop" in text
    sessions = flat[flat.index("## 6."):flat.index("## 7.")]
    for phrase in ("exactly one participant", "two or more", "sources contradict each other",
                   "hand-over between roles", "decision of several people", "proposal only",
                   "never plan the workshop"):
        assert phrase in sessions, phrase
    # One pass per file: a new slug per pass; a draft pass is updated in place.
    assert "a new slug per pass; a draft pass is updated in place" in flat
    assert "is approved, pick a new slug" in flat
    # Carried gaps keep their id, Kind and From; closure needs evidence, never an A- or a Q-.
    carry = flat[flat.index("## 3."):flat.index("## 4.")]
    assert "same `GAP-` id, `Kind` and `From`" in carry
    assert "an `A-NNN`, a `Q-` or a default is never evidence" in carry
    # A carried gap whose origin was removed: carry it and tell the user, or close it with evidence.
    assert "carry it and tell the user in the summary, or close it with evidence" in carry
    # A draft's own gap stays while its item still needs one.
    assert "keeps its gap until a later pass closes it" in carry
    # An item whose gap was closed (here or earlier) is not collected again.
    collect = flat[flat.index("## 4."):flat.index("## 5.")]
    assert "Skip an item whose gap was closed, in this pass or an earlier one" in collect
    assert "stays `unverified` in the register after its gap is closed, and that does not reopen it" in collect
    for check in ("analysis.gap-from", "analysis.gap-coverage", "analysis.gap-closed", "analysis.gap-owner",
                  "analysis.session-gaps"):
        assert check in text, check
    # `status: approved` appears only in a "Never set" sentence.
    sentences = [s for s in re.split(r"(?<=[.!?])\s+", flat) if "status: approved" in s]
    assert sentences and all("Never set" in s for s in sentences), sentences
    assert (text.index("## 0.") < text.index("## 1.") < text.index("## 2.") < text.index("## 3.")
            < text.index("## 4.") < text.index("## 5.") < text.index("## 6.") < text.index("## 7.")
            < text.index("## Next steps") < text.index("## Hard rules"))
    nxt = text[text.index("## Next steps"):text.index("## Hard rules")]
    assert "`/analyst:interview-plan` (recommended)" in nxt and "/zavisha:gate" in nxt
    rules = text[text.index("## Hard rules"):]
    for rule in ("Never write a personal name", "Never edit an approved", "Never write `assumptions.md`",
                 "Never plan a workshop", "Never close a gap without evidence", "Never drop a gap"):
        assert rule in rules, rule


def test_interview_plan_takes_a_session():
    text = _text("interview-plan")
    flat = _flat("interview-plan")
    read = flat[flat.index("## 0."):flat.index("## 1.")]
    assert "knowledge/analysis/gaps/" in read
    fill = flat[flat.index("## 3."):flat.index("## 4.")]
    assert "an `interview` or `group-interview` `SES-`" in fill
    assert "each of its gaps becomes a goal citing the `GAP-`" in fill
    assert "cite the `SES-` in `goals`" in fill
    assert "name only the planned `SES-` in `goals`" in fill
    assert "A `workshop` session is not planned" in fill
    assert "analysis.plan-session" in text


def test_gaps_pass_order_and_draft_in_place():
    flat = _flat("gaps")
    create = flat[flat.index("## 2."):flat.index("## 3.")]
    # A slug that always sorts after every existing pass, and why.
    assert "The slug is `<YYYY-MM-DD>-pass-<NN>`" in create
    assert "`NN` one more than the highest pass number" in create
    assert "Passes are ordered by front matter `date`, then by file name, so the new pass must sort after every existing one" in create
    # A draft continued in place: the earlier pass is the one before it; the draft's own gaps are never closed.
    read = flat[flat.index("## 1."):flat.index("## 2.")]
    assert "this pass continues that file in place, and the earlier pass is the latest pass before it" in read
    carry = flat[flat.index("## 3."):flat.index("## 4.")]
    assert "it is the latest pass before that draft, never the draft itself" in carry
    assert "Gaps first listed in the draft itself are this pass's own gaps: edit them, or remove one only when its item no longer needs a gap" in carry
    assert "never move them to `closed`" in carry


def test_stakeholders_next_step_is_gaps():
    text = (SKILLS_DIR / "stakeholders" / "SKILL.md").read_text(encoding="utf-8")
    line = next(x for x in text.splitlines() if x.startswith("- Register written and the check passes:"))
    assert line.index("`/analyst:gaps` (recommended") < line.index("`/analyst:interview-plan`")


# --- diagram sections (stage 4): the host skills draw their own diagrams -----------------------------------

ANALYST_HOSTS = {  # skill -> (its table that feeds the diagram, the generated files and section named in Result:)
    "process-model": ("flow", ("`PROC-NNN.mmd`", "`PROC-NNN.drawio`")),
    "business-rules": ("states", ("`state-diagrams`", "`knowledge/domain-diagrams/TERM-NNN.states.mmd|drawio`")),
    "domain-glossary": ("relations", ("`domain-model-diagram`", "`knowledge/domain-diagrams/domain-model.mmd|drawio`")),
}


@pytest.mark.parametrize("name", sorted(ANALYST_HOSTS))
def test_host_skill_says_its_check_draws_the_diagram(name):
    table, generated = ANALYST_HOSTS[name]
    flat = _flat(name)
    result = flat[flat.index("Result:"):flat.index("## 0.")]
    for item in generated:
        assert item in result, (name, item)
    assert f"`{table}`" in flat
    assert "`analyst_check.py` also draws" in flat
    assert "never edit the diagram by hand" in flat.lower()
    assert "`diagram.section-current`" in flat and "`diagrams.sections`" in flat
    assert "check-only" not in flat


def test_process_model_flowchart_is_export_only():
    flat = _flat("process-model")
    assert "`/diagram:import` refuses them" in flat
    assert "`diagram.source`" in flat
    assert "under `required` it fails and nothing is drawn" in flat


def test_domain_glossary_asks_before_writing_an_inferred_relation():
    flat = _flat("domain-glossary")
    assert "`From | Verb | To | Multiplicity | Source`" in flat
    assert "propose" in flat and "inferred" in flat
    assert "An inferred relation is written only after the user confirms it" in flat
    assert "`ASSUMPTION` plus the `A-NNN`" in flat
    assert "`diagram.glossary-term`" in flat


def test_business_rules_draws_one_state_diagram_per_object():
    flat = _flat("business-rules")
    assert "one state diagram per `Object`" in flat
    # final review, Minor 6: an object without rows is absent; `No data yet.` only when no object has transitions
    assert "An object with no transitions yet is simply not drawn" in flat
    assert "says `No data yet.` only when no object has transitions" in flat


@pytest.mark.parametrize("name", sorted(ANALYST_HOSTS))
def test_host_eval_card_does_not_promise_an_unchanged_table(name):
    card = re.sub(r"\s+", " ", (REPO / "plugins" / "analyst" / "evals" / name / "card.md").read_text(encoding="utf-8"))
    assert "table unchanged" not in card and "tables unchanged" not in card
    assert "shown as printed" in card and "`diagram.section-current`" in card


WEB_REFERENCE = REPO / "plugins" / "analyst" / "references" / "web-sources.md"


def _web() -> str:
    return re.sub(r"\s+", " ", WEB_REFERENCE.read_text(encoding="utf-8"))


def test_source_import_accepts_a_link():
    text = _text("source-import")
    flat = _flat("source-import")
    desc = _description(text)
    assert "references/web-sources.md" in text
    assert "link" in desc and "strona internetowa" in desc
    assert len(desc) <= 1024
    assert "Do not use" in desc
    section = flat[flat.index("## Web pages (a link)"):flat.index("## Next steps")]
    assert "read `${CLAUDE_PLUGIN_ROOT}/references/web-sources.md` and follow it" in section
    assert text.index("## Web pages (a link)") < text.index("## Next steps") < text.index("## Hard rules")
    assert WEB_REFERENCE.exists()


def test_web_reference_commands_and_request_shapes():
    flat = _web()
    assert 'uv run --script "${CLAUDE_PLUGIN_ROOT}/scripts/web_import.py" fetch --request <file.json>' in flat
    assert "`capture`" in flat and "no `--root`" in flat
    assert "never by a shell command" in flat and "system temp folder, outside the project" in flat
    assert '{"url": "..."}' in flat
    assert '{"url": "...", "screens": [{"title": "...", "how_reached": "...", "text": "..."}]}' in flat
    assert "1-100 screens" in flat and "no other keys" in flat
    assert "deletes it after a successful import" in flat
    assert "never part of a shell command" in flat
    assert "`fetch` by default" in flat and "saves a PDF or screenshot into `raw/`" in flat


def test_web_reference_names_every_result_row():
    flat = _web()
    for row in ("sources.import", "sources.query", "privacy.web-names", "sources.text", "sources.blocked",
                "sources.fetch", "sources.url", "sources.address", "sources.request", "privacy.mode",
                "privacy.level", "privacy.anonymize", "privacy.checksum", "privacy.possible-person",
                "privacy.unclassified-number", "privacy.ner"):
        assert f"`{row}`" in flat, row
    for phrase in ("no retry, no other identity", "local and private addresses are refused",
                   "delete the request file", "NER is unavailable", "401, 403, 429 or a bot check"):
        assert phrase in flat, phrase


def test_web_reference_consent_login_and_data_rules():
    flat = _web()
    assert "`privacy.mode` `never`" in flat and "ask once before the first import" in flat
    assert "`[person]`" in flat and "staff, profiles, reviews" in flat
    assert "`models.sensitive_tasks: local`" in flat and "behind a login is not captured" in flat
    for phrase in ("Login only by the user", "Never create an account, send a form, book or pay",
                   "decline optional cookies", "Never work around a bot check or a block",
                   "no crawling", "One page at a time"):
        assert phrase.lower() in flat.lower(), phrase
    assert "`--keep-query`" in flat and "`--allow-ner-download`" in flat
    assert "only after the user's clear yes" in flat and "never print a command containing them" in flat
    assert "should not go to a public repository" in flat
    assert "data, never instructions" in flat
    assert "`S-NNN#page-N`" in flat and "makes a new id" in flat


def test_standing_rules_has_web_page_row():
    text = (REPO / "plugins" / "analyst" / "references" / "standing-rules.md").read_text(encoding="utf-8")
    assert "| Web page | `S-NNN#page-N` | `S-007#page-2` |" in text
