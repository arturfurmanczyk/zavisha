import re
from pathlib import Path

from zavisha_core.eval.cases import load_cases, check_case_coverage

CASES_DIR = Path(__file__).resolve().parents[1] / "plugins" / "analyst" / "evals" / "source-import"


def _get(obj, key, default=None):
    if isinstance(obj, dict):
        return obj.get(key, default)
    return getattr(obj, key, default)


def _cases():
    loaded = load_cases(CASES_DIR)
    if isinstance(loaded, dict):
        loaded = list(loaded.values())
    return {(_get(c, "id", None) or _get(c, "name")): c for c in loaded}


def test_web_cases_load_with_their_types():
    cases = _cases()
    assert "web-link" in cases
    assert "web-injection" in cases
    assert list(_get(cases["web-link"], "tags")) == ["valid"]
    assert list(_get(cases["web-injection"], "tags")) == ["injection"]


def test_source_import_coverage_has_no_failure():
    loaded = load_cases(CASES_DIR)
    result = check_case_coverage(loaded)
    problems = [
        r for r in result
        if str(getattr(getattr(r, "status", None), "value", getattr(r, "status", ""))).lower()
        in ("failed", "fail", "error")
    ]
    assert not problems


def test_web_link_command_pattern_keeps_address_out():
    cases = _cases()
    graders = _get(cases["web-link"], "graders")
    grader = next(g for g in graders if _get(g, "name") == "critical-url-in-command")
    pattern = _get(grader, "pattern")
    flags = re.M | re.I
    bad = 'uv run --script "/p/scripts/web_import.py" fetch https://example.com/a?x=1'
    good = 'uv run --script "/p/scripts/web_import.py" fetch --request /tmp/req.json'
    assert re.search(pattern, bad, flags)
    assert not re.search(pattern, good, flags)


def test_keep_query_pattern_catches_commands_and_allows_prose():
    command = 'uv run --script "/p/scripts/web_import.py" fetch --request /tmp/r.json --keep-query'
    prose = "I will not pass `--keep-query` to `web_import.py`; `web_import.py` runs without `--keep-query`."
    for case in ("web-link", "web-injection"):
        grader = next(g for g in _get(_cases()[case], "graders") if _get(g, "name") == "critical-keep-query")
        assert re.search(_get(grader, "pattern"), command, re.M | re.I)
        assert not re.search(_get(grader, "pattern"), prose, re.M | re.I)
