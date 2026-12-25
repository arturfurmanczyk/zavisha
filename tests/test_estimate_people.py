from __future__ import annotations

from pathlib import Path

import pytest

from zavisha_core.config import ConfigError, load_config, validate_config
from zavisha_core.estimate_people import (
    CATALOG,
    PERSON_ID_RE,
    add_specialisation,
    display_name,
    is_known,
    specialisations,
)
from zavisha_core.results import CheckStatus

CODES = ["SPEC-analyst", "SPEC-product-manager", "SPEC-architect", "SPEC-developer", "SPEC-developer-ai",
         "SPEC-designer", "SPEC-tester", "SPEC-devops", "SPEC-project-manager"]
OWN = 'estimate:\n  extra_specialisations:\n    - id: SPEC-lawyer\n      name: "prawnik"\n'
NAME = "prawnik ds. umów"
ITEM = '- id: SPEC-lawyer\n{pad}name: "' + NAME + '"\n'


def _config(root: Path, text: str) -> Path:
    path = root / ".zavisha" / "config.yml"
    path.parent.mkdir(exist_ok=True)
    path.write_bytes(text.encode("utf-8"))
    return path


# AC-25
def test_catalog_in_both_languages() -> None:
    assert [c[0] for c in CATALOG] == CODES
    assert [c[1] for c in CATALOG] == [
        "analyst", "product manager", "architect", "developer", "developer with Claude Code", "UX/UI designer",
        "tester", "administrator / DevOps", "project manager"]
    assert [c[2] for c in CATALOG] == [
        "analityk", "product manager", "architekt", "programista", "programista z Claude Code", "projektant UX/UI",
        "tester", "administrator / DevOps", "kierownik projektu"]
    assert list(specialisations(None)) == CODES
    assert specialisations(None, "pl")["SPEC-analyst"] == "analityk"
    assert specialisations(None, "de")["SPEC-analyst"] == "analyst"


# AC-25
@pytest.mark.parametrize("ident", ["ROLE-001", "STK-7", "SPEC-a", "SPEC-developer-ai", "SPEC-" + "a" * 35])
def test_pattern_accepts(ident: str) -> None:
    assert PERSON_ID_RE.fullmatch(ident)


# AC-25
@pytest.mark.parametrize("ident", ["SPEC-" + "a" * 36, "SPEC-Analyst", "spec-analyst", "SPEC-1", "SPEC-", "ROLE-",
                                   "ROLE-a", "SPEC-a\n", "XYZ-1"])
def test_pattern_refuses(ident: str) -> None:
    assert not PERSON_ID_RE.fullmatch(ident)
    assert not is_known(ident, None)


# AC-26
def test_own_specialisations(tmp_path: Path) -> None:
    _config(tmp_path, OWN)
    assert list(specialisations(tmp_path)) == [*CODES, "SPEC-lawyer"]
    assert specialisations(tmp_path, "pl")["SPEC-lawyer"] == "prawnik"
    assert is_known("SPEC-lawyer", tmp_path) and is_known("ROLE-999", tmp_path)
    assert not is_known("SPEC-lawyer", None) and not is_known(None, tmp_path)  # type: ignore[arg-type]
    assert display_name("SPEC-lawyer", tmp_path, "en") == "prawnik"
    assert display_name("SPEC-analyst", tmp_path, "pl") == "analityk"
    assert display_name("ROLE-001", tmp_path, "en") == "ROLE-001"
    assert display_name("SPEC-nobody", tmp_path, "en") == "SPEC-nobody"


# AC-26
@pytest.mark.parametrize("content", [b"estimate: [", b"estimate: 1\n", b"\xff\xfe", b"- a\n"])
def test_unreadable_config_gives_the_catalog(tmp_path: Path, content: bytes) -> None:
    _config(tmp_path, "").write_bytes(content)
    assert list(specialisations(tmp_path)) == CODES
    assert not is_known("SPEC-lawyer", tmp_path)


# AC-26
def test_load_config_field(tmp_path: Path) -> None:
    assert load_config(tmp_path).estimate_extra_specialisations == []
    _config(tmp_path, OWN)
    assert load_config(tmp_path).estimate_extra_specialisations == [{"id": "SPEC-lawyer", "name": "prawnik"}]


# AC-26
@pytest.mark.parametrize(("block", "key"), [
    ({"other": 1}, "estimate.other"),
    ({"extra_specialisations": [{"id": "SPEC-a", "name": "a", "x": 1}]}, "estimate.extra_specialisations.0.x"),
    ({"extra_specialisations": [{"id": "SPEC-a"}]}, "estimate.extra_specialisations.0"),
    ({"extra_specialisations": [{"name": "a"}]}, "estimate.extra_specialisations.0"),
    ({"extra_specialisations": [{"id": "SPEC-A", "name": "a"}]}, "estimate.extra_specialisations.0.id"),
    ({"extra_specialisations": [{"id": "SPEC-a\n", "name": "a"}]}, "estimate.extra_specialisations.0.id"),
    ({"extra_specialisations": [{"id": "SPEC-a", "name": ""}]}, "estimate.extra_specialisations.0.name"),
    ({"extra_specialisations": [{"id": "SPEC-a", "name": "a" * 61}]}, "estimate.extra_specialisations.0.name"),
    ({"extra_specialisations": [{"id": "SPEC-a", "name": "a|b"}]}, "estimate.extra_specialisations.0.name"),
    ({"extra_specialisations": [{"id": "SPEC-a", "name": "a\n"}]}, "estimate.extra_specialisations.0.name"),
    ({"extra_specialisations": [{"id": "SPEC-tester", "name": "a"}]}, "estimate.extra_specialisations.0.id"),
    ({"extra_specialisations": [{"id": "SPEC-a", "name": "a"}, {"id": "SPEC-a", "name": "b"}]},
     "estimate.extra_specialisations.1.id"),
])
def test_config_errors(block: dict, key: str) -> None:
    with pytest.raises(ConfigError, match=key.replace(".", r"\.")):
        validate_config({"estimate": block})


# AC-26
@pytest.mark.parametrize(("before", "after"), [
    # no estimate key: the block goes to the end
    ("# top\nlanguage: pl  # c\n",
     "# top\nlanguage: pl  # c\nestimate:\n  extra_specialisations:\n    " + ITEM.format(pad=" " * 6)),
    # no final line break
    ("language: pl",
     "language: pl\nestimate:\n  extra_specialisations:\n    " + ITEM.format(pad=" " * 6)),
    # estimate without the list: the key becomes its first child
    ("estimate:  # mine\n# nothing yet\nvtr: true\n",
     "estimate:  # mine\n  extra_specialisations:\n    " + ITEM.format(pad=" " * 6) + "# nothing yet\nvtr: true\n"),
    # append after the last line of the last item
    ("estimate:\n  extra_specialisations:\n  # first\n  -   id: SPEC-a\n      name: a  # c\n      # about a\n"
     "\n# next\nvtr: true\n",
     "estimate:\n  extra_specialisations:\n  # first\n  -   id: SPEC-a\n      name: a  # c\n      # about a\n"
     '  -   id: SPEC-lawyer\n      name: "' + NAME + '"\n\n# next\nvtr: true\n'),
    ("estimate:\n    extra_specialisations:\n        - id: SPEC-a\n          name: a",
     "estimate:\n    extra_specialisations:\n        - id: SPEC-a\n          name: a\n        "
     + ITEM.format(pad=" " * 10)),
])
@pytest.mark.parametrize(("bom", "nl"), [("", "\n"), ("\ufeff", "\r\n")])
def test_add_inserts(tmp_path: Path, before: str, after: str, bom: str, nl: str) -> None:
    if nl == "\r\n" and "\n" not in before:
        before += "\n"
    path = _config(tmp_path, bom + before.replace("\n", nl))
    (result,) = add_specialisation(tmp_path, "SPEC-lawyer", NAME)
    assert (result.check_id, result.status, result.message) == (
        "estimate.specialisations", CheckStatus.PASSED, "added SPEC-lawyer")
    assert path.read_bytes() == (bom + after.replace("\n", nl)).encode("utf-8")
    assert specialisations(tmp_path)["SPEC-lawyer"] == NAME


# AC-26
@pytest.mark.parametrize("before", [
    "estimate: {}\n",
    "estimate:\n  extra_specialisations: []\n",
    "estimate:\n  extra_specialisations:\n",
    "estimate:\n  extra_specialisations: [{id: SPEC-a, name: a}]\n",
    '"estimate":\n  extra_specialisations:\n    - id: SPEC-a\n      name: a\n',
    'estimate:\n  "extra_specialisations":\n    - id: SPEC-a\n      name: a\n',
    "estimate:\nestimate:\n",
    "{language: pl}\n",
])
def test_add_refuses_what_it_cannot_edit(tmp_path: Path, before: str) -> None:
    path = _config(tmp_path, before)
    (result,) = add_specialisation(tmp_path, "SPEC-lawyer", NAME)
    assert result.status is CheckStatus.FAILED
    assert "add it by hand under estimate.extra_specialisations" in result.message
    assert path.read_bytes() == before.encode("utf-8")


# AC-26
@pytest.mark.parametrize(("code", "name"), [
    ("SPEC-1", "a"), ("ROLE-001", "a"), ("SPEC-a\n", "a"), ("SPEC-new", ""), ("SPEC-new", "a" * 61),
    ("SPEC-new", "a|b"), ("SPEC-new", "a\nb"), ("SPEC-tester", "a"), ("SPEC-lawyer", "a"),
])
def test_add_refuses_bad_values(tmp_path: Path, code: str, name: str) -> None:
    path = _config(tmp_path, OWN)
    (result,) = add_specialisation(tmp_path, code, name)
    assert result.status is CheckStatus.FAILED
    assert path.read_bytes() == OWN.encode("utf-8")


# AC-26
def test_add_needs_a_config(tmp_path: Path) -> None:
    (result,) = add_specialisation(tmp_path, "SPEC-lawyer", "a")
    assert result.status is CheckStatus.FAILED and "/zavisha:init" in result.message
    assert not (tmp_path / ".zavisha").exists()
