"""The request for proposal: template, reading one round and the code of the form. All names and numbers are made up."""
import importlib.util
import re
from pathlib import Path

import pytest

from zavisha_core.i18n import EN_TERMS, lint_i18n, text
from zavisha_core.paths import DEFAULT_I18N_DIR
from zavisha_core.results import CheckResult, CheckStatus
from zavisha_core.rfp_spec import (RFP_TYPE, Request, form_code, is_request_path, load_request, request_files)

REPO = Path(__file__).resolve().parents[1]
TEMPLATE = REPO / "plugins" / "estimate" / "templates" / "rfp" / "rfp.md"

SECTIONS = ["context", "background", "scope", "parts", "requirements", "our-side", "terms", "criteria",
            "work-mapping", "confidential", "changes", "open-questions"]

CONTEXT = {"Subject": "Example portal", "Round": "1", "Currency": "PLN", "Amounts": "net", "Answer by": "2027-02-01",
           "Valid for days": "60", "Running years": "4", "Estimate": "portal r2"}

FILLED_ROWS = {
    "parts": ["| PART-001 | Ordering | Screens and rules of orders | one-off | first | REQ-001, NFR-001 |",
              "| PART-002 | Care | Help after the start | yearly | later |  |"],
    "requirements": ["| REQ-001 | A buyer places an order | must |  |",
                     "| NFR-001 | Pages load fast | should | under 2 seconds |"],
    "our-side": ["| training | our side | Our team trains people |", "| security | not needed | Outside this order |",
                 "| business-time | PART-001 | |"],
    "terms": ["| TQ-001 | What warranty do you give? | 12 months |", "| TQ-002 | How do you bill? | |"],
    "criteria": ["| CRIT-001 | Price | 60 | yes |", "| CRIT-002 | Way of working | 40 | no |"],
    "work-mapping": ["| PART-001 | WI-001, WI-002 | COST-001 |", "| PART-002 | none | none |"],
    "confidential": ["| Example Alfa | name | replace | a supplier |"],
    "changes": ["| added | PART-002 |"],
    "open-questions": ["| Q-001 | Who owns the hosting? | TBD | open |"],
}


def fill(template: str = "") -> str:
    """The template with every placeholder row replaced by the rows above."""
    content = template or TEMPLATE.read_text(encoding="utf-8")
    for field, value in CONTEXT.items():
        content, count = re.subn(rf"^\| {re.escape(field)} \|[^|\n]*\|$", f"| {field} | {value} |", content, flags=re.M)
        assert count == 1, field
    lines, section, done = [], None, set()
    for line in content.split("\n"):
        marker = re.search(r"section: ([a-z-]+)", line)
        if marker:
            section = marker.group(1)
        if section in FILLED_ROWS and line.startswith("|") and ("<" in line or "-NNN" in line):
            if section not in done:
                lines += FILLED_ROWS[section]
                done.add(section)
            continue
        lines.append(line)
    assert done == set(FILLED_ROWS)
    return "\n".join(lines)


def write(root: Path, content: str, slug: str = "portal", round_number: int = 1) -> Path:
    path = root / "knowledge" / "rfps" / slug / f"rfp-r{round_number}.md"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(content.encode("utf-8"))
    return path


def loaded(path: Path) -> Request:
    request = load_request(path)
    assert isinstance(request, Request), request
    return request


# RFP-AC-19
def test_template_has_the_twelve_sections_in_order():
    content = TEMPLATE.read_text(encoding="utf-8")
    assert re.findall(r"<!--\s*section:\s*([a-z-]+)", content) == SECTIONS
    assert "\u2014" not in content
    assert RFP_TYPE.sections == tuple(s for s in SECTIONS if s != "changes")
    assert RFP_TYPE.path_pattern == "rfps/{slug}/rfp-r{round}.md"


# RFP-AC-19
def test_empty_template_loads_with_no_rows(tmp_path):
    request = loaded(write(tmp_path, TEMPLATE.read_text(encoding="utf-8")))
    assert not (request.parts or request.requirements or request.sides or request.terms or request.criteria
                or request.mapped or request.names)


# RFP-AC-19
def test_template_loads_after_filling(tmp_path):
    request = loaded(write(tmp_path, fill()))
    assert request.context == CONTEXT
    assert (request.round, request.currency, request.amounts, request.running_years) == (1, "PLN", "net", 4)
    assert request.estimate == ("portal", 2)
    part = request.parts[0]
    assert (part.id, part.name, part.includes) == ("PART-001", "Ordering", "Screens and rules of orders")
    assert (part.payment, part.release, part.covers) == ("one-off", "first", ("REQ-001", "NFR-001"))
    assert request.parts[1].covers == ()
    requirement = request.requirements[1]
    assert (requirement.id, requirement.priority, requirement.measure) == ("NFR-001", "should", "under 2 seconds")
    assert [(s.subject, s.where) for s in request.sides] == [
        ("training", "our side"), ("security", "not needed"), ("business-time", "PART-001")]
    assert [(t.id, t.condition) for t in request.terms] == [("TQ-001", "12 months"), ("TQ-002", "")]
    assert [(c.id, c.weight, c.shown) for c in request.criteria] == [("CRIT-001", 60, True), ("CRIT-002", 40, False)]
    assert [(m.part, m.items, m.costs) for m in request.mapped] == [
        ("PART-001", ("WI-001", "WI-002"), ("COST-001",)), ("PART-002", (), ())]
    assert [(t.term, t.kind, t.decision, t.replace_with) for t in request.names] == [
        ("Example Alfa", "name", "replace", "a supplier")]
    assert all(row.line > 0 for row in (part, requirement, request.sides[0], request.terms[0], request.criteria[0],
                                        request.mapped[0]))


def test_empty_weight_and_no_estimate(tmp_path):
    content = fill().replace("| Price | 60 | yes |", "| Price |  | yes |").replace("| portal r2 |", "| none |")
    request = loaded(write(tmp_path, content))
    assert request.criteria[0].weight is None
    assert request.estimate is None


# RFP-AC-19
@pytest.mark.parametrize("old,new", [("| Price | 60 | yes |", "| Price | 30% | yes |"),
                                     ("| Price | 60 | yes |", "| Price | 2.5 | yes |"),
                                     ("| Price | 60 | yes |", "| Price | 60 | maybe |")])
def test_broken_weight_names_the_line(tmp_path, old, new):
    content = fill().replace(old, new)
    path = write(tmp_path, content)
    line = next(n for n, row in enumerate(content.split("\n"), 1) if new in row)
    result = load_request(path)
    assert isinstance(result, CheckResult)
    assert result.status is CheckStatus.ERROR
    assert result.location == f"{path}:{line}"


def test_missing_column_and_wrong_type_give_a_result(tmp_path):
    missing = load_request(write(tmp_path, fill().replace("| Subject | Where | Reason |", "| Subject | Where |")))
    assert isinstance(missing, CheckResult) and "Reason" in missing.message
    other = load_request(write(tmp_path, fill().replace("artifact: rfp", "artifact: estimate"), "other"))
    assert isinstance(other, CheckResult)
    assert isinstance(load_request(tmp_path / "nothing.md"), CheckResult)


def test_request_files_by_round(tmp_path):
    for number in (10, 2, 1):
        write(tmp_path, fill(), round_number=number)
    (tmp_path / "knowledge" / "rfps" / "portal" / "notes.md").write_text("x", encoding="utf-8")
    found = request_files(tmp_path, "portal")
    assert list(found) == [1, 2, 10]
    assert found[10].name == "rfp-r10.md"
    assert request_files(tmp_path, "missing") == {}


def test_is_request_path():
    assert is_request_path(Path("x/knowledge/rfps/portal/rfp-r1.md"))
    assert not is_request_path(Path("x/knowledge/estimates/portal/estimate-r1.md"))
    assert not is_request_path(Path("x/knowledge/rfps/rfp-r1.md"))


FIXED_FIELDS = {
    "currency": ("| Currency | PLN |", "| Currency | EUR |"),
    "amounts": ("| Amounts | net |", "| Amounts | gross |"),
    "running years": ("| Running years | 4 |", "| Running years | 5 |"),
    "part name": ("| PART-001 | Ordering |", "| PART-001 | Orders |"),
    "part covers": ("REQ-001, NFR-001 |", "REQ-001 |"),
    "requirement": ("A buyer places an order", "A buyer places two orders"),
    "term": ("| 12 months |", "| 24 months |"),
}


# RFP-AC-19
@pytest.mark.parametrize("name", ["round", *FIXED_FIELDS])
def test_code_changes_with_each_fixed_field(tmp_path, name):
    first = form_code(loaded(write(tmp_path, fill())))
    if name == "round":
        second = form_code(loaded(write(tmp_path, fill(), round_number=2)))
    else:
        old, new = FIXED_FIELDS[name]
        content = fill()
        assert old in content
        second = form_code(loaded(write(tmp_path, content.replace(old, new, 1), "changed")))
    assert re.fullmatch(r"[0-9a-f]{12}", first)
    assert first != second


# RFP-AC-19
def test_code_does_not_depend_on_slug_or_names(tmp_path):
    first = form_code(loaded(write(tmp_path, fill())))
    content = (fill().replace("| Example Alfa | name |", "| Example Beta | name |")
               .replace("| portal r2 |", "| other r7 |").replace("Example portal", "Example shop")
               .replace("| Price | 60 |", "| Price | 50 |"))
    assert form_code(loaded(write(tmp_path, content, "another-name"))) == first


def _check_all():
    spec = importlib.util.spec_from_file_location("check_all", REPO / "scripts" / "check_all.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_i18n_lint_passes_with_the_request_template():
    check_all = _check_all()
    assert TEMPLATE.parent in check_all.I18N_TEMPLATE_DIRS
    results = lint_i18n(check_all.I18N_TEMPLATE_DIRS, DEFAULT_I18N_DIR)
    assert [r for r in results if r.status is CheckStatus.FAILED] == []


PLACEHOLDERS = re.compile(r"\{[a-z_]+\}")


def test_every_request_string_has_polish_with_the_same_placeholders():
    keys = [k for k in EN_TERMS if k.startswith("rfp.")]
    assert len(keys) > 100
    for key in keys:
        english, polish = EN_TERMS[key], text(key, "pl")
        assert polish.strip() and "\u2014" not in polish + english, key
        assert sorted(PLACEHOLDERS.findall(english)) == sorted(PLACEHOLDERS.findall(polish)), key
