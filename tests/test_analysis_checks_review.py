import subprocess
import sys

from zavisha_core.results import CheckStatus

from test_analysis_checks import (GOOD_AC, GOOD_STORY, REPO, ROLE_ROW, _make, _run, _stakeholders, _statuses,
                                  _stories, _transcript)


def _line_of(path, prefix):
    return next(i for i, t in enumerate(path.read_text(encoding="utf-8").splitlines(), 1) if t.startswith(prefix))


def test_role_cells_with_emphasis_and_empty_role_names(tmp_path):
    _make(tmp_path, "user-stories", slug="warmup")
    domain = tmp_path / "knowledge" / "domain.md"
    domain.write_text(domain.read_text(encoding="utf-8").replace(
        ROLE_ROW, ROLE_ROW + "\n| ROLE-002 |  | nothing |", 1), encoding="utf-8")
    path = _stories(tmp_path, ["| US-001 | **Example: support agent** | x | y | must | ASSUMPTION |",
                               "| US-002 | `ROLE-001` | x | y | must | ASSUMPTION |",
                               "| US-003 |  | x | y | must | ASSUMPTION |"],
                    ["| AC-001 | US-001 US-002 US-003 | a | b | c | ASSUMPTION |"])
    failed = [r for r in _run(path, tmp_path)
              if r.check_id == "analysis.story-role" and r.status is CheckStatus.FAILED]
    assert len(failed) == 1 and failed[0].location == f"{path}:{_line_of(path, '| US-003')}"


def test_raci_header_with_emphasis(tmp_path):
    path = _stakeholders(tmp_path, ["| plan | R | A |"], header="| Activity | **STK-001** | `STK-002` |")
    assert _statuses(_run(path, tmp_path), "analysis.raci") == [CheckStatus.PASSED]


def test_quote_check_reached_through_check_artifact(tmp_path):
    path = _stories(tmp_path, [GOOD_STORY.replace("S-001#page-1", 'S-001#page-1 "no such text"')], [GOOD_AC])
    (tmp_path / "sources" / "S-001").mkdir(parents=True)
    (tmp_path / "sources" / "S-001" / "S-001.md").write_text("<!-- page: 1 -->\nsomething else\n", encoding="utf-8")
    assert CheckStatus.FAILED in _statuses(_run(path, tmp_path), "analysis.quote")


def test_transcript_without_timestamps_fails(tmp_path):
    path = _transcript(tmp_path, ["A: no stamps here"], ["| F-001 | observation | x | 00:00:05 | A |"])
    results = _run(path, tmp_path)
    assert _statuses(results, "analysis.timestamps") == [CheckStatus.FAILED]
    assert CheckStatus.FAILED in _statuses(results, "analysis.finding-time")


def _cli(*args):
    script = REPO / "plugins" / "analyst" / "scripts" / "analyst_check.py"
    return subprocess.run([sys.executable, str(script), *args], capture_output=True, text=True, encoding="utf-8")


def test_cli_no_artifacts_note_and_exit_zero(tmp_path):
    out = _cli("--root", str(tmp_path))
    assert out.returncode == 0 and "No analysis artifacts" in out.stdout


def test_cli_default_scan_and_exit_codes(tmp_path):
    good = _stories(tmp_path, [GOOD_STORY], [GOOD_AC])
    ok = _cli("--root", str(tmp_path))
    assert ok.returncode == 0, ok.stdout + ok.stderr
    assert "analysis.story-criteria" in ok.stdout
    _make(tmp_path, "user-stories", slug="template")      # an unfilled template fails
    assert _cli("--root", str(tmp_path)).returncode == 1
    assert _cli("--root", str(tmp_path), str(good)).returncode == 0


def test_cli_missing_file_is_an_error(tmp_path):
    assert _cli("--root", str(tmp_path), str(tmp_path / "missing.md")).returncode == 2
