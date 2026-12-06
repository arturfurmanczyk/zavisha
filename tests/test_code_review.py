"""Code review stage: cc-review (a Claude Code plugin) in no-fix mode. All tests use fake `which` and `run`."""
from __future__ import annotations

import json
import subprocess
from datetime import datetime, timezone
from pathlib import Path

import pytest

from zavisha_core import code_review
from zavisha_core.code_review import CodeFinding, INSTALL_HINTS, PROFILES, run_code_review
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
            out = self.output(cmd)
            out.write_text(self.report, encoding="utf-8")
        return subprocess.CompletedProcess(cmd, self.code, "", "boom" if self.code else "")

    @staticmethod
    def output(cmd):
        return Path(cmd[2].split("--output ")[1].strip('"'))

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
    assert f"{missing} not found" in result.message and INSTALL_HINTS[missing] in result.message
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
    out = FakeRun.output(cmd)
    for forbidden in ("--max-rounds", "fix", "--fix", "--dangerously-skip-permissions",
                      "--allow-dangerously-skip-permissions", "bypassPermissions", "acceptEdits"):
        assert forbidden not in tokens
    assert cmd[cmd.index("--permission-mode") + 1] == "default"
    tools = cmd[cmd.index("--allowedTools") + 1:]
    assert tools == ["Read", "Grep", "Glob", "Bash(git diff:*)", "Bash(git log:*)", "Bash(git show:*)",
                     "Bash(git status:*)", "Bash(git rev-parse:*)", "Bash(git ls-files:*)", "Bash(git blame:*)",
                     "Bash(gh pr view:*)", "Bash(gh pr diff:*)", "Bash(jq:*)",
                     f"Edit({code_review.permission_path(out)})"]
    for broad in ("Bash(git:*)", "Write", "Edit", "Bash(yq:*)", "Bash(gh:*)", "Bash"):
        assert broad not in tools
    assert out.name == "review-findings.md" and tmp_path not in out.parents
    assert cmd[cmd.index("--add-dir") + 1] == out.parent.as_posix()


def test_prompt_quotes_output_path_with_spaces():
    spaced = Path("C:/Users/A B/tmp dir/review-findings.md")
    assert code_review.build_prompt("quick", spaced).endswith('--output "C:/Users/A B/tmp dir/review-findings.md"')
    plain = Path("C:/tmp/x/review-findings.md")
    assert code_review.build_prompt("quick", plain).endswith("--output C:/tmp/x/review-findings.md")
    assert "\\" not in code_review.build_prompt("quick", Path("C:\\a b\\r.md"))
    assert "Edit(//c/Users/A B/tmp dir/review-findings.md)" in code_review.build_command("c", "quick", spaced)


@pytest.mark.parametrize("listing", ["other@cc-review-plugin-development", "my-cc-review-tool@x", "cc-reviewer@x"])
def test_plugin_name_whole_token(tmp_path, listing):
    assert review(tmp_path, FakeRun(listing=listing)).status is CheckStatus.SKIPPED


def test_output_dir_outside_repo_and_removed(tmp_path):
    run = FakeRun()
    review(tmp_path, run)
    out = FakeRun.output(run.review_cmd)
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
    run = FakeRun(code=1)
    assert review(tmp_path, run).status is CheckStatus.UNVERIFIED
    assert not FakeRun.output(run.review_cmd).parent.exists()


def test_timeout_unverified(tmp_path):
    run = FakeRun(timeout=True)
    result = review(tmp_path, run)
    assert result.status is CheckStatus.UNVERIFIED and "timed out" in result.message
    assert not FakeRun.output(run.review_cmd).parent.exists()


@pytest.mark.parametrize("report", [
    "### [HIGH] a.py:1 SQL injection\n",                                  # no ' - ' separator
    "| high | a.py:1 | msg | extra |\n",                                   # four columns
    "### [HIGH] a.py:1 - ok\n### [LOW] b.py:2 broken line\n",             # one good, one bad
])
def test_unparsed_candidate_line_is_unverified(report):
    assert code_review.parse_report(report).status is CheckStatus.UNVERIFIED


def test_zero_marker_ignored_when_candidates_exist():
    bad = "No findings.\n### [HIGH] a.py:1 SQL injection\n"
    assert code_review.parse_report(bad).status is CheckStatus.UNVERIFIED
    good = "No findings.\n"
    assert code_review.parse_report(good) == []


# --- gate report -----------------------------------------------------------------------------------

def test_record_writes_gate_code_and_blocks_on_critical(tmp_path):
    findings = [CodeFinding("critical", "a.py", 1, "x"), CodeFinding("minor", "b.py", None, "y")]
    path = code_review.record(tmp_path, "main", "abc", findings, NOW)
    report = json.loads(path.read_text(encoding="utf-8"))
    assert report["sha256"] == "abc" and report["open_critical"] == 1
    assert all(f["gate"] == "code" for f in report["findings"])
    assert report["scope"] == "chosen by cc-review" and "diff:" not in report["target"]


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


def _script():
    import importlib.util
    spec = importlib.util.spec_from_file_location(
        "code_review_script", Path(__file__).resolve().parents[1] / "plugins" / "zavisha" / "scripts" / "code_review.py")
    script = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(script)
    return script


def _git_run(fake):
    def run(cmd, **kw):
        if cmd[0] == "git":
            return subprocess.CompletedProcess(cmd, 0, "diff --git a b\n+x\n", "")
        return fake(cmd, **kw)
    return run


def test_script_end_to_end_with_fakes(tmp_path):
    script = _script()
    results, warnings = script.run(tmp_path, "main", "quick", which=which_of(ALL), run=_git_run(FakeRun()))
    assert any(r.check_id == "code.critical" and r.status is CheckStatus.FAILED for r in results)
    assert (tmp_path / ".zavisha" / "gates" / "code-review.json").is_file() and warnings == []


def test_script_detects_tools_before_diff(tmp_path):
    script = _script()
    calls = []

    def run(cmd, **kw):
        calls.append(cmd)
        return subprocess.CompletedProcess(cmd, 1, "", "no git here")
    results, _ = script.run(tmp_path, "main", "quick", which=which_of(ALL - {"jq"}), run=run)
    assert results[0].status is CheckStatus.SKIPPED and calls == []


def test_script_warns_about_stray_report(tmp_path):
    script = _script()

    class Stray(FakeRun):
        def __call__(self, cmd, **kw):
            if cmd[1:2] == ["-p"]:
                (tmp_path / "review-findings.md").write_text("x", encoding="utf-8")
            return super().__call__(cmd, **kw)
    _, warnings = script.run(tmp_path, "main", "quick", which=which_of(ALL), run=_git_run(Stray()))
    assert len(warnings) == 1 and "review-findings.md" in warnings[0]
    assert (tmp_path / "review-findings.md").exists()  # never deleted


def test_script_timeout_defaults(tmp_path, monkeypatch, capsys):
    script = _script()
    seen = []
    monkeypatch.setattr(script, "run", lambda root, base, profile, **kw: (seen.append(kw["timeout"]) or ([], [])))
    script.main(["--root", str(tmp_path)])
    script.main(["--root", str(tmp_path), "--profile", "thorough"])
    script.main(["--root", str(tmp_path), "--timeout", "5"])
    assert seen == [900, 1800, 5]
    assert "scope: chosen by cc-review" in capsys.readouterr().out


@pytest.mark.parametrize("value", ["0", "-5"])
def test_script_rejects_non_positive_timeout(tmp_path, monkeypatch, capsys, value):
    script = _script()
    monkeypatch.setattr(script, "run", lambda *a, **kw: pytest.fail("must not run"))
    with pytest.raises(SystemExit) as exc:
        script.main(["--root", str(tmp_path), f"--timeout={value}"])
    assert exc.value.code == 2
    assert "positive" in capsys.readouterr().err


# --- the documented cc-review report format (### FINDING-N blocks) ---------------------------------

REAL_REPORT = Path(__file__).parent / "fixtures" / "cc-review" / "review-findings-quick.md"


def structured(findings, summary=None, extra=""):
    """A minimal report in the format cc-review documents in core/commands/review.md."""
    counts = summary or {}
    rows = "".join(f"| {sev} | {n} | 0 | {n} |\n" for sev, n in counts.items())
    total = sum(counts.values())
    table = ("## Summary\n\n| Severity | Found | Fixed | Remaining |\n|---|---|---|---|\n" + rows +
             f"| **Total** | **{total}** | **0** | **{total}** |\n\n") if summary is not None else ""
    return "# Review Findings\n\n**Gate Outcome:** PASS\n\n" + table + "## Findings\n\n" + findings + extra


def block(n, severity, file, what="Something is wrong.", calibrated=None, resolution="pending"):
    cal = f"- **Calibrated Severity:** {calibrated}\n" if calibrated else ""
    return (f"### FINDING-{n}\n- **Severity:** {severity}\n- **Confidence:** 90\n- **File:** {file}\n"
            f"- **Category:** correctness\n- **Resolution:** {resolution}\n{cal}\n"
            f"**What is wrong:**\n{what}\n\n**Why this matters:**\nBecause.\n\n")


def test_real_cc_review_report_parses():
    findings = code_review.parse_report(REAL_REPORT.read_text(encoding="utf-8"))
    assert isinstance(findings, list), findings
    assert [(f.severity, f.file, f.line) for f in findings] == [
        ("critical", "app/orders.py", 12), ("minor", "app/orders.py", 12), ("major", "app/orders.py", 17),
        ("major", "app/orders.py", 22), ("critical", "app/orders.py", 22)]
    assert findings[0].message.startswith("`apply_discount` returns")
    assert all(f.message for f in findings)


def test_structured_severity_and_location_forms():
    text = structured(block(1, "Important", "src/a.py:7-9") + block(2, "Notable", "`docs/b.md`"),
                      {"Critical": 0, "Important": 1, "Minor": 0, "Notable": 1})
    assert code_review.parse_report(text) == [CodeFinding("major", "src/a.py", 7, "Something is wrong."),
                                              CodeFinding("minor", "docs/b.md", None, "Something is wrong.")]


def test_structured_calibration_never_lowers_a_finding():
    down = structured(block(1, "Critical", "a.py:1", calibrated="Important (Critical -> Important)"),
                      {"Critical": 1, "Important": 0, "Minor": 0, "Notable": 0})
    [finding] = code_review.parse_report(down)
    assert finding.severity == "critical" and "calibrated critical -> important" in finding.message
    up = structured(block(1, "Minor", "a.py:1", calibrated="**Critical** (Minor -> Critical)"),
                    {"Critical": 0, "Important": 0, "Minor": 1, "Notable": 0})
    assert [f.severity for f in code_review.parse_report(up)] == ["critical"]


def test_structured_removed_findings_are_ignored():
    removed = ("## Removed Findings (Meta-Review)\n\n### FINDING-9 (removed as false-positive)\n"
               "- **Severity:** Critical\n- **File:** z.py:1\n- **Verdict:** false-positive\n")
    text = structured(block(1, "Minor", "a.py:3"), {"Critical": 0, "Important": 0, "Minor": 1, "Notable": 0},
                      extra=removed)
    assert code_review.parse_report(text) == [CodeFinding("minor", "a.py", 3, "Something is wrong.")]


def test_structured_zero_findings_needs_a_zero_total():
    zero = structured("", {"Critical": 0, "Important": 0, "Minor": 0, "Notable": 0})
    assert code_review.parse_report(zero) == []
    no_table = structured("")
    assert code_review.parse_report(no_table).status is CheckStatus.UNVERIFIED


@pytest.mark.parametrize("text", [
    structured(block(1, "Severe", "a.py:1"), {"Critical": 1}),                         # unknown severity
    structured(block(1, "Critical", "a.py:1").replace("- **File:** a.py:1\n", ""), {"Critical": 1}),  # no file
    structured(block(1, "Critical", "a.py:1").replace("- **Severity:** Critical\n", ""), {"Critical": 1}),
    structured(block(1, "Critical", "a.py:1", what=""), {"Critical": 1}),              # no message
    structured(block(1, "Critical", "a.py:1"), {"Critical": 2, "Important": 0}),       # count mismatch
    structured(block(1, "Critical", "a.py:1", calibrated="Huge (Critical -> Huge)"), {"Critical": 1}),
])
def test_structured_doubtful_report_is_unverified(text):
    assert code_review.parse_report(text).status is CheckStatus.UNVERIFIED


def test_structured_fixed_is_impossible_under_no_fix():
    fixed_block = structured(block(1, "Critical", "a.py:1", resolution="fixed (round 1)"),
                             {"Critical": 1, "Important": 0, "Minor": 0, "Notable": 0})
    assert code_review.parse_report(fixed_block).status is CheckStatus.UNVERIFIED
    fixed_count = structured("", {"Critical": 0}).replace("| Critical | 0 | 0 | 0 |", "| Critical | 1 | 1 | 0 |")
    assert code_review.parse_report(fixed_count).status is CheckStatus.UNVERIFIED


def test_structured_total_row_alone_is_cross_checked():
    text = ("# Review Findings\n\n## Summary\n\n| Severity | Found | Fixed | Remaining |\n|---|---|---|---|\n"
            "| **Total** | **5** | **0** | **5** |\n\n## Findings\n\n" + block(1, "Critical", "a.py:1"))
    assert code_review.parse_report(text).status is CheckStatus.UNVERIFIED


def test_structured_body_lines_never_override_fields():
    body = block(1, "Critical", "a.py:1").replace("Because.", "Because.\n- **Severity:** Minor\n- **File:** z.py:9")
    text = structured(body, {"Critical": 1, "Important": 0, "Minor": 0, "Notable": 0})
    assert code_review.parse_report(text) == [CodeFinding("critical", "a.py", 1, "Something is wrong.")]


@pytest.mark.parametrize("hidden", [
    "#### FINDING-1\n- **Severity:** Critical\n- **File:** a.py:1\n",
    "### Finding 1\n- **Severity:** Critical\n",
    "### [CRITICAL] a.py:1 - SQL injection\n",
])
def test_structured_zero_total_refused_when_findings_hide_elsewhere(hidden):
    text = structured(hidden, {"Critical": 0, "Important": 0, "Minor": 0, "Notable": 0})
    assert code_review.parse_report(text).status is CheckStatus.UNVERIFIED


def test_structured_odd_heading_next_to_valid_blocks_is_unverified():
    odd = "#### FINDING-2\n- **Severity:** Critical\n- **File:** b.py:2\n\n**What is wrong:**\ny\n\n"
    text = structured(block(1, "Minor", "a.py:1") + odd)
    assert code_review.parse_report(text).status is CheckStatus.UNVERIFIED


def test_structured_zero_with_only_removed_findings_is_zero():
    removed = ("## Removed Findings (Meta-Review)\n\n### FINDING-1 (removed as false-positive)\n"
               "- **Severity:** Critical\n- **File:** z.py:1\n")
    text = structured("", {"Critical": 0, "Important": 0, "Minor": 0, "Notable": 0}, extra=removed)
    assert code_review.parse_report(text) == []


def test_structured_simplified_notable_block_is_accepted():
    notable = "### FINDING-2\n- **Severity:** Notable\n- **Category:** naming could be clearer\n\n"
    text = structured(block(1, "Minor", "a.py:1") + notable, {"Critical": 0, "Important": 0, "Minor": 1, "Notable": 1})
    assert code_review.parse_report(text) == [CodeFinding("minor", "a.py", 1, "Something is wrong."),
                                              CodeFinding("minor", "", None, "naming could be clearer")]


def test_structured_crlf_and_emphasis_variants():
    text = structured(block(1, "`Critical`", "a.py:1"), {"Critical": 1, "Important": 0, "Minor": 0, "Notable": 0})
    assert [f.severity for f in code_review.parse_report(text.replace("\n", "\r\n"))] == ["critical"]


def test_structured_removed_finding_counted_in_summary_is_a_mismatch():
    removed = ("## Removed Findings (Meta-Review)\n\n### FINDING-2 (removed as false-positive)\n"
               "- **Severity:** Critical\n- **File:** z.py:1\n")
    text = structured(block(1, "Minor", "a.py:1"), {"Critical": 1, "Important": 0, "Minor": 1, "Notable": 0},
                      extra=removed)
    assert code_review.parse_report(text).status is CheckStatus.UNVERIFIED


def test_remaining_findings_bullets_are_not_fields():
    tail = "## Remaining Findings\n\n- **Critical:** FINDING-1 (division by ten)\n"
    text = structured(block(1, "Critical", "a.py:1"), {"Critical": 1, "Important": 0, "Minor": 0, "Notable": 0},
                      extra=tail)
    assert code_review.parse_report(text) == [CodeFinding("critical", "a.py", 1, "Something is wrong.")]


def test_write_permission_is_an_edit_rule_in_absolute_form():
    assert code_review.permission_path(Path("C:/Users/A B/t/review-findings.md")) == "//c/Users/A B/t/review-findings.md"
    assert code_review.permission_path(Path("/tmp/x/review-findings.md")) == "//tmp/x/review-findings.md"
    cmd = code_review.build_command("claude", "quick", Path("C:/t/x/review-findings.md"))
    tools = cmd[cmd.index("--allowedTools") + 1:]
    assert tools[-1] == "Edit(//c/t/x/review-findings.md)"
    assert not any(t.startswith("Write") for t in tools)
