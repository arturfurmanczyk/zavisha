"""Code review stage: cc-review (a Claude Code plugin) in no-fix mode. All tests use fake `which` and `run`."""
from __future__ import annotations

import json
import subprocess
from datetime import datetime, timezone
from pathlib import Path

import pytest

from zavisha_core import code_review
from zavisha_core.code_review import CodeFinding, PROFILES, run_code_review
from zavisha_core.results import CheckResult, CheckStatus

NOW = datetime(2026, 12, 5, tzinfo=timezone.utc)
ALL = {"claude", "bash", "jq", "yq", "gh"}
REPORT = """# Review findings

## Findings

### [HIGH] src/app.py:42 - SQL built from user input
Concatenating the query with the request value allows injection.

### [MEDIUM] src/util.py:7-9
Unchecked return value of parse().

| severity | location | message |
| --- | --- | --- |
| low | docs/readme.md | typo in heading |
| info | `src/x.py:1` | consider a docstring |
"""


def which_of(present):
    return lambda name: f"/bin/{name}" if name in present else None


class FakeRun:
    """Stands in for run_bounded: answers `claude plugin list` and the review call, records both."""

    def __init__(self, listing="cc-review@cc-review-plugin-development", report=REPORT, code=0, timeout=False,
                 write=True):
        self.calls, self.listing, self.report, self.code, self.timeout, self.write = [], listing, report, code, timeout, write

    def __call__(self, cmd, **kw):
        self.calls.append((list(cmd), kw))
        if cmd[1:3] == ["plugin", "list"]:
            return subprocess.CompletedProcess(cmd, 0, self.listing, "")
        if self.timeout:
            raise subprocess.TimeoutExpired(cmd, kw.get("timeout", 0))
        if self.write and self.report is not None:
            out = Path(cmd[2].split("--output ")[1])
            out.write_text(self.report, encoding="utf-8")
        return subprocess.CompletedProcess(cmd, self.code, "", "boom" if self.code else "")

    @property
    def review_cmd(self):
        return next(c for c, _ in self.calls if c[1] == "-p")


def review(tmp_path, run, present=ALL, profile="quick"):
    return run_code_review(tmp_path, "main", profile, which=which_of(present), run=run)


@pytest.mark.parametrize("missing,word", [("claude", "claude"), ("bash", "bash"), ("jq", "jq"), ("yq", "yq"),
                                          ("gh", "gh")])
def test_missing_tool_skipped_with_hint(tmp_path, missing, word):
    run = FakeRun()
    result = review(tmp_path, run, present=ALL - {missing})
    assert isinstance(result, CheckResult) and result.status is CheckStatus.SKIPPED
    assert result.message.startswith("cc-review not installed")
    assert word in result.message and "install" in result.message
    assert run.calls == []  # nothing is executed when a tool is missing


def test_missing_plugin_skipped_with_install_command(tmp_path):
    run = FakeRun(listing="analyst@zavisha\nprivacy@zavisha")
    result = review(tmp_path, run)
    assert result.status is CheckStatus.SKIPPED
    for text in ("https://github.com/rhuss/cc-review", "claude plugin marketplace add",
                 "claude plugin install cc-review@cc-review-plugin-development", "jq", "yq"):
        assert text in result.message
    assert [c for c, _ in run.calls] == [["/bin/claude", "plugin", "list"]]  # only the read-only listing ran


def test_plugin_list_failure_unverified(tmp_path):
    class Broken(FakeRun):
        def __call__(self, cmd, **kw):
            return subprocess.CompletedProcess(cmd, 3, "", "err")
    assert review(tmp_path, Broken()).status is CheckStatus.UNVERIFIED


def test_no_fix_always_passed(tmp_path):
    run = FakeRun()
    result = review(tmp_path, run)
    assert isinstance(result, list)
    cmd = run.review_cmd
    prompt = cmd[2]
    assert prompt.startswith("/cc-review:review ") and "--no-fix" in prompt
    assert "--profile quick" in prompt and "--output " in prompt
    tokens = prompt.split() + cmd
    for forbidden in ("--max-rounds", "fix", "--fix", "--dangerously-skip-permissions",
                      "--allow-dangerously-skip-permissions", "bypassPermissions", "acceptEdits"):
        assert forbidden not in tokens
    assert cmd[cmd.index("--permission-mode") + 1] == "default"
    tools = cmd[cmd.index("--allowedTools") + 1].split(",")
    assert tools == ["Read", "Grep", "Glob", "Bash(git:*)", "Bash(jq:*)", "Bash(yq:*)", "Bash(gh:*)"]


def test_output_dir_outside_repo_and_removed(tmp_path):
    run = FakeRun()
    review(tmp_path, run)
    out = Path(run.review_cmd[2].split("--output ")[1])
    assert tmp_path not in out.parents
    assert not out.parent.exists()


def test_profile_validation(tmp_path):
    assert PROFILES == ("quick", "thorough")
    run = FakeRun()
    result = review(tmp_path, run, profile="ci")
    assert result.status is CheckStatus.ERROR and run.calls == []
    assert isinstance(review(tmp_path, FakeRun(), profile="thorough"), list)


def test_parse_findings(tmp_path):
    findings = review(tmp_path, FakeRun())
    assert findings == [
        CodeFinding("critical", "src/app.py", 42, "SQL built from user input"),
        CodeFinding("major", "src/util.py", 7, "Unchecked return value of parse()."),
        CodeFinding("minor", "docs/readme.md", None, "typo in heading"),
        CodeFinding("minor", "src/x.py", 1, "consider a docstring"),
    ]


@pytest.mark.parametrize("label,expected", [("blocker", "critical"), ("critical", "critical"), ("high", "critical"),
                                            ("medium", "major"), ("major", "major"), ("low", "minor"),
                                            ("info", "minor")])
def test_severity_mapping(label, expected):
    parsed = code_review.parse_report(f"### [{label.upper()}] a.py:1 - msg\n")
    assert parsed == [CodeFinding(expected, "a.py", 1, "msg")]


def test_explicit_zero_findings_is_empty_list(tmp_path):
    assert review(tmp_path, FakeRun(report="# Review\n\nNo findings.\n")) == []


@pytest.mark.parametrize("report", ["", "garbage\nnothing useful", "### [WEIRD] a.py:1 - x\n", "# Review\n\nLooks fine to me\n"])
def test_unparseable_unverified(tmp_path, report):
    result = review(tmp_path, FakeRun(report=report))
    assert isinstance(result, CheckResult) and result.status is CheckStatus.UNVERIFIED


def test_missing_report_unverified(tmp_path):
    assert review(tmp_path, FakeRun(write=False)).status is CheckStatus.UNVERIFIED


def test_nonzero_exit_unverified(tmp_path):
    assert review(tmp_path, FakeRun(code=1)).status is CheckStatus.UNVERIFIED


def test_timeout_unverified(tmp_path):
    result = review(tmp_path, FakeRun(timeout=True))
    assert result.status is CheckStatus.UNVERIFIED and "timed out" in result.message


# --- gate report -----------------------------------------------------------------------------------

def test_record_writes_gate_code_and_blocks_on_critical(tmp_path):
    findings = [CodeFinding("critical", "a.py", 1, "x"), CodeFinding("minor", "b.py", None, "y")]
    path = code_review.record(tmp_path, "main", "abc", findings, NOW)
    report = json.loads(path.read_text(encoding="utf-8"))
    assert report["sha256"] == "abc" and report["open_critical"] == 1
    assert all(f["gate"] == "code" for f in report["findings"])


def test_record_replaces_report_for_new_diff(tmp_path):
    code_review.record(tmp_path, "main", "abc", [CodeFinding("critical", "a.py", 1, "x")], NOW)
    path = code_review.record(tmp_path, "main", "def", [], NOW)
    report = json.loads(path.read_text(encoding="utf-8"))
    assert report["findings"] == [] and report["open_critical"] == 0


def test_findings_to_results_statuses():
    results = code_review.findings_to_results([CodeFinding("major", "a.py", 2, "m"), CodeFinding("minor", "b.py", None, "n")])
    assert [r.status for r in results] == [CheckStatus.FAILED, CheckStatus.PASSED]
    assert results[0].location == "a.py:2"
    assert code_review.findings_to_results([])[0].status is CheckStatus.PASSED


def test_diff_sha_and_empty_diff(tmp_path):
    def run(out):
        return lambda cmd, **kw: subprocess.CompletedProcess(cmd, 0, out, "")
    assert len(code_review.diff_sha(tmp_path, "main", run=run("diff --git a b\n"))) == 64
    assert code_review.diff_sha(tmp_path, "main", run=run("")).status is CheckStatus.SKIPPED
    assert code_review.diff_sha(tmp_path, "--evil", run=run("x")).status is CheckStatus.UNVERIFIED


def test_script_end_to_end_with_fakes(tmp_path):
    import importlib.util
    spec = importlib.util.spec_from_file_location(
        "code_review_script", Path(__file__).resolve().parents[1] / "plugins" / "zavisha" / "scripts" / "code_review.py")
    script = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(script)
    fake = FakeRun()
    base_run = fake

    def run(cmd, **kw):
        if cmd[0] == "git":
            return subprocess.CompletedProcess(cmd, 0, "diff --git a b\n+x\n", "")
        return base_run(cmd, **kw)
    results = script.run(tmp_path, "main", "quick", which=which_of(ALL), run=run)
    assert any(r.check_id == "code.critical" and r.status is CheckStatus.FAILED for r in results)
    assert (tmp_path / ".zavisha" / "gates" / "code-review.json").is_file()
    skipped = script.run(tmp_path, "main", "quick", which=which_of(ALL - {"jq"}), run=run)
    assert skipped[0].status is CheckStatus.SKIPPED
