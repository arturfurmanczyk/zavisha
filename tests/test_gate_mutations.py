from pathlib import Path

from zavisha_core.eval import gate_mutations as gm
from zavisha_core.results import CheckStatus

TEMPLATES = Path(__file__).resolve().parents[1] / "plugins" / "analyst" / "templates"


def test_reference_project_has_no_failure(tmp_path):
    paths = gm.build_reference(tmp_path, TEMPLATES)
    results = gm._check(paths, tmp_path)
    assert not [r for r in results if r.status is CheckStatus.FAILED], results
    # The one honest unknown (NFR-002, no data with an open question) is reported, not failed.
    assert [r.status for r in results if r.check_id == "analysis.nodata-question"] == [CheckStatus.UNVERIFIED]


def test_every_mutation_applies_and_known_classes_are_caught():
    clean_alarms, outcomes = gm.run(TEMPLATES)
    assert len(outcomes) == len(gm.MUTATIONS)
    caught = {o.mutation.id: o.caught_by for o in outcomes}
    assert "analysis.nfr-measurable" in caught["M10"]
    assert "analysis.nfr-measurable" in caught["M11"]
    assert "analysis.nodata-question" in caught["M12"]
    assert "analysis.nfr-applies" in caught["M13"]
    assert "analysis.nfr-verification" in caught["M14"]
    assert "analysis.nfr-category" in caught["M15"]
    assert all(r.status is not CheckStatus.FAILED for r in clean_alarms)


def test_report_lists_every_mutation():
    clean_alarms, outcomes = gm.run(TEMPLATES)
    text = gm.report(clean_alarms, outcomes)
    for m in gm.MUTATIONS:
        assert f"| {m.id} |" in text
    assert text.startswith("Detected: ")
