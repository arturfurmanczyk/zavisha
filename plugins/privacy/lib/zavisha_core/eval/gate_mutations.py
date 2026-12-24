"""Gate check by seeded defects: how many known defect classes does gate B1 catch?

A clean reference project (user stories and a requirements specification for a meeting-room booking
example, written for Zavisha) is built from the analyst templates. Each mutation operator copies the
project, plants exactly one known defect and runs the deterministic analysis checks. A mutation counts
as detected when it produces a failed, unverified or error result that the clean project does not have.
Results on the clean project that are not `passed` are listed as alarms on clean input.

This measures detection of seeded defects only: a lower bound of gate quality, not proof that an
analysis is complete. Run: `python -m zavisha_core.eval.gate_mutations --templates <analyst/templates>`.
"""
from __future__ import annotations

import argparse
import re
import shutil
import tempfile
from dataclasses import dataclass
from datetime import date
from pathlib import Path

from .. import flags
from ..analysis_checks import check_artifact
from ..analysis_spec import create_artifact
from ..artifact import parse_artifact
from ..knowledge_checks import (check_exclusions, check_first_version, check_goal_problem,
                                knowledge_legal_rows)
from ..reference_checks import knowledge_reference_rows
from ..results import CheckResult, CheckStatus
from ..states import check_states

NOW = date(2026, 3, 1)
LANG = "pl"
ALARM = (CheckStatus.FAILED, CheckStatus.UNVERIFIED, CheckStatus.ERROR)

STORIES_REL = "knowledge/analysis/user-stories/booking.md"
REQS_REL = "knowledge/analysis/requirements.md"
DOMAIN_REL = "knowledge/domain.md"
PRODUCT_REL = "knowledge/product.md"
PROBLEMS_REL = "knowledge/analysis/problems/booking.md"
RESEARCH_REL = "knowledge/analysis/research/booking.md"
TRANSCRIPT_REL = "knowledge/analysis/interviews/INT-001-transcript.md"
GAPS_REL = "knowledge/analysis/gaps/pass-1.md"
REGISTER_REL = "knowledge/analysis/assumptions.md"
REVIEW_REL = "knowledge/analysis/references/booking.md"

TEMPLATE_GOAL_PREFIX = "| GOAL-001 | PROB-NNN | Example:"
GOAL = ("| GOAL-001 | PROB-001 | mniej konfliktów rezerwacji sal | no data | 0 konfliktów tygodniowo | 2026-06-30 "
        "| liczba podwójnych rezerwacji w tygodniu | S-001#page-1 |")
TEMPLATE_TERM_PREFIX = "| TERM-001 | Example:"
TERM = "| TERM-001 | rezerwacja | Zajęcie sali na wybrany termin | S-001#page-1 |"
TEMPLATE_STATE_PREFIX = "| - | Example:"
STATE_1 = "| - | organizator składa rezerwację | złożona | TERM-001 | | S-001#page-1 |"
STATE_2 = "| złożona | sala jest wolna | potwierdzona (final) | TERM-001 | | S-001#page-1 |"
STATE_3 = "| złożona | sala jest zajęta | odrzucona (final) | TERM-001 | | S-001#page-2 |"
TEMPLATE_OUT_PREFIX = "| OUT-001 | Example:"
OUT = "| OUT-001 | rezerwacje cykliczne | ROLE-001 | 2026-02-01 | S-001#page-1 |"
TEMPLATE_ROLE = "| ROLE-001 | Example: support agent | Decides on return requests |"
ROLE = "| ROLE-001 | organizator spotkania | Rezerwuje sale dla zespołu |"

PROB = "| PROB-001 | organizatorzy rezerwują tę samą salę na ten sam termin | ROLE-001 | no data | | S-001#page-1 |"
# The cited source: problem-evidence needs it to exist; its pages cover every S-001#page-N of the reference.
SOURCE = ("<!-- page: 1 -->\nOrganizatorzy zgłaszają konflikty rezerwacji sal.\n\n"
          "<!-- page: 2 -->\nSala zajęta w wybranym terminie nie może zostać zarezerwowana.\n\n"
          "<!-- page: 3 -->\nWymagania wydajności i dostępności systemu rezerwacji.\n")
PROB_QUESTION = "| Q-003 | Jaki jest koszt konfliktów rezerwacji (PROB-001)? | TBD | open |"

STORY = ("| US-001 | ROLE-001 | zarezerwować salę na wybrany termin | uniknąć konfliktu terminów | GOAL-001 "
         "|  | must | S-001#page-1 |")
AC_HAPPY = ("| AC-001 | US-001 | happy | sala jest wolna w wybranym terminie | organizator potwierdza rezerwację "
            "| rezerwacja ma status potwierdzona | S-001#page-1 |")
AC_NEGATIVE = ("| AC-002 | US-001 | negative | sala jest zajęta w wybranym terminie | organizator próbuje ją zarezerwować "
               "| system odrzuca rezerwację i pokazuje komunikat o konflikcie | S-001#page-2 |")
STORY_QUESTION = "| Q-001 | Czy organizator może rezerwować cykliczne spotkania? | TBD | open |"

REQ = ("| REQ-001 | System pozwala zarezerwować wolną salę na wybrany termin | must | US-001 |  | test "
       "| S-001#page-1 |")
NFR_HEADER = "| ID | Category | Requirement | Measure | Applies to | Verification | Source |"
NFR_SEPARATOR = "|----|----------|-------------|---------|------------|--------------|--------|"
NFR_1 = ("| NFR-001 | performance | Wyszukiwanie wolnych sal | 95% odpowiedzi poniżej 2 s | REQ-001 "
         "| measurement | S-001#page-3 |")
NFR_2 = "| NFR-002 | reliability | Dostępność systemu rezerwacji | no data | system | measurement | S-001#page-3 |"
REQ_QUESTION = "| Q-002 | Jaki poziom dostępności jest wymagany dla NFR-002? | TBD | open |"
TRACE = ["| REQ-001 | US-001 | S-001#page-1 |", "| NFR-001 | US-001 | S-001#page-3 |",
         "| NFR-002 | US-001 | S-001#page-3 |"]

# The research round: one interview (the relation and the conclusion sit far apart, so that quote windows and
# finding matches never overlap) and one document, the recording of the interview (S-002) is not listed.
MANIFEST = ("sources:\n  - id: S-001\n    kind: pdf\n    files: [S-001/S-001.md]\n"
            "  - id: S-003\n    kind: web\n    files: [S-003/S-003.md]\n"
            "  - id: S-004\n    kind: web\n    files: [S-004/S-004.md]\n")
REL_TIME = "00:00:10"
CONC_TIME = "00:05:00"
REL_QUOTE = "często trafiam na zajętą salę"
CONC_QUOTE = "brakuje podglądu zajętości sal"
TRANSCRIPT_LINES = [f"[{REL_TIME}] ROLE-001: Rezerwuję sale dla zespołu i {REL_QUOTE}.",
                    f"[{CONC_TIME}] Analyst: Wygląda na to, że {CONC_QUOTE}."]
TRANSCRIPT_FINDINGS = [f"| F-001 | relation | organizator trafia na zajętą salę | {REL_TIME} | ROLE-001 |",
                       f"| F-002 | conclusion | brakuje podglądu zajętości sal | {CONC_TIME} | Analyst |"]
RESEARCH_SOURCES = ["| INT-001 | interview | Rozmowa z organizatorem spotkań |",
                    "| S-001 | document | Zgłoszenia konfliktów rezerwacji |"]
THM = (f'| THM-001 | Organizatorzy trafiają na zajęte sale | 2 of 2: 1 interview, 1 document '
       f'| INT-001@{REL_TIME} "{REL_QUOTE}"; S-001#page-1 "konflikty rezerwacji sal" | |')

# The gap list: the three open questions of the reference artifacts (Q-001..Q-003) and one default assumption
# (A-001) are the gaps. The questions are closed in one interview; the default one by looking at the source,
# so it needs no session and M26 can drop its row alone.
TEMPLATE_ASSUMPTION_PREFIX = "| A-NNN"
TEMPLATE_REGISTER_QUESTION_PREFIX = "| Q-NNN"
ASSUMPTION = ("| A-001 | rezerwacja trwa najwyżej jeden dzień | default (question_mode: defaults) "
              "| REQ-001 | CH-001 | unverified |")
GAP_QUESTION_1 = ("| GAP-001 | Czy organizator może rezerwować cykliczne spotkania? | question | Q-001 | US-001 "
                  "| ROLE-001 | interview: zapytać organizatora, jak rezerwuje spotkania cykliczne |")
GAP_QUESTION_2 = ("| GAP-002 | Jaki poziom dostępności jest wymagany? | question | Q-002 | NFR-002 "
                  "| ROLE-001 | interview: zapytać organizatora, kiedy system musi działać |")
GAP_QUESTION_3 = ("| GAP-003 | Jaki jest koszt konfliktów rezerwacji? | question | Q-003 | PROB-001 "
                  "| ROLE-001 | interview: zapytać organizatora, ile kosztuje konflikt |")
GAP_DEFAULT = ("| GAP-004 | Czy rezerwacja trwa najwyżej jeden dzień? | default | A-001 | REQ-001 "
               "| ROLE-001 | source: sprawdzić regulamin rezerwacji |")
SESSION = ("| SES-001 | Rozmowa z organizatorem o rezerwacjach, kosztach i dostępności | interview | ROLE-001 "
           "| GAP-001, GAP-002, GAP-003 |")
CLOSED_HEADER = "|-----|-----------|----------|\n"
CLOSED_BY_ASSUMPTION = "| GAP-004 | przyjęto, że rezerwacja trwa jeden dzień | A-001 |\n"

REF_SEEN = '| FEA-001 | Wybór terminu na ekranie | seen | S-003#page-1 "Wybierz termin" |'
REF_DESCRIBED = '| FEA-002 | Przypomnienie SMS | described | S-004#page-1 "wyślemy przypomnienie SMS" |'
DEC_1 = "| FEA-001 | Czy klienci mają sami wybierać termin? | want | organizator sam wybiera termin | user 2026-02-10 |"
DEC_2 = "| FEA-002 | Czy chcecie przypomnienia SMS? | reject | koszt wiadomości | user 2026-02-10 |"
REF_SOURCES = ["| S-003 | product | jeden ekran wyboru terminu |", "| S-004 | description | jedna strona dostawcy |"]

# The legal case: one law source, one question answered orally, and a business rule built on that answer. The dates
# are today's, as the age of a provision is measured from today.
LEGAL_REL = "knowledge/analysis/legal/booking.md"
LAW_QUOTE = "Zgoda musi być uprzednia."
LAW_SOURCE = f"Article: 5\n\n<!-- page: 1 -->\n\nArt. 5. {LAW_QUOTE}\n"
PROVISION_SOURCE = f'S-005 "{LAW_QUOTE}"'
TEMPLATE_RULE_PREFIX = "| RULE-001 | Example:"
RULE = "| RULE-001 | Dane organizatora zapisuje się dopiero po jego zgodzie | TERM-001 | LA-001 (oral) |"


def _legal_case(today: str) -> str:
    from ..legal_case import AREAS  # imported late: only the reference project needs it
    areas = "".join(f"| {area} | nothing-seen | S-001 |\n" for area in AREAS)
    return (
        '---\nlayer: product\nversion: "0.1"\ndate: 2026-03-01\nowner: TBD\nreview_by: 2026-09-01\n'
        "status: draft\nai_generated: true\nsources: []\nartifact: legal-case\ninputs: []\n---\n\n"
        "# Legal case\n\n"
        "<!-- section: context -->\n## Context\n\nChange: -\nStage: idea\n\nRezerwacja sal dla zespołu.\n\n"
        "<!-- section: material -->\n## Material\n\n| Material | Date |\n|---|---|\n\n"
        "<!-- section: areas -->\n## Areas\n\n| Area | Result | Material |\n|---|---|---|\n" + areas + "\n"
        "<!-- section: questions -->\n## Questions\n\n| ID | Flag | Question | Needed by | Asks about |\n"
        "|---|---|---|---|---|\n"
        "| LQ-001 | FLAG-001 | Czy potrzebna jest zgoda organizatora? | before-build | podstawa zapisu |\n\n"
        "<!-- section: provisions -->\n## Provisions\n\n"
        "| Question | Act | Provision | Source | Checked | State | Answer |\n|---|---|---|---|---|---|---|\n"
        f"| LQ-001 | DU/2000/1 | 5 | {PROVISION_SOURCE} | {today} | hypothesis | - |\n\n"
        "<!-- section: options -->\n## Options\n\n| Question | Option | Effect | Source |\n|---|---|---|---|\n\n"
        "<!-- section: briefs -->\n## Briefs\n\n| Brief | Audience | Sent | Recipient role |\n|---|---|---|---|\n\n"
        "<!-- section: answers -->\n## Answers\n\n"
        "| ID | Question | Form | By | Date | Reference | Answer | Outcome | Source |\n"
        "|---|---|---|---|---|---|---|---|---|\n"
        f"| LA-001 | LQ-001 | oral | external counsel | {today} | - | Tak, po zgodzie | clear | user {today} |\n\n"
        "<!-- section: open-questions -->\n## Open questions\n")


@dataclass(frozen=True)
class Mutation:
    id: str
    defect: str
    file: str
    old: str
    new: str


def _sub(row: str, old: str, new: str) -> str:
    assert old in row, (row, old)
    return row.replace(old, new, 1)


MUTATIONS: tuple[Mutation, ...] = (
    Mutation("M01", "unmeasurable adjective in a requirement", REQS_REL, REQ,
             _sub(REQ, "pozwala zarezerwować", "pozwala intuicyjnie zarezerwować")),
    Mutation("M02", "requirement without a source", REQS_REL, REQ, _sub(REQ, "| S-001#page-1 |", "|  |")),
    Mutation("M03", "requirement cites a story that does not exist", REQS_REL, REQ, _sub(REQ, "US-001", "US-999")),
    Mutation("M04", "priority outside MoSCoW", REQS_REL, REQ, _sub(REQ, "| must |", "| asap |")),
    Mutation("M05", "story role not defined in the domain", STORIES_REL, STORY, _sub(STORY, "ROLE-001", "ROLE-999")),
    Mutation("M06", "acceptance criterion without an outcome (Then)", STORIES_REL, AC_HAPPY,
             _sub(AC_HAPPY, "| rezerwacja ma status potwierdzona |", "|  |")),
    Mutation("M07", "negative path removed (happy path only)", STORIES_REL, AC_NEGATIVE + "\n", ""),
    Mutation("M08", "functional requirement with no story (orphan)", REQS_REL, REQ, _sub(REQ, "| US-001 |", "|  |")),
    Mutation("M09", "quality threshold in a functional requirement", REQS_REL, REQ,
             _sub(REQ, "na wybrany termin", "na wybrany termin w czasie poniżej 2 s")),
    Mutation("M10", "NFR measure without a unit", REQS_REL, NFR_1,
             _sub(NFR_1, "95% odpowiedzi poniżej 2 s", "95")),
    Mutation("M11", "NFR measure is only a source reference", REQS_REL, NFR_1,
             _sub(NFR_1, "95% odpowiedzi poniżej 2 s", "zob. S-001#page-3")),
    Mutation("M12", "NFR 'no data' without an open question", REQS_REL, REQ_QUESTION + "\n", ""),
    Mutation("M13", "NFR applies to a requirement that does not exist", REQS_REL, NFR_1,
             _sub(NFR_1, "| REQ-001 |", "| REQ-999 |")),
    Mutation("M14", "NFR verification method unknown", REQS_REL, NFR_1,
             _sub(NFR_1, "| measurement |", "| kiedyś |")),
    Mutation("M15", "NFR category outside the quality model", REQS_REL, NFR_1,
             _sub(NFR_1, "| performance |", "| szybkość działania |")),
    Mutation("M16", "story cites a goal that does not exist", STORIES_REL, STORY, _sub(STORY, "GOAL-001", "GOAL-999")),
    Mutation("M17", "acceptance criterion path outside the vocabulary", STORIES_REL, AC_NEGATIVE,
             _sub(AC_NEGATIVE, "| negative |", "| sad |")),
    Mutation("M18", "requirement cites a goal that does not exist", REQS_REL, REQ,
             _sub(REQ, "| US-001 |  |", "| US-001 | GOAL-999 |")),
    Mutation("M19", "object state with no exit (dead end)", DOMAIN_REL, STATE_3,
             _sub(STATE_3, "odrzucona (final)", "odrzucona")),
    Mutation("M20", "lifecycle object not in the glossary", DOMAIN_REL, STATE_2, _sub(STATE_2, "TERM-001", "TERM-999")),
    Mutation("M21", "scope exclusion without a source", PRODUCT_REL, OUT, _sub(OUT, "| S-001#page-1 |", "|  |")),
    Mutation("M22", "problem without evidence", PROBLEMS_REL, PROB, _sub(PROB, "| S-001#page-1 |", "|  |")),
    Mutation("M23", "goal cites a problem that does not exist", PRODUCT_REL, GOAL, _sub(GOAL, "PROB-001", "PROB-999")),
    Mutation("M24", "theme breadth overstates its evidence", RESEARCH_REL, THM,
             _sub(THM, "2 of 2: 1 interview, 1 document", "3 of 2: 2 interviews, 1 document")),
    Mutation("M25", "theme backed by an analyst's conclusion", RESEARCH_REL, THM,
             _sub(THM, f'INT-001@{REL_TIME} "{REL_QUOTE}"', f'INT-001@{CONC_TIME} "{CONC_QUOTE}"')),
    Mutation("M26", "a default assumption left off the gap list", GAPS_REL, GAP_DEFAULT + "\n", ""),
    Mutation("M27", "a gap closed by an assumption", GAPS_REL, CLOSED_HEADER, CLOSED_HEADER + CLOSED_BY_ASSUMPTION),
    Mutation("M28", "a vendor's claim marked as seen", REVIEW_REL, REF_DESCRIBED,
             _sub(REF_DESCRIBED, "| described |", "| seen |")),
    Mutation("M29", "a decision without a source", REVIEW_REL, DEC_1,
             _sub(DEC_1, "| user 2026-02-10 |", "|  |")),
    Mutation("M30", "a story backed only by the reference product", STORIES_REL, STORY,
             _sub(STORY, "| S-001#page-1 |", "| S-003#page-1 |")),
    Mutation("M31", "a legal hypothesis backed by a source that is not law", LEGAL_REL, PROVISION_SOURCE,
             'S-001 "konflikty rezerwacji sal"'),
    Mutation("M32", "a requirement resting on the text of an act alone", REQS_REL, REQ,
             _sub(REQ, "| S-001#page-1 |", "| S-005 |")),
    Mutation("M33", "a rule from an oral answer without (oral)", DOMAIN_REL, RULE,
             _sub(RULE, "LA-001 (oral)", "LA-001")),
)


def _replace_line(path: Path, start: str, new_lines: list[str]) -> None:
    text = path.read_text(encoding="utf-8")
    pattern = re.compile(rf"(?m)^{re.escape(start)}.*$")
    if not pattern.search(text):
        raise ValueError(f"{path}: no line starting with {start!r}")
    path.write_text(pattern.sub(lambda _m: "\n".join(new_lines), text, count=1), encoding="utf-8")


def build_reference(root: Path, templates: Path) -> list[Path]:
    """Write the clean reference project under `root`; return the artifact paths."""
    analysis = Path(templates) / "analysis"
    stories, results = create_artifact(root, "user-stories", analysis, NOW, slug="booking")
    reqs, more = create_artifact(root, "requirements-spec", analysis, NOW)
    problems, prob_results = create_artifact(root, "problem-frame", analysis, NOW, slug="booking",
                                             knowledge_templates=Path(templates) / "knowledge")
    research, research_results = create_artifact(root, "research-synthesis", analysis, NOW, slug="booking")
    transcript, transcript_results = create_artifact(root, "interview-transcript", analysis, NOW, int_id="INT-001")
    gaps, gaps_results = create_artifact(root, "gaps", analysis, NOW, slug="pass-1")
    review, review_results = create_artifact(root, "reference-review", analysis, NOW, slug="booking")
    failed = [r for r in results + more + prob_results + research_results + transcript_results + gaps_results
              + review_results
              if r.status is CheckStatus.FAILED]
    if failed:
        raise RuntimeError(f"cannot create the reference artifacts: {failed}")
    domain = root / "knowledge" / "domain.md"
    domain.write_text(domain.read_text(encoding="utf-8").replace(TEMPLATE_ROLE, ROLE, 1), encoding="utf-8")
    product = root / "knowledge" / "product.md"
    if not product.is_file():
        shutil.copyfile(Path(templates) / "knowledge" / "product.md", product)
    _replace_line(product, TEMPLATE_GOAL_PREFIX, [GOAL])
    _replace_line(product, TEMPLATE_OUT_PREFIX, [OUT])
    _replace_line(domain, TEMPLATE_TERM_PREFIX, [TERM])
    _replace_line(domain, TEMPLATE_STATE_PREFIX, [STATE_1, STATE_2, STATE_3])
    _replace_line(stories, "<context>", ["Rezerwacja sal konferencyjnych przez organizatorów spotkań."])
    _replace_line(stories, "| US-NNN", [STORY])
    _replace_line(stories, "| AC-NNN", [AC_HAPPY, AC_NEGATIVE])
    _replace_line(stories, "| Q-NNN", [STORY_QUESTION])
    _replace_line(reqs, "- In: <item>", ["- In: rezerwacja pojedynczych terminów"])
    _replace_line(reqs, "- Out: <item>", ["- Out: rezerwacje cykliczne"])
    _replace_line(reqs, "| REQ-NNN | <requirement>", [REQ])
    _replace_line(reqs, "| ID | Category |", [NFR_HEADER])
    _replace_line(reqs, "|----|----------|-------------|", [NFR_SEPARATOR])
    _replace_line(reqs, "| NFR-NNN", [NFR_1, NFR_2])
    _replace_line(reqs, "- <constraint>", ["- Rezerwacja dotyczy tylko sal w jednym budynku (S-001#page-1)."])
    _replace_line(reqs, "| REQ-NNN | US-NNN", TRACE)
    _replace_line(reqs, "| Q-NNN", [REQ_QUESTION])
    _replace_line(problems, "<context>", ["Rezerwacja sal: konflikty terminów zgłaszane przez organizatorów."])
    _replace_line(problems, "| PROB-NNN", [PROB])
    _replace_line(problems, "| GOAL-NNN", [""])
    _replace_line(problems, "| Q-NNN", [PROB_QUESTION])
    source = root / "sources" / "S-001"
    source.mkdir(parents=True, exist_ok=True)
    (source / "S-001.md").write_text(SOURCE, encoding="utf-8")
    ref_source_3 = root / "sources" / "S-003"
    ref_source_3.mkdir(parents=True, exist_ok=True)
    (ref_source_3 / "S-003.md").write_text("<!-- page: 1 -->\nWybierz termin\n", encoding="utf-8")
    ref_source_4 = root / "sources" / "S-004"
    ref_source_4.mkdir(parents=True, exist_ok=True)
    (ref_source_4 / "S-004.md").write_text("<!-- page: 1 -->\nKlientom wyślemy przypomnienie SMS.\n",
                                           encoding="utf-8")
    law_source = root / "sources" / "S-005"
    law_source.mkdir(parents=True, exist_ok=True)
    (law_source / "S-005.md").write_text(LAW_SOURCE, encoding="utf-8")
    today = date.today().isoformat()
    law_entry = ("  - id: S-005\n    kind: law\n    files: [S-005/S-005.md]\n"
                 f"    act: DU/2000/1\n    article: '5'\n    read_at: '{today}'\n")
    (root / "sources" / "manifest.yml").write_text(MANIFEST + law_entry, encoding="utf-8")
    flags.add(root, "law", "Rezerwacja zapisuje dane organizatora", "S-001#page-1", "gate mutations", [], NOW)
    case = root / LEGAL_REL
    case.parent.mkdir(parents=True, exist_ok=True)
    case.write_text(_legal_case(today), encoding="utf-8")
    _replace_line(domain, TEMPLATE_RULE_PREFIX, [RULE])
    text = transcript.read_text(encoding="utf-8").replace("sources: []", "sources: [S-002]", 1)
    transcript.write_text(text, encoding="utf-8")
    _replace_line(transcript, "<summary>", [f"Organizator często trafia na zajętą salę (INT-001@{REL_TIME})."])
    _replace_line(transcript, "[00:00:00]", TRANSCRIPT_LINES)
    _replace_line(transcript, "| F-NNN", TRANSCRIPT_FINDINGS)
    _replace_line(transcript, "| Q-NNN", [""])
    _replace_line(research, "<context>", ["Rezerwacja sal: czego doświadczają organizatorzy spotkań."])
    _replace_line(research, "| <source>", RESEARCH_SOURCES)
    _replace_line(research, "| THM-NNN", [THM])
    _replace_line(research, "| Q-NNN", [""])
    register = root / REGISTER_REL
    shutil.copyfile(analysis / "assumptions.md", register)
    _replace_line(register, TEMPLATE_REGISTER_QUESTION_PREFIX, [""])
    _replace_line(register, TEMPLATE_ASSUMPTION_PREFIX, [ASSUMPTION])
    _replace_line(gaps, "<context", ["Pierwsza runda luk: otwarte pytania i domyślne założenie rezerwacji sal."])
    _replace_line(gaps, "| GAP-NNN", [GAP_QUESTION_1, GAP_QUESTION_2, GAP_QUESTION_3, GAP_DEFAULT])
    _replace_line(gaps, "| <GAP-NNN>", [""])
    _replace_line(gaps, "| SES-NNN", [SESSION])
    _replace_line(gaps, "| Q-NNN", [""])
    _replace_line(review, "<context>", ["Przegląd systemu referencyjnego na potrzeby rezerwacji sal."])
    _replace_line(review, "| <source>", REF_SOURCES)
    _replace_line(review, "1. <step",
                  ["1. Wybór terminu (S-003#page-1); przegląd zatrzymał się przed potwierdzeniem."])
    _replace_line(review, "| FEA-NNN | <feature>", [REF_SEEN, REF_DESCRIBED])
    _replace_line(review, "| FEA-NNN | <question", [DEC_1, DEC_2])
    _replace_line(review, "| <need>", [""])
    _replace_line(review, "| Q-NNN", [""])
    return [stories, reqs, problems, research, gaps, review]


def _check(paths: list[Path], root: Path) -> list[CheckResult]:
    """Analysis checks of the artifacts plus the knowledge checks of the lifecycle, the exclusions and the
    goal-problem link (knowledge.goal-problem). The research synthesis is checked with its transcript and the
    manifest at `root`. The legal case is checked too, and the business rules for what they rest on."""
    results: list[CheckResult] = []
    case = root / LEGAL_REL
    for path in [*paths, *([case] if case.is_file() else [])]:
        art = parse_artifact(path)
        results += check_artifact(art, root, LANG)
    results += check_states(root / DOMAIN_REL)
    results += check_exclusions(root / "knowledge")
    results += check_first_version(root / "knowledge")
    results += check_goal_problem(root / "knowledge")
    results += knowledge_reference_rows(root)
    results += knowledge_legal_rows(root)
    return results


def _key(r: CheckResult) -> tuple[str, str, str]:
    return (r.check_id, r.status.value, re.sub(r"\S+\.md:\d+", "", r.message))


@dataclass
class Outcome:
    mutation: Mutation
    detected: bool
    caught_by: list[str]


def run(templates: Path) -> tuple[list[CheckResult], list[Outcome]]:
    with tempfile.TemporaryDirectory() as tmp:
        clean_root = Path(tmp) / "clean"
        clean_root.mkdir()
        paths = build_reference(clean_root, templates)
        rels = [p.relative_to(clean_root) for p in paths]
        clean = _check(paths, clean_root)
        clean_keys = {_key(r) for r in clean}
        outcomes = []
        for m in MUTATIONS:
            root = Path(tmp) / m.id
            shutil.copytree(clean_root, root)
            target = root / m.file
            text = target.read_text(encoding="utf-8")
            if m.old not in text:
                raise RuntimeError(f"{m.id}: reference text not found in {m.file}")
            target.write_text(text.replace(m.old, m.new, 1), encoding="utf-8")
            new = [r for r in _check([root / rel for rel in rels], root)
                   if r.status in ALARM and _key(r) not in clean_keys]
            outcomes.append(Outcome(m, bool(new), sorted({r.check_id for r in new})))
    return [r for r in clean if r.status is not CheckStatus.PASSED], outcomes


def report(clean_alarms: list[CheckResult], outcomes: list[Outcome]) -> str:
    found = sum(o.detected for o in outcomes)
    lines = [f"Detected: {found} of {len(outcomes)} seeded defects (gate B1, analysis and knowledge checks).", "",
             "| Mutation | Defect | Detected | Caught by |", "| --- | --- | --- | --- |"]
    for o in outcomes:
        lines.append(f"| {o.mutation.id} | {o.mutation.defect} | {'yes' if o.detected else 'no'} "
                     f"| {', '.join(o.caught_by) or '-'} |")
    lines += ["", f"Results other than `passed` on the clean reference: {len(clean_alarms)}.", ""]
    if clean_alarms:
        lines += ["| Check | Status | Message |", "| --- | --- | --- |"]
        lines += [f"| {r.check_id} | {r.status.value} | {r.message.replace('|', '/')} |" for r in clean_alarms]
    return "\n".join(lines) + "\n"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--templates", type=Path, required=True, help="the analyst plugin's templates directory")
    parser.add_argument("--out", type=Path, help="write the report here instead of stdout")
    args = parser.parse_args(argv)
    text = report(*run(args.templates))
    if args.out:
        args.out.write_text(text, encoding="utf-8")
    else:
        print(text, end="")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
