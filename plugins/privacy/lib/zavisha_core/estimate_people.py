"""Who does the work of an estimate: the catalog of specialisations, the project's own ones and the id pattern.

`config.py` imports this module, so `load_config`, `validate_config` and `chain` are imported inside functions.
"""
from __future__ import annotations

import copy
import json
import re
from pathlib import Path

import yaml

from .results import CheckResult, CheckStatus

CATALOG: tuple[tuple[str, str, str], ...] = (
    ("SPEC-analyst", "analyst", "analityk"),
    ("SPEC-product-manager", "product manager", "product manager"),
    ("SPEC-architect", "architect", "architekt"),
    ("SPEC-developer", "developer", "programista"),
    ("SPEC-developer-ai", "developer with Claude Code", "programista z Claude Code"),
    ("SPEC-designer", "UX/UI designer", "projektant UX/UI"),
    ("SPEC-tester", "tester", "tester"),
    ("SPEC-devops", "administrator / DevOps", "administrator / DevOps"),
    ("SPEC-project-manager", "project manager", "kierownik projektu"),
)
SPEC_ID = r"SPEC-[a-z][a-z0-9-]{0,34}"  # the whole id has at most 40 characters
PERSON_ID = rf"(?:(?:ROLE|STK)-[0-9]+|{SPEC_ID})"
PERSON_ID_RE = re.compile(PERSON_ID)  # used with fullmatch
NAME_RE = re.compile(r"[^|\x00-\x1f]{1,60}")  # used with fullmatch

_CHECK_ID = "estimate.specialisations"
_BY_HAND = "add it by hand under estimate.extra_specialisations"


def specialisations(root: Path | None, lang: str = "en") -> dict[str, str]:
    """Code -> name: the catalog first, then the project's own in config order.

    A project without a config, or with one that cannot be loaded, has the catalog only.
    """
    from .config import load_config

    names = {code: (polish if lang == "pl" else english) for code, english, polish in CATALOG}
    if root is None:
        return names
    try:
        own = load_config(Path(root)).estimate_extra_specialisations
    except (ValueError, OSError):  # ConfigError and UnicodeDecodeError are ValueErrors
        return names
    for item in own:
        names[item["id"]] = item["name"]
    return names


def is_known(ident: str, root: Path | None) -> bool:
    """A ROLE- or STK- id of the right form, or a specialisation code of the catalog or of the project."""
    if not isinstance(ident, str) or not PERSON_ID_RE.fullmatch(ident):
        return False
    return not ident.startswith("SPEC-") or ident in specialisations(root)


def display_name(ident: str, root: Path | None, lang: str) -> str:
    """The name of a known specialisation; anything else unchanged."""
    return specialisations(root, lang).get(ident, ident)


def _indent(line: str) -> int:
    return len(line) - len(line.lstrip(" \t"))


def _find(mapping: yaml.MappingNode, name: str) -> tuple[yaml.Node, yaml.Node] | None:
    """The (key, value) nodes of `name`; None when absent. ValueError when the key is quoted or repeated."""
    found = [(k, v) for k, v in mapping.value if isinstance(k, yaml.ScalarNode) and k.value == name]
    if not found:
        return None
    if len(found) > 1 or found[0][0].style is not None:
        raise ValueError(name)
    return found[0]


def _insert(raw: str, code: str, name: str) -> str:
    """`raw` with the item added; ValueError when the place for it cannot be edited safely."""
    nl = "\r\n" if "\r\n" in raw else "\n"
    lines = raw.splitlines(keepends=True)
    if lines and not lines[-1].endswith("\n"):
        lines[-1] += nl
    id_text = f"id: {code}"
    name_text = f"name: {json.dumps(name, ensure_ascii=False)}"

    def block(indent: str) -> list[str]:
        return [f"{indent}extra_specialisations:{nl}", f"{indent}  - {id_text}{nl}", f"{indent}    {name_text}{nl}"]

    top = yaml.compose(raw, Loader=yaml.SafeLoader)
    if top is not None and (not isinstance(top, yaml.MappingNode) or top.flow_style):
        raise ValueError("top level")
    estimate = _find(top, "estimate") if top is not None else None
    if estimate is None:
        return "".join([*lines, f"estimate:{nl}", *block("  ")])

    key, value = estimate
    empty = isinstance(value, yaml.ScalarNode) and value.style is None and value.value == ""
    if not empty and (not isinstance(value, yaml.MappingNode) or value.flow_style):
        raise ValueError("estimate")
    extra = None if empty else _find(value, "extra_specialisations")
    if extra is None:
        indent = " " * (2 if empty else value.value[0][0].start_mark.column)
        at = key.start_mark.line + 1
        return "".join(lines[:at] + block(indent) + lines[at:])

    items = extra[1]
    if not isinstance(items, yaml.SequenceNode) or items.flow_style or not items.value:
        raise ValueError("extra_specialisations")
    last = items.value[-1]
    if not isinstance(last, yaml.MappingNode):
        raise ValueError("item")
    dash = re.match(r"([ \t]*)-[ \t]+", lines[last.start_mark.line])
    if not dash:
        raise ValueError("item")
    end = max([last.start_mark.line, *(v.start_mark.line for _, v in last.value)])
    for i in range(end + 1, len(lines)):
        if not lines[i].strip():
            continue
        if _indent(lines[i]) <= len(dash.group(1)):
            break
        end = i
    column = last.start_mark.column
    gap = " " * (column - len(dash.group(1)) - 1)
    new = [f"{dash.group(1)}-{gap}{id_text}{nl}", f"{' ' * column}{name_text}{nl}"]
    return "".join(lines[:end + 1] + new + lines[end + 1:])


def _expected(before: dict, code: str, name: str) -> dict:
    """The old data plus exactly the new item."""
    data = copy.deepcopy(before)
    estimate = data.get("estimate")
    estimate = dict(estimate) if isinstance(estimate, dict) else {}
    estimate["extra_specialisations"] = [*(estimate.get("extra_specialisations") or []), {"id": code, "name": name}]
    data["estimate"] = estimate
    return data


def add_specialisation(root: Path, code: str, name: str) -> list[CheckResult]:
    """Add one own specialisation to `.zavisha/config.yml`; every other byte stays as it is."""
    from .chain import _atomic_write
    from .config import normalize_config, validate_config

    path = Path(root) / ".zavisha" / "config.yml"

    def failed(message: str) -> list[CheckResult]:
        return [CheckResult(_CHECK_ID, CheckStatus.FAILED, f"{message}; nothing written", str(path))]

    if not re.fullmatch(SPEC_ID, code):
        return failed("the code must be SPEC- and a small letter, then small letters, digits or '-', "
                      "at most 40 characters")
    if not NAME_RE.fullmatch(name):
        return failed("the name must have 1 to 60 characters, without '|' and control characters")
    if not path.is_file():
        return failed("no .zavisha/config.yml; run /zavisha:init first")
    try:
        raw = path.read_bytes().decode("utf-8")
        bom = "\ufeff" if raw.startswith("\ufeff") else ""
        raw = raw[len(bom):]
        before = yaml.safe_load(raw)
        before = {} if before is None else before
        if not isinstance(before, dict):
            return failed("config must be a mapping at top level")
        normalize_config(before)
    except (OSError, ValueError, yaml.YAMLError) as exc:
        return failed(f"the config cannot be read: {exc}")

    estimate = before.get("estimate")
    own = estimate.get("extra_specialisations") if isinstance(estimate, dict) else None
    codes = {entry[0] for entry in CATALOG}
    codes.update(item.get("id") for item in own or [] if isinstance(item, dict) and isinstance(item.get("id"), str))
    if code in codes:
        return failed(f"{code} already exists")

    try:
        text = _insert(raw, code, name)
        after = yaml.safe_load(text)
        if not isinstance(after, dict) or normalize_config(after) != _expected(before, code, name):
            return failed(_BY_HAND)
    except (ValueError, TypeError, yaml.YAMLError):
        return failed(_BY_HAND)
    try:
        validate_config(after)
    except ValueError as exc:
        return failed(str(exc))
    try:
        _atomic_write(path, bom + text)
    except OSError as exc:
        return failed(f"cannot write the config: {exc}")
    return [CheckResult(_CHECK_ID, CheckStatus.PASSED, f"added {code}", str(path))]
