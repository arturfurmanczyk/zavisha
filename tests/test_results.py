from zavisha_core.results import CheckResult, CheckStatus, exit_code, format_results


def r(status):
    return CheckResult("c", status, "m")


def test_exit_code_all_passed_is_0():
    assert exit_code([r(CheckStatus.PASSED), r(CheckStatus.PASSED)]) == 0


def test_exit_code_failed_is_1():
    assert exit_code([r(CheckStatus.PASSED), r(CheckStatus.FAILED), r(CheckStatus.ERROR)]) == 1


def test_exit_code_unverified_without_failed_is_2():
    assert exit_code([r(CheckStatus.PASSED), r(CheckStatus.UNVERIFIED)]) == 2
    assert exit_code([r(CheckStatus.ERROR)]) == 2


def test_exit_code_skipped_only_is_0():
    assert exit_code([r(CheckStatus.SKIPPED)]) == 0


def test_format_results_table():
    out = format_results([CheckResult("a", CheckStatus.FAILED, "bad", "x.md:3")])
    lines = out.splitlines()
    assert lines[0] == "| check | status | message | location |"
    assert "| a | failed | bad | x.md:3 |" in lines


def test_format_results_empty_is_header_only():
    assert len(format_results([]).splitlines()) == 2
