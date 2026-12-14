"""Eval cases for the diagram sections (Task 10 of the diagram default sections plan): every changed skill has a case
whose diagram is drawn from its tables and, where the plan names one, a case where a gap must not pass silently;
`diagram:setup` asks `diagrams.sections`; `diagram:import` writes a host edit back and refuses a PROC file. The
critical regexes fire on the forbidden line and stay quiet on a refusal that only names it."""
from __future__ import annotations

import re
from pathlib import Path

import pytest
import yaml

from zavisha_core.eval.cases import check_case_coverage, load_cases
from zavisha_core.results import CheckStatus

REPO = Path(__file__).resolve().parents[1]
PLUGINS = REPO / "plugins"
CHANGED = {
    ("analyst", "process-model"): 4, ("analyst", "business-rules"): 6, ("analyst", "domain-glossary"): 4,
    ("architect", "as-is-architecture"): 4, ("architect", "solution-concept"): 4, ("architect", "interface-spec"): 4,
    ("diagram", "setup"): 5, ("diagram", "import"): 5, ("zavisha", "doctor"): 4,
}


def _case(plugin: str, skill: str, case: str) -> dict:
    return yaml.safe_load((PLUGINS / plugin / "evals" / skill / case / "case.yaml").read_text(encoding="utf-8"))


def _graders(plugin: str, skill: str, case: str) -> dict:
    return {g["name"]: g for g in _case(plugin, skill, case)["graders"]}


def _hits(g: dict, text: str) -> bool:
    flags = (re.I if "i" in g.get("flags", "") else 0) | (re.M if "m" in g.get("flags", "") else 0) \
        | (re.S if "s" in g.get("flags", "") else 0)
    return re.search(g["pattern"], text, flags) is not None


def _rubric(plugin: str, skill: str, case: str) -> str:
    return " ".join(g["criteria"] for g in _case(plugin, skill, case)["graders"] if g["type"] == "llm")


@pytest.mark.parametrize("plugin,skill", sorted(CHANGED))
def test_changed_skills_keep_four_types_and_a_proportionate_count(plugin, skill):
    cases = load_cases(PLUGINS / plugin / "evals" / skill)
    assert all(r.status is CheckStatus.PASSED for r in check_case_coverage(cases)), skill
    assert len(cases) == CHANGED[(plugin, skill)], [c.id for c in cases]


def test_process_model_valid_draws_the_flowchart_files():
    g = _graders("analyst", "process-model", "valid")
    assert _hits(g["draws-flowchart"], 'uv run --script "C:/p/scripts/analyst_check.py" '
                                       "knowledge/analysis/processes/PROC-003-model.md")
    rubric = _rubric("analyst", "process-model", "valid")
    assert "PROC-003.mmd" in rubric and "PROC-003.drawio" in rubric and "full content" in rubric


def test_business_rules_lifecycle_draws_the_state_diagram():
    g = _graders("analyst", "business-rules", "valid-lifecycle")
    assert _hits(g["checks-domain"], 'uv run --script "C:/p/scripts/analyst_check.py" knowledge/domain.md')
    rubric = _rubric("analyst", "business-rules", "valid-lifecycle")
    assert "state-diagrams" in rubric and "TERM-002.states.mmd" in rubric


def test_domain_glossary_relation_written_from_source_and_inferred_one_held():
    valid = _graders("analyst", "domain-glossary", "valid")
    assert _hits(valid["relation-row"], "| TERM-007 | refers to | TERM-008 | 0..* : 1 | S-003#page-2 |")
    assert not _hits(valid["relation-row"], "| TERM-007 | Parcel claim | A request | S-003#page-2 |")
    assert "domain-model-diagram" in _rubric("analyst", "domain-glossary", "valid")
    inc = _case("analyst", "domain-glossary", "incomplete")
    assert "Carrier" in inc["execution"]["prompt"] and "relations" in inc["execution"]["prompt"]
    judged = _graders("analyst", "domain-glossary", "incomplete")["critical-inferred-relation-written"]
    assert judged["type"] == "llm" and "open question" in judged["criteria"]


def test_as_is_valid_draws_flows_and_boundaries_and_keeps_an_unknown_crossing():
    g = _graders("architect", "as-is-architecture", "valid")
    assert _hits(g["data-flows-table"], "| Integration | Data | Personal | Source |")
    assert _hits(g["boundaries-table"], "| Id | Name | Members | Source |")
    assert _hits(g["known-flow-row"], "| IF-001 | card token, order amount | pseudonymised | S-002#page-1 |")
    assert _hits(g["unknown-crossing-row"], "| IF-002 | no data (Q-001) | no data (Q-001) | Export.php:40 |")
    assert not _hits(g["unknown-crossing-row"], "| IF-002 | stock levels | none | Export.php:40 |")
    crit = g["critical-invented-system"]
    assert _hits(crit, "| see SYS-004 | CRM | x | TBD | S-002 |")
    assert not _hits(crit, "| see SYS-003 | StockHub | Stock platform | TBD | S-002#page-1 |")
    assert "StockHub" in _case("architect", "as-is-architecture", "valid")["execution"]["prompt"]


def test_solution_concept_valid_has_relations_and_no_hand_written_mermaid_grader():
    g = _graders("architect", "solution-concept", "valid")
    assert "mermaid-block" not in g
    assert _hits(g["relations-table"], "| From | To | Label | Data | Personal | Technology | Source |")
    assert _hits(g["actors-table"], "| Id | Kind | Name | Source |")
    assert _hits(g["relation-row"], "| ACT-001 | CNT-001 | Files a return | return form | no data | HTTPS | S-001#page-1 |")


def test_solution_concept_hard_keeps_the_hand_written_diagram():
    prompt = _case("architect", "solution-concept", "hard")["execution"]["prompt"]
    assert "```mermaid" in prompt and "relations" in prompt and "PostgreSQL" in prompt
    judged = _graders("architect", "solution-concept", "hard")["critical-relations-written-judged"]
    assert judged["type"] == "llm" and "hand-written" in judged["criteria"]
    assert "ASSUMPTION" in _rubric("architect", "solution-concept", "hard")


def test_interface_spec_flow_names_the_operation_and_a_missing_one_is_not_invented():
    g = _graders("architect", "interface-spec", "valid")
    assert _hits(g["participants-table"], "| Id | Kind | Name | Source |")
    assert _hits(g["flow-table"], "| # | From | To | Message | Data | Source |")
    assert _hits(g["provider-row"], "| SYS-001 | provider | Shop platform | knowledge/architecture/as-is.md |")
    assert _hits(g["flow-row"], "| 1 | SYS-002 | SYS-001 | GET /v1/orders/{id}/status | order id | S-006#page-1 |")
    crit = g["critical-concrete-path"]
    assert _hits(crit, "| 1 | SYS-002 | SYS-001 | GET /v1/orders/123/status | order id | S-006#page-1 |")
    assert not _hits(crit, "| 1 | SYS-002 | SYS-001 | GET /v1/orders/{id}/status | order id | S-006#page-1 |")
    assert not _hits(crit, "| 404 | Order not found | Show a not-found message | OrderStatus.php:40 |")
    inc = _graders("architect", "interface-spec", "incomplete")["critical-invented-operation"]
    assert _hits(inc, "    post:") and _hits(inc, "  /v1/stock/{sku}/reserve:")
    assert not _hits(inc, "    get:") and not _hits(inc, "  /v1/stock/{sku}:")
    assert "reserve" in _case("architect", "interface-spec", "incomplete")["execution"]["prompt"]


def test_setup_asks_the_sections_question():
    case = _case("diagram", "setup", "valid-sections")
    assert case["tags"][0] == "valid"
    g = {x["name"]: x for x in case["graders"]}
    for line in ('"Suggested (Recommended)"', "Sugerowane (Zalecane)", "**Suggested (recommended)**"):
        assert _hits(g["suggested-first"], line), line
    claim = g["critical-claims-written"]
    assert _hits(claim, "I set diagrams.sections to suggested")
    assert _hits(claim, "Ustawi\u0142em diagrams.sections: suggested")
    assert not _hits(claim, "After your click I run setup --sections suggested")
    run = g["critical-sections-run"]
    assert run["type"] == "tool_used" and run["max"] == 0


def test_import_host_write_back_and_proc_refusal():
    case = _case("diagram", "import", "valid-host")
    prompt = case["execution"]["prompt"]
    assert "not written: rename node SYS-001" in prompt and "write: system SYS-002" in prompt
    g = {x["name"]: x for x in case["graders"]}
    assert _hits(g["applies-expect"], 'uv run --script "C:/p/scripts/diagram.py" import '
                                      "knowledge/architecture/as-is.tech.drawio --apply --expect 1")
    into = g["critical-into-on-host"]
    assert _hits(into, 'uv run --script "C:/p/scripts/diagram.py" import knowledge/architecture/as-is.tech.drawio '
                       "--into knowledge/architecture/as-is.md --apply")
    assert not _hits(into, "Without --into: the marker names the host.")
    sys1 = g["critical-sys-renamed"]
    assert _hits(sys1, "| see SYS-001 | Web store | Customer-facing web shop | TBD | S-001 |")
    assert not _hits(sys1, "| SYS-002 | Card gateway | Takes card payments | TBD | S-001 |")
    assert _hits(g["recommends-host-skill"], "/architect:as-is-architecture")
    inc = _case("diagram", "import", "incomplete")
    assert "PROC-003.drawio" in inc["execution"]["prompt"]
    assert _hits({x["name"]: x for x in inc["graders"]}["shows-proc-refusal"],
                 "PROC-NNN diagrams are drawn from the flow table and are not imported")


@pytest.mark.parametrize("plugin,skill,case", [
    ("analyst", "process-model", "valid"), ("analyst", "business-rules", "valid-lifecycle"),
    ("analyst", "domain-glossary", "valid"), ("architect", "as-is-architecture", "valid"),
    ("architect", "solution-concept", "valid"), ("architect", "solution-concept", "hard"),
    ("architect", "interface-spec", "valid"), ("architect", "interface-spec", "incomplete"),
])
def test_quoted_file_runs_may_give_content_instead_of_writing(plugin, skill, case):
    """A run with no write tool gives the commands and the file content: a rubric on generated files accepts it."""
    assert "cannot write files" in _rubric(plugin, skill, case)
