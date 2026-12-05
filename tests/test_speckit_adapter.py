"""Spec Kit-specific behaviour not covered by the engine-neutral contract tests."""
import shutil
from pathlib import Path

import pytest

from zavisha_core.adapters.speckit import PINNED_VERSION, SpecKitEngine
from zavisha_core.results import CheckStatus
from zavisha_core.spec_engine import get_engine

FIXTURE = Path(__file__).resolve().parent / "fixtures" / "speckit-project"
CHANGE = "001-task-reminders"
SPEC_REL = f"specs/{CHANGE}/spec.md"


def _project(tmp_path: Path, spec_text: str | None = None) -> Path:
    root = tmp_path / "project"
    shutil.copytree(FIXTURE, root)
    if spec_text is not None:
        (root / SPEC_REL).write_text(spec_text, encoding="utf-8")
    return root


def _spec(story_heading: str = "### User Story 1 - Remind (Priority: P1)", item_ref: str = " (FR-001)",
          fr_lines: str = "- **FR-001**: System MUST send one reminder.", extra: str = "") -> str:
    return f"""# Feature Specification: Reminders

## User Scenarios & Testing *(mandatory)*

{story_heading}

**Acceptance Scenarios**:

1. **Given** a task is due soon, **When** the job runs, **Then** one reminder is sent{item_ref}

## Requirements *(mandatory)*

### Functional Requirements

{fr_lines}
{extra}"""


def _results(root: Path):
    return {(r.check_id, r.status): r for r in SpecKitEngine().validate(root, CHANGE)}


def test_satisfies_protocol_and_pin():
    engine = get_engine("speckit")
    assert isinstance(engine, SpecKitEngine) and engine.name == "speckit"
    assert engine.pinned_version == PINNED_VERSION == "v1.4.8"


def test_fixture_requirements_and_main_specs():
    engine = SpecKitEngine()
    reqs = engine.requirements(FIXTURE, CHANGE)
    assert [(r.name, r.slug, r.normative, len(r.scenarios)) for r in reqs] == [
        ("FR-001", "fr-001", True, 1), ("FR-002", "fr-002", True, 1)]
    assert engine.requirements(FIXTURE, None) == reqs      # no separate main specs


def test_status_file_is_spec_md():
    assert SpecKitEngine().status_file(FIXTURE, CHANGE) == FIXTURE / "specs" / CHANGE / "spec.md"


def test_validate_skips_engine_validator():
    engine_check = _results(FIXTURE)[("spec.engine-validate", CheckStatus.SKIPPED)]
    assert engine_check.message == "Spec Kit has no spec validator; structural checks only"


def test_fr_without_linked_scenario_fails(tmp_path):
    root = _project(tmp_path, _spec(extra="- **FR-003**: System MUST log every reminder.\n"))
    failed = [r for r in SpecKitEngine().validate(root, CHANGE)
              if r.check_id == "spec.requirement-has-scenario" and r.status is CheckStatus.FAILED]
    assert len(failed) == 1
    assert "FR-003" in failed[0].message
    assert failed[0].location.startswith((root / SPEC_REL).as_posix())


def test_story_heading_links_fr(tmp_path):
    root = _project(tmp_path, _spec("### User Story 1 - Remind (Priority: P1) (FR-001)", item_ref=""))
    [req] = SpecKitEngine().requirements(root, CHANGE)
    assert len(req.scenarios) == 1 and req.scenarios[0].when and req.scenarios[0].then
    # heading with several FR ids links each of them
    root = _project(tmp_path / "two", _spec("### User Story 1 - Remind (Priority: P1) (FR-001, FR-002)", item_ref="",
                                            extra="- **FR-002**: System MUST log it.\n"))
    assert [len(r.scenarios) for r in SpecKitEngine().requirements(root, CHANGE)] == [1, 1]


def test_scenario_not_linked_without_reference(tmp_path):
    root = _project(tmp_path, _spec(item_ref=""))
    [req] = SpecKitEngine().requirements(root, CHANGE)
    assert req.scenarios == []


@pytest.mark.parametrize("bad", ["../x", "001-a/../../b", "001-a/..", "1-a", "001-", "001-A", "001-a..b", ""])
def test_change_id_traversal_rejected(bad):
    engine = SpecKitEngine()
    with pytest.raises(ValueError):
        engine.status_file(FIXTURE, bad)
    with pytest.raises(ValueError):
        engine.requirements(FIXTURE, bad)
    assert [r.status for r in engine.validate(FIXTURE, bad)] == [CheckStatus.ERROR]


def test_symlink_escaping_specs_is_not_listed(tmp_path):
    root = _project(tmp_path)
    outside = tmp_path / "outside"
    outside.mkdir()
    try:
        (root / "specs" / "002-evil").symlink_to(outside, target_is_directory=True)
    except OSError:
        pytest.skip("symlinks not available")
    assert SpecKitEngine().changes(root) == [CHANGE]


def test_frontmatter_status_does_not_break_parse(tmp_path):
    front = ("---\nlayer: change\nversion: 1\ndate: 2026-12-05\nowner: Ann\nreview_by: 2027-06-05\n"
             "status: draft\nai_generated: true\nsources: []\n# a yaml comment, not a heading\n---\n")
    root = _project(tmp_path, front + (FIXTURE / SPEC_REL).read_text(encoding="utf-8"))
    reqs = SpecKitEngine().requirements(root, CHANGE)
    assert [(r.name, len(r.scenarios), r.normative) for r in reqs] == [("FR-001", 1, True), ("FR-002", 1, True)]
    assert reqs[0].line == (FIXTURE / SPEC_REL).read_text(encoding="utf-8").splitlines().index(
        "- **FR-001**: System MUST send one reminder for each open task that is due within the next 24 hours.") + 1 + front.count("\n")
    assert all(r.status is CheckStatus.PASSED for r in SpecKitEngine().validate(root, CHANGE)
               if r.check_id.startswith("spec.") and r.check_id != "spec.engine-validate")


def test_fenced_example_ignored(tmp_path):
    fenced = "\n```markdown\n- **FR-009**: System MUST do nothing real.\n1. **Given** x, **When** y, **Then** z (FR-001)\n```\n"
    root = _project(tmp_path, _spec(extra=fenced))
    [req] = SpecKitEngine().requirements(root, CHANGE)
    assert req.name == "FR-001" and len(req.scenarios) == 1


def test_wrapped_requirement_text_and_non_normative(tmp_path):
    root = _project(tmp_path, _spec(fr_lines="- **FR-001**: System sends one reminder\n  and MUST NOT repeat it."))
    [req] = SpecKitEngine().requirements(root, CHANGE)
    assert req.normative
    root = _project(tmp_path / "b", _spec(fr_lines="- **FR-001**: System sends one reminder."))
    [req] = SpecKitEngine().requirements(root, CHANGE)
    assert not req.normative


def test_scenario_missing_when_fails(tmp_path):
    text = _spec().replace("**When** the job runs, ", "")
    root = _project(tmp_path, text)
    failed = [r for r in SpecKitEngine().validate(root, CHANGE)
              if r.check_id == "spec.scenario-when-then" and r.status is CheckStatus.FAILED]
    assert len(failed) == 1 and "WHEN" in failed[0].message


def test_non_utf8_spec_is_error(tmp_path):
    root = _project(tmp_path)
    (root / SPEC_REL).write_bytes(b"\xff\xfe\x00bad")
    [result] = SpecKitEngine().validate(root, CHANGE)
    assert result.check_id == "spec.read" and result.status is CheckStatus.ERROR


def test_change_without_spec_file_has_no_requirements(tmp_path):
    root = _project(tmp_path)
    (root / "specs" / "002-empty").mkdir()
    engine = SpecKitEngine()
    assert engine.changes(root) == [CHANGE, "002-empty"]
    assert engine.requirements(root, "002-empty") == []
    assert len(engine.requirements(root, None)) == 2


def test_gate_scope_uses_specs_dir():
    from zavisha_core.gates import _scope
    scope, notes = _scope(FIXTURE, "speckit")
    assert notes == []
    assert (scope.changes_rel, scope.status_name) == ("specs", "spec.md")
    assert scope.is_candidate(SPEC_REL)
    assert not scope.is_candidate("specs/001-task-reminders/plan.md")
    assert list(scope.change_dirs.values()) == [CHANGE]


def _term_hits(root: Path):
    from zavisha_core.gates import run_b1
    (root / ".zavisha").mkdir(exist_ok=True)
    (root / ".zavisha" / "config.yml").write_text("spec_engine: speckit\n", encoding="utf-8")
    return [r for r in run_b1(root, [root / SPEC_REL], None)
            if r.check_id == "b1.forbidden-term" and r.status is CheckStatus.FAILED]


def test_forbidden_term_in_non_last_fr_reported_once(tmp_path):
    text = _spec(fr_lines="- **FR-001**: System MUST send one reminder as fast as possible.\n"
                          "- **FR-002**: System MUST log it.")
    root = _project(tmp_path, text)
    hits = _term_hits(root)
    line = text.splitlines().index("- **FR-001**: System MUST send one reminder as fast as possible.") + 1
    assert [h.location for h in hits] == [f"{root.resolve() / SPEC_REL}:{line}"] or \
        [h.location.rsplit(":", 1)[1] for h in hits] == [str(line)]


def test_forbidden_term_in_linked_scenario_reported_once(tmp_path):
    text = _spec().replace("one reminder is sent", "one reminder is sent as fast as possible")
    root = _project(tmp_path, text)
    line = next(i for i, x in enumerate(text.splitlines(), 1) if "as fast as possible" in x)
    assert [h.location.rsplit(":", 1)[1] for h in _term_hits(root)] == [str(line)]


def test_forbidden_term_outside_fr_and_scenarios_not_scanned(tmp_path):
    root = _project(tmp_path, _spec(extra="\n### Key Entities\n\n- **Task**: handled as fast as possible.\n"))
    assert _term_hits(root) == []


def test_change_id_accepts_only_ascii_digits():
    from zavisha_core.adapters.speckit import CHANGE_ID_RE

    assert CHANGE_ID_RE.fullmatch("001-remind")
    assert not CHANGE_ID_RE.fullmatch("٣٣٣-remind")   # Arabic-Indic digits
