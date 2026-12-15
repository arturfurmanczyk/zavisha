import re
from datetime import date
from pathlib import Path

import pytest

from zavisha_core.architecture_checks import check_arch_artifact
from zavisha_core.architecture_spec import ARCH_ARTIFACTS, create_arch_artifact
from zavisha_core.artifact import parse_artifact
from zavisha_core.results import CheckStatus

REPO = Path(__file__).resolve().parents[1]
TEMPLATES = REPO / "plugins" / "architect" / "templates" / "architecture"
NOW = date(2026, 3, 1)
SLUG_TYPES = ("solution-concept", "adr", "interface-spec", "impact-analysis")


def _make(tmp_path, type_name):
    kw = {"slug": "sample"} if type_name in SLUG_TYPES else {}
    path, _ = create_arch_artifact(tmp_path, type_name, TEMPLATES, NOW, **kw)
    return path


def _sub(path, pattern, replacement, flags=re.M):
    text = path.read_text(encoding="utf-8")
    new, n = re.subn(pattern, lambda m: replacement, text, count=1, flags=flags)
    assert n == 1, pattern
    path.write_text(new, encoding="utf-8")


def _run(tmp_path, path, lang="en"):
    art = parse_artifact(path)
    return check_arch_artifact(art, tmp_path, lang)


def _st(results, check_id):
    return [r.status for r in results if r.check_id == check_id]


def _failed(results, check_id):
    return CheckStatus.FAILED in _st(results, check_id)


def _passed_only(results, check_id):
    s = _st(results, check_id)
    return bool(s) and set(s) == {CheckStatus.PASSED}


def _defs(tmp_path, *rows):
    d = tmp_path / "knowledge" / "defs.md"
    d.write_text("---\nlayer: architecture\n---\n\n<!-- section: systems -->\n| ID | Name |\n|----|------|\n"
                 + "\n".join(rows) + "\n", encoding="utf-8")


def _file(tmp_path, rel, lines=5):
    p = tmp_path / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text("\n".join(f"l{i}" for i in range(lines)) + "\n", encoding="utf-8")
    return p


# --- every template -------------------------------------------------------------------------------

@pytest.mark.parametrize("name", sorted(ARCH_ARTIFACTS))
def test_fresh_template_only_placeholder_failures(tmp_path, name):
    path = _make(tmp_path, name)
    results = _run(tmp_path, path)
    assert not [r for r in results if r.status is CheckStatus.ERROR]
    allowed = {"arch.source", "arch.adr-options"}  # bare ASSUMPTION rows; an ADR template has one option
    assert {r.check_id for r in results if r.status is CheckStatus.FAILED} <= allowed
    assert _passed_only(results, "arch.sections")


def test_unknown_type_yields_nothing(tmp_path):
    path = _make(tmp_path, "adr")
    _sub(path, r"^artifact: adr$", "artifact: other")
    assert _run(tmp_path, path) == []


# --- arch.sections --------------------------------------------------------------------------------

def test_sections_failed_and_passed(tmp_path):
    path = _make(tmp_path, "tech-debt")
    assert _passed_only(_run(tmp_path, path), "arch.sections")
    _sub(path, r"<!-- section: register -->", "")
    assert _failed(_run(tmp_path, path), "arch.sections")


# --- arch.source ----------------------------------------------------------------------------------

def _debt(tmp_path, evidence):
    path = _make(tmp_path, "tech-debt")
    _sub(path, r"^\| TD-(?:NNN|001) .*$", f"| TD-001 | thing | src/ | M | M | {evidence} | should |")
    return path


@pytest.mark.parametrize("evidence", ["S-001 p.2", "INT-003", "ADR-001", "ASSUMPTION A-004", "ASSUMPTION (A-004)",
                                      "src/app.py:2", "src/"])
def test_source_formats_pass(tmp_path, evidence):
    _file(tmp_path, "src/app.py")
    path = _debt(tmp_path, evidence)
    _defs(tmp_path, "| ADR-001 | x |")
    assert _passed_only(_run(tmp_path, path), "arch.source")


@pytest.mark.parametrize("evidence", ["", "ASSUMPTION", "someone said so", "see the wiki"])
def test_source_failed(tmp_path, evidence):
    path = _debt(tmp_path, evidence)
    assert _failed(_run(tmp_path, path), "arch.source")


def test_example_rows_ignored(tmp_path):
    path = _make(tmp_path, "tech-debt")
    _sub(path, r"^\| TD-(?:NNN|001) .*$", "| TD-001 | Example: legacy cron | src/ | XL | M | nothing | whenever |")
    results = _run(tmp_path, path)
    assert not [r for r in results if r.status is CheckStatus.FAILED]
    assert _passed_only(results, "arch.source") and _passed_only(results, "arch.categorical")


def test_empty_register_is_header_only_and_passes(tmp_path):
    """tech-debt SKILL.md: an empty register is the header only, no placeholder row."""
    path = _make(tmp_path, "tech-debt")
    _sub(path, r"^\| TD-(?:NNN|001) .*\n", "")
    _sub(path, r"^\| Q-NNN .*$", "| Q-001 | Which consequence does the empty catch have? | TBD | open |")
    text = path.read_text(encoding="utf-8")
    assert "| TD-" not in text
    results = _run(tmp_path, path)
    assert not [r for r in results if r.status in (CheckStatus.FAILED, CheckStatus.ERROR)], results
    sep = "|----|------|----------|--------|--------|----------|----------|"
    _sub(path, "^" + re.escape(sep) + "$", sep + "\n| (no rows) |  |  |  |  |  |  |")
    assert _failed(_run(tmp_path, path), "arch.categorical")


# --- arch.ref-defined -----------------------------------------------------------------------------

def _impact(tmp_path, system):
    path = _make(tmp_path, "impact-analysis")
    _sub(path, r"^\| IMP-NNN .*$", f"| IMP-001 | {system} | slower | change | ASSUMPTION A-001 |")
    return path


def test_ref_defined_passed(tmp_path):
    path = _impact(tmp_path, "SYS-001")
    _defs(tmp_path, "| SYS-001 | shop |")
    assert _passed_only(_run(tmp_path, path), "arch.ref-defined")


def test_ref_defined_failed(tmp_path):
    path = _impact(tmp_path, "SYS-009")
    _defs(tmp_path, "| SYS-001 | shop |")
    results = _run(tmp_path, path)
    assert _failed(results, "arch.ref-defined")
    assert any("SYS-009" in r.message for r in results if r.check_id == "arch.ref-defined")


# --- arch.diagram ---------------------------------------------------------------------------------

def _concept(tmp_path, diagram_body, blocks=1):
    path = _make(tmp_path, "solution-concept")
    _sub(path, r"^\| CNT-NNN .*$", "| CNT-001 | web | php | serves | SYS-001 | ASSUMPTION A-001 |\n"
                                    "| CNT-002 | db | mysql | stores | SYS-001 | ASSUMPTION A-001 |")
    block = f"```mermaid\n{diagram_body}\n```"  # a hand-written section (the template's is generated)
    _sub(path, r"<!-- section: diagram -->.*?(?=<!-- section:)",
         "<!-- section: diagram -->\n## Diagram\n\n" + "\n\n".join([block] * blocks) + "\n\n", flags=re.S)
    _defs(tmp_path, "| SYS-001 | shop |")
    return path


def test_diagram_passed(tmp_path):
    path = _concept(tmp_path, "flowchart LR\n  CNT-001 --> CNT-002")
    assert _passed_only(_run(tmp_path, path), "arch.diagram")


def test_diagram_missing_container_failed(tmp_path):
    path = _concept(tmp_path, "flowchart LR\n  CNT-001 --> X")
    results = _run(tmp_path, path)
    assert _failed(results, "arch.diagram")
    assert any("CNT-002" in r.message for r in results if r.check_id == "arch.diagram")


def test_diagram_two_blocks_failed(tmp_path):
    path = _concept(tmp_path, "flowchart LR\n  CNT-001 --> CNT-002", blocks=2)
    assert _failed(_run(tmp_path, path), "arch.diagram")


# --- arch.adr-options -----------------------------------------------------------------------------

def _adr(tmp_path, rows, decision="Not decided yet.", status="proposed"):
    path = _make(tmp_path, "adr")
    _sub(path, r"^\| <option> .*$", "\n".join(rows))
    _sub(path, r"^<decision>$", decision)
    _sub(path, r"^decision_status: .*$", f"decision_status: {status}")
    return path


TWO = ["| Queue | async | decoupled | harder to debug | ASSUMPTION A-001 |",
       "| Cron | polling | cheap | latency | ASSUMPTION A-001 |"]


def test_adr_two_options_passed(tmp_path):
    path = _adr(tmp_path, TWO)
    assert _passed_only(_run(tmp_path, path), "arch.adr-options")


def test_adr_accepted_with_named_variant_passed(tmp_path):
    path = _adr(tmp_path, TWO, decision="Chosen by the architect: Queue.", status="accepted")
    assert _passed_only(_run(tmp_path, path), "arch.adr-options")


def test_adr_one_option_failed(tmp_path):
    path = _adr(tmp_path, TWO[:1])
    assert _failed(_run(tmp_path, path), "arch.adr-options")


def test_adr_empty_cons_failed(tmp_path):
    path = _adr(tmp_path, [TWO[0], "| Cron | polling | cheap |  | ASSUMPTION A-001 |"])
    assert _failed(_run(tmp_path, path), "arch.adr-options")


def test_adr_accepted_without_variant_failed(tmp_path):
    path = _adr(tmp_path, TWO, decision="We will think about it.", status="accepted")
    assert _failed(_run(tmp_path, path), "arch.adr-options")


def test_adr_two_variants_named_failed(tmp_path):
    path = _adr(tmp_path, TWO, decision="Queue or Cron.", status="proposed")
    assert _failed(_run(tmp_path, path), "arch.adr-options")


def test_adr_bad_decision_status_failed(tmp_path):
    path = _adr(tmp_path, TWO, status="maybe")
    assert _failed(_run(tmp_path, path), "arch.adr-options")


# --- arch.contract --------------------------------------------------------------------------------

GOOD_YAML = """openapi: 3.0.3
info:
  title: Orders
  version: 0.1.0
paths:
  /orders:
    get:
      responses:
        '200':
          description: ok
"""


def _contract(tmp_path, yaml_text):
    path = _make(tmp_path, "interface-spec")
    _sub(path, r"```yaml\n.*?```", f"```yaml\n{yaml_text}```", flags=re.S)
    return path


def test_contract_passed(tmp_path):
    assert _passed_only(_run(tmp_path, _contract(tmp_path, GOOD_YAML)), "arch.contract")


def test_contract_default_response_without_success_code_passes(tmp_path):
    """interface-spec SKILL.md: no success code in the code -> `default:` with "no data", never an invented 200."""
    y = GOOD_YAML.replace("        '200':\n          description: ok\n", "        default:\n          description: no data\n")
    assert "'200'" not in y and "default:" in y
    assert _passed_only(_run(tmp_path, _contract(tmp_path, y)), "arch.contract")


def test_contract_asyncapi_passed(tmp_path):
    y = "asyncapi: 2.6.0\ninfo:\n  title: t\n  version: 1.0.0\nchannels: {}\n"
    assert _passed_only(_run(tmp_path, _contract(tmp_path, y)), "arch.contract")


@pytest.mark.parametrize("yaml_text", [
    "openapi: [unclosed\n",
    "openapi: 2.0\ninfo: {}\n",
    "info:\n  title: no version key\n",
    "asyncapi: 1.2.0\n",
    GOOD_YAML.replace("      responses:\n        '200':\n          description: ok\n", "      summary: none\n"),
    GOOD_YAML + "x-example:\n  api_key: abcdef123456\n",
    GOOD_YAML + "x-example:\n  password = hunter2hunter2\n",
])
def test_contract_failed(tmp_path, yaml_text):
    assert _failed(_run(tmp_path, _contract(tmp_path, yaml_text)), "arch.contract")


def test_contract_no_block_failed(tmp_path):
    path = _make(tmp_path, "interface-spec")
    _sub(path, r"```yaml\n.*?```", "none", flags=re.S)
    assert _failed(_run(tmp_path, path), "arch.contract")


def test_contract_short_secret_like_value_ok(tmp_path):
    assert _passed_only(_run(tmp_path, _contract(tmp_path, GOOD_YAML + "x:\n  token: string\n")), "arch.contract")


# --- arch.code-ref --------------------------------------------------------------------------------

def test_code_ref_passed(tmp_path):
    _file(tmp_path, "src/app.py", lines=5)
    path = _debt(tmp_path, "src/app.py:5")
    assert _passed_only(_run(tmp_path, path), "arch.code-ref")


def test_missing_file_fails(tmp_path):
    path = _debt(tmp_path, "src/nope.py:1")
    assert _failed(_run(tmp_path, path), "arch.code-ref")


def test_line_out_of_range_fails(tmp_path):
    _file(tmp_path, "src/app.py", lines=5)
    for ref in ("src/app.py:6", "src/app.py:0"):
        assert _failed(_run(tmp_path, _debt(tmp_path, ref)), "arch.code-ref"), ref


def test_missing_dir_fails(tmp_path):
    assert _failed(_run(tmp_path, _debt(tmp_path, "src/nowhere/")), "arch.code-ref")


def test_secret_file_ref_fails(tmp_path):
    secret = _file(tmp_path, "app/etc/env.php", lines=10)
    results = _run(tmp_path, _debt(tmp_path, "app/etc/env.php:3"))
    assert _failed(results, "arch.code-ref")
    assert any("secret" in r.message for r in results if r.check_id == "arch.code-ref")
    assert secret.exists()


def test_secret_ref_not_opened(tmp_path, monkeypatch):
    _file(tmp_path, "auth.json", lines=3)
    opened = []
    real = Path.read_bytes
    monkeypatch.setattr(Path, "read_bytes", lambda self: opened.append(self.name) or real(self))
    real_open = Path.open
    monkeypatch.setattr(Path, "open", lambda self, *a, **k: opened.append(self.name) or real_open(self, *a, **k))
    assert _failed(_run(tmp_path, _debt(tmp_path, "auth.json:1")), "arch.code-ref")
    assert "auth.json" not in opened


@pytest.mark.parametrize("ref", ["../outside.py:1", "/etc/passwd:1", "C:/Windows/win.ini:1", "src/../../x.py:1"])
def test_ref_escaping_root_fails(tmp_path, ref):
    (tmp_path.parent / "outside.py").write_text("x\n", encoding="utf-8")
    results = _run(tmp_path, _debt(tmp_path, ref))
    assert _failed(results, "arch.code-ref")


@pytest.mark.parametrize("ref", ["raw/notes.md:1", "RAW/notes.md:1", "raw/"])
def test_raw_folder_ref_fails_and_is_not_read(tmp_path, monkeypatch, ref):
    _file(tmp_path, "raw/notes.md", lines=3)
    opened = []
    real_open = Path.open
    monkeypatch.setattr(Path, "open", lambda self, *a, **k: opened.append(self.name) or real_open(self, *a, **k))
    real_bytes = Path.read_bytes
    monkeypatch.setattr(Path, "read_bytes", lambda self: opened.append(self.name) or real_bytes(self))
    results = _run(tmp_path, _debt(tmp_path, ref))
    assert _failed(results, "arch.code-ref")
    assert any("raw folder" in r.message for r in results if r.check_id == "arch.code-ref")
    assert "notes.md" not in opened


def test_code_ref_over_the_size_cap_is_unverified(tmp_path, monkeypatch):
    from zavisha_core import architecture_checks

    _file(tmp_path, "src/big.py", lines=50)
    monkeypatch.setattr(architecture_checks, "MAX_CODE_REF_BYTES", 20)
    results = _run(tmp_path, _debt(tmp_path, "src/big.py:3"))
    assert CheckStatus.UNVERIFIED in _st(results, "arch.code-ref")
    assert not _failed(results, "arch.code-ref")
    monkeypatch.setattr(architecture_checks, "MAX_CODE_REF_BYTES", 2 * 1024 * 1024)
    assert _passed_only(_run(tmp_path, _debt(tmp_path, "src/big.py:3")), "arch.code-ref")


# --- arch.categorical -----------------------------------------------------------------------------

def _debt_row(tmp_path, impact="M", effort="M", priority="should", evidence="ASSUMPTION A-001"):
    path = _make(tmp_path, "tech-debt")
    _sub(path, r"^\| TD-(?:NNN|001) .*$", f"| TD-001 | thing | src/ | {impact} | {effort} | {evidence} | {priority} |")
    return path


def test_categorical_passed(tmp_path):
    assert _passed_only(_run(tmp_path, _debt_row(tmp_path, "S", "L", "Won't")), "arch.categorical")


@pytest.mark.parametrize("kw", [{"impact": "XL"}, {"effort": "medium"}, {"priority": "later"}, {"evidence": ""}])
def test_categorical_failed(tmp_path, kw):
    assert _failed(_run(tmp_path, _debt_row(tmp_path, **kw)), "arch.categorical")


# --- forbidden terms ------------------------------------------------------------------------------

def test_forbidden_term_failed_and_passed(tmp_path):
    path = _make(tmp_path, "tech-debt")
    _sub(path, r"^\| TD-(?:NNN|001) .*$", "| TD-001 | fast code | src/ | M | M | ASSUMPTION A-001 | should |")
    assert _failed(_run(tmp_path, path), "b1.forbidden-term")
    path = _debt_row(tmp_path)
    assert _passed_only(_run(tmp_path, path), "b1.forbidden-term")


# --- review fixes ---------------------------------------------------------------------------------

@pytest.mark.parametrize("name", sorted(ARCH_ARTIFACTS))
def test_fresh_template_has_no_source_failure(tmp_path, name):
    results = _run(tmp_path, _make(tmp_path, name))
    assert not _failed(results, "arch.source")


def test_fresh_adr_says_no_options_drafted(tmp_path):
    results = _run(tmp_path, _make(tmp_path, "adr"))
    assert any("no options drafted yet" in r.message for r in results if r.check_id == "arch.adr-options")


@pytest.mark.parametrize("line", [
    '"api_key": "sk-live-abcdefgh12345"',
    "token: $2y$10$abcdefghijkl",
    "password: {abcdefghijkl}",
    "secret = 'abcdefgh1234'",
])
def test_contract_secret_variants_fail(tmp_path, line):
    assert _failed(_run(tmp_path, _contract(tmp_path, GOOD_YAML + f"x-example:\n  {line}\n")), "arch.contract")


@pytest.mark.parametrize("line", ["token: ${API_KEY_VALUE}", "token: \"{{token_value}}\"", "api_key: $API_KEY_VALUE",
                                  "password: <your-password>", '"token": "${TOKEN_VALUE}"'])
def test_contract_variable_refs_exempt(tmp_path, line):
    assert _passed_only(_run(tmp_path, _contract(tmp_path, GOOD_YAML + f"x-example:\n  {line}\n")), "arch.contract")


def test_symlink_to_secret_fails_without_reading(tmp_path, monkeypatch):
    secret = _file(tmp_path, "config/.env", lines=4)
    link = tmp_path / "src" / "settings.txt"
    link.parent.mkdir(parents=True)
    try:
        link.symlink_to(secret)
    except (OSError, NotImplementedError):
        pytest.skip("symlinks not available")
    opened = []
    real = Path.read_bytes
    monkeypatch.setattr(Path, "read_bytes", lambda self: opened.append(self.name) or real(self))
    results = _run(tmp_path, _debt(tmp_path, "src/settings.txt:1"))
    assert _failed(results, "arch.code-ref")
    assert ".env" not in opened


def test_impact_interface_row_uses_imp_id_and_passes_id_unique(tmp_path):
    from zavisha_core.knowledge_checks import lint_knowledge
    (tmp_path / "knowledge").mkdir(exist_ok=True)
    asis = tmp_path / "knowledge" / "defs.md"
    asis.write_text("---\nlayer: architecture\n---\n\n<!-- section: integrations -->\n"
                    "| ID | Integration | From | To | Protocol | Source |\n|----|----|----|----|----|----|\n"
                    "| IF-001 | Orders feed | SYS-001 | SYS-001 | events | S-001 |\n", encoding="utf-8")
    path = _impact(tmp_path, "SYS-001")
    _sub(path, r"^\| IMP-NNN \| IF-NNN .*$", "| IMP-002 | IF-001 Orders feed | payload changes | ASSUMPTION A-001 |")
    ids = [r for r in lint_knowledge(tmp_path, NOW) if r.check_id == "knowledge.id-unique"]
    assert ids and all(r.status is CheckStatus.PASSED for r in ids)
    assert _passed_only(_run(tmp_path, path), "arch.ref-defined")
