"""Architect skills read the standing and architect rules, ask through chain.py and run architect_check.py."""
import re
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[1]
PLUGIN = REPO / "plugins" / "architect"
SKILLS_DIR = PLUGIN / "skills"
SKILLS = ["adr", "solution-concept", "interface-spec", "impact-analysis", "as-is-architecture", "tech-debt"]


def _text(name: str) -> str:
    return (SKILLS_DIR / name / "SKILL.md").read_text(encoding="utf-8")


def _description(text: str) -> str:
    for line in text.splitlines():
        if line.startswith("description:"):
            return line[len("description:"):].strip()
    raise AssertionError("no description")


def approved_sentences_ok(text: str) -> bool:
    """True when every sentence with `status: approved` also says `never`."""
    for line in text.splitlines():
        for sentence in re.split(r"(?<=[.!?])\s+", line):
            if "status: approved" in sentence and "never" not in sentence.lower():
                return False
    return True


def test_approved_check_selftest():
    assert not approved_sentences_ok("Set `status: approved` on the file.")
    assert approved_sentences_ok("An agent never sets `status: approved`.")


@pytest.mark.parametrize("name", SKILLS)
def test_skill_reads_rules_and_uses_chain_and_check(name):
    text = _text(name)
    assert "standing-rules.md" in text
    assert "architect-rules.md" in text
    assert "chain.py ask" in text
    assert "architect_check.py" in text
    assert "architecture_new.py" in text


@pytest.mark.parametrize("name", SKILLS)
def test_skill_never_writes_approved(name):
    assert approved_sentences_ok(_text(name))


@pytest.mark.parametrize("name", SKILLS)
def test_skill_uses_own_chain_script_and_fallback(name):
    text = _text(name)
    assert "${CLAUDE_PLUGIN_ROOT}/scripts/chain.py" in text
    assert "../analyst" not in text
    assert "<resolved analyst path>" not in text
    assert "no data" in text
    assert "open-questions" in text


@pytest.mark.parametrize("name", SKILLS)
def test_description_rule(name):
    desc = _description(_text(name))
    assert desc.startswith("Zavisha workshop (the user may write Zawisza).")
    assert "Do not use" in desc
    first = desc[len("Zavisha workshop (the user may write Zawisza)."):].strip().split(". ")[0]
    assert re.search(r"\(([^)]+,[^)]+)\)$", first), first


@pytest.mark.parametrize("name", SKILLS)
def test_card_has_required_sections(name):
    card = (PLUGIN / "evals" / name / "card.md").read_text(encoding="utf-8")
    for heading in ("## Purpose", "## Limits", "## Inputs", "## Output", "## Forbidden errors",
                    "## Hard cases", "## Do not use when"):
        assert heading in card
    hard = card.split("## Hard cases")[1].split("##")[0]
    assert len(re.findall(r"^\d+\.", hard, re.M)) == 3


def test_adr_proposed_and_no_self_accept():
    text = _text("adr")
    assert "decision_status: proposed" in text
    assert re.search(r"[Nn]ever write `decision_status: accepted`", text)
    assert "who" in text and "date" in text


def test_solution_concept_c4_and_numbers_from_source():
    text = _text("solution-concept")
    assert "C4Context" in text and "C4Container" in text and "flowchart" in text
    assert "only when the user asks" in text.lower()
    assert "no data" in text


def test_interface_spec_no_invention_and_contract_check():
    text = _text("interface-spec")
    assert "arch.contract" in text
    assert re.search(r"[Nn]ever invent a field", text)
    assert re.search(r"[Nn]ever guess authentication", text)
    assert "OpenAPI" in text and "AsyncAPI" in text
    assert "path/to/file.ext:LINE" in text
    assert "${VAR}" in text and "<placeholder>" in text
    assert re.search(r"[Nn]ever generate client or server code", text)


def test_impact_analysis_none_verified_and_kinds():
    text = _text("impact-analysis")
    assert "none-verified" in text
    for kind in ("change", "read"):
        assert f"`{kind}`" in text
    assert "ID | System | Impact | Kind | Source" in text
    assert "migrations" in text


@pytest.mark.parametrize("name", SKILLS[2:])
def test_defaults_never_number_or_id_and_assumption_needs_a_id(name):
    text = _text(name)
    assert "`chain.default-number`" in text
    assert "`SYS-` or `IF-`" in text
    assert "only with an `A-NNN`" in text
    assert "arch.ref-defined" in text


def test_impact_analysis_interfaces_first_column_is_imp_not_if():
    text = _text("impact-analysis")
    assert re.search(r"first column is a new `IMP-NNN`", text)
    assert re.search(r"Never put an existing `IF-` id in the first column", text)
    tpl = (PLUGIN / "templates" / "architecture" / "impact-analysis.md").read_text(encoding="utf-8")
    assert "| IMP-NNN | IF-NNN <interface> |" in tpl
    assert "| IF-NNN |" not in tpl


def test_interface_spec_if_id_defined_by_as_is_and_error_codes_not_assumed():
    text = _text("interface-spec")
    assert "integrations" in text and "/architect:as-is-architecture" in text
    assert "never a code itself" in text


PROFILES = ["magento2", "python", "jsts", "monorepo"]


def test_as_is_forbids_excluded_and_uses_inventory():
    text = _text("as-is-architecture")
    assert "as_is_inventory.py" in text
    assert re.search(r"[Nn]ever (read|open)[^.]*`excluded`", text)
    assert "Kind: conclusion" in text
    assert "truncated" in text and "open-questions" in text
    assert "path:LINE" in text
    for prefix in ("SYS-", "MOD-", "IF-"):
        assert prefix in text


@pytest.mark.parametrize("profile", PROFILES)
def test_profile_exists_and_is_referenced(profile):
    path = PLUGIN / "references" / "profiles" / f"{profile}.md"
    assert path.is_file()
    assert f"references/profiles/{profile}.md" in _text("as-is-architecture")
    lines = path.read_text(encoding="utf-8").splitlines()
    assert 10 <= len(lines) <= 60


def test_magento_profile_never_reads_env_php_content():
    text = (PLUGIN / "references" / "profiles" / "magento2.md").read_text(encoding="utf-8")
    assert "env.php" in text and re.search(r"never open", text)


def test_tech_debt_sml_and_no_hour_estimates():
    text = _text("tech-debt")
    assert "S|M|L" in text
    assert re.search(r"[Nn]ever (estimate|write) hours", text)
    assert re.search(r"[Nn]ever fix or change code", text)
    for p in ("Must", "Should", "Could", "Won't"):
        assert p in text
    assert "ID | Item | Location | Impact | Effort | Evidence | Priority" in text


def test_tech_debt_evidence_bullet_never_allows_tool_result_alone():
    lines = _text("tech-debt").splitlines()
    start = next(i for i, line in enumerate(lines) if line.startswith("- **Evidence.**"))
    bullet = [lines[start]]
    for line in lines[start + 1:]:
        if not line.startswith("  "):
            break
        bullet.append(line)
    text = " ".join(bullet)
    assert "paired" in text
    assert ", a tool result, or" not in text


def test_tech_debt_unsized_item_goes_to_open_questions_and_tool_needs_ref():
    text = _text("tech-debt")
    assert re.search(r"do not enter the item in the register", text)
    assert "arch.categorical" in text and "`open-questions`" in text
    assert "pair it with a `path:LINE` or `S-NNN`" in text
    assert "(composer audit)" in text


def test_as_is_systems_see_sys_and_unknown_not_assumption():
    text = _text("as-is-architecture")
    assert "see SYS-NNN" in text
    assert "never tagged `ASSUMPTION`" in text
    tpl = (PLUGIN / "templates" / "architecture" / "as-is-architecture.md").read_text(encoding="utf-8")
    assert "| see SYS-NNN |" in tpl


def _flat(name: str) -> str:
    return re.sub(r"\s+", " ", _text(name))


def test_tech_debt_size_is_a_proposal_and_empty_register_is_header_only():
    text = _flat("tech-debt")
    assert "A size is a relative proposal that you derive from the consequence or the scope the evidence states" in text
    assert "Only when the evidence states no consequence and no scope at all" in text
    assert "the register is the table header only" in text
    assert "never guess a size" not in text


def test_interface_spec_no_success_code_is_default_no_data():
    text = _flat("interface-spec")
    assert "write a `default:` response with `description: no data` and add an open question" in text
    assert "Never invent `200`" in text


# --- diagram sections (stage 4): the host skills draw their own diagrams -----------------------------------

ARCH_HOSTS = {  # skill -> (its new tables, the generated files named in Result:)
    "as-is-architecture": (("data-flows", "boundaries"), ("`as-is.business.mmd|drawio`", "`as-is.tech.mmd|drawio`")),
    "solution-concept": (("actors", "relations"), ("`<slug>.business.mmd|drawio`", "`<slug>.tech.mmd|drawio`")),
    "interface-spec": (("participants", "flow"), ("`<slug>.business.mmd|drawio`", "`<slug>.tech.mmd|drawio`")),
}


@pytest.mark.parametrize("name", sorted(ARCH_HOSTS))
def test_host_skill_says_its_check_draws_the_diagram(name):
    tables, generated = ARCH_HOSTS[name]
    flat = _flat(name)
    result = flat[flat.index("Result:"):flat.index("## 0.")]
    for item in generated:
        assert item in result, (name, item)
    for table in tables:
        assert f"`{table}`" in flat, (name, table)
    assert "`architect_check.py` also draws" in flat
    assert "never edit the diagram by hand" in flat.lower()
    assert "`diagram.section-current`" in flat and "`diagrams.sections`" in flat


def test_interface_spec_flow_names_the_contract_operation():
    flat = _flat("interface-spec")
    assert "exactly one `provider`" in flat
    assert "`diagram.contract-operation`" in flat
    assert "`/orders/{id}`" in flat and "`/orders/123`" in flat
    assert "`/diagram:import` refuses them" in flat
    tpl = " ".join((PLUGIN / "templates" / "architecture" / "interface-spec.md").read_text(encoding="utf-8").split())
    assert "`/orders/{id}`" in tpl and "`/orders/123`" in tpl


def test_solution_concept_variant_a_keeps_a_hand_written_diagram_until_confirmed():
    flat = _flat("solution-concept")
    assert "hand-written" in flat and "kept as it is" in flat
    assert "propose `relations` and `actors` rows read from the old diagram" in flat
    assert "only after the user confirms" in flat
    assert "a source that states the relation (a document or code), otherwise `ASSUMPTION`" in flat
    assert "source of the container rows" not in flat
    assert "Never write a Mermaid block in the `diagram` section yourself" in flat


@pytest.mark.parametrize("name", ["as-is-architecture", "solution-concept"])
def test_imported_edit_row_passes_with_a_warning(name):  # final review I1
    flat = _flat(name)
    assert "A row with `Source: EDIT-NNN` passes with a warning (`arch.source`, `unverified`)" in flat
    assert "until its source is replaced" in flat and "the diagram is still drawn" in flat


def test_as_is_new_arrow_gets_a_data_flow_only_with_data():  # final review, Minor 7
    flat = _flat("as-is-architecture")
    assert "plus a `data-flows` row only when the arrow carries data or a personal value" in flat
    assert "with its `data-flows` row and" not in flat


def test_as_is_boundary_crossing_needs_a_data_flow():
    flat = _flat("as-is-architecture")
    assert "`diagram.boundary-crossing`" in flat
    assert "`Integration | Data | Personal | Source`" in flat and "`Id | Name | Members | Source`" in flat
    for check in ("`diagram.integration-endpoints`", "`diagram.data-flow`", "`diagram.boundary-member`"):
        assert check in flat, check


@pytest.mark.parametrize("name", sorted(ARCH_HOSTS))
def test_host_eval_card_does_not_promise_an_unchanged_table(name):
    card = " ".join((PLUGIN / "evals" / name / "card.md").read_text(encoding="utf-8").split())
    assert "table unchanged" not in card
    assert "shown as printed" in card and "`diagram.section-current`" in card
