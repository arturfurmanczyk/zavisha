from __future__ import annotations

import os
import re
import tempfile
from dataclasses import dataclass
from pathlib import Path

import yaml

from .config import ConfigError, WorkshopConfig, validate_config
from .results import CheckResult, CheckStatus

SETUP_COMMAND = "/publish:publish setup"
IDENTITY_FIELD_NAME = "Zavisha ID"
CONTAINER_KEYS = {
    "clickup": {"required": ("list_id",), "optional": ("workspace_id",)},
    "jira": {"required": ("cloud_id", "project_key"), "optional": ("issue_type",)},
}
DEFAULT_JIRA_ISSUE_TYPE = "Story"
_CLICKUP_TEXT_TYPES = {"short_text", "text"}


@dataclass
class Destination:
    target: str
    container: dict[str, str]
    identity_field: str


def _err(check_id: str, message: str) -> CheckResult:
    return CheckResult(check_id, CheckStatus.ERROR, message)


def destination(cfg: WorkshopConfig) -> Destination | CheckResult:
    """The configured tracker destination; a CheckResult (skipped or error) when there is none."""
    target = cfg.publish_target
    if target == "none":
        return CheckResult("publish.destination", CheckStatus.SKIPPED, "publish.target is none")
    block = cfg.publish if isinstance(cfg.publish, dict) else {}
    container_cfg = block.get(target) or {}
    keys = CONTAINER_KEYS[target]
    for key in keys["required"]:
        if not container_cfg.get(key):
            return _err("publish.destination", f"missing config key publish.{target}.{key}; run {SETUP_COMMAND}")
    container = {k: str(container_cfg[k]) for k in (*keys["required"], *keys["optional"]) if container_cfg.get(k)}
    if target == "jira":
        container.setdefault("issue_type", DEFAULT_JIRA_ISSUE_TYPE)
    identity = (block.get("field_map") or {}).get("identity")
    if not identity:
        return _err("publish.destination", f"missing config key publish.field_map.identity; run {SETUP_COMMAND}")
    return Destination(target, container, str(identity))


def _field_list(fields_json: object) -> list[dict] | None:
    """The field entries of a tracker tool result: a bare list or a mapping holding one (`list_fields` is the
    live ClickUp MCP shape for a list's fields)."""
    if isinstance(fields_json, list):
        found = fields_json
    elif isinstance(fields_json, dict):
        found = next((fields_json[k] for k in ("fields", "list_fields", "custom_fields", "values")
                      if isinstance(fields_json.get(k), list)), None)
        if found is None:
            return None
    else:
        return None
    return [f for f in found if isinstance(f, dict)]


def _field_ids(field: dict) -> set[str]:
    return {str(field[k]) for k in ("id", "fieldId", "key") if field.get(k) is not None}


def _is_text(target: str, field: dict) -> tuple[bool, str]:
    if target == "clickup":
        kind = str(field.get("type"))
        return kind in _CLICKUP_TEXT_TYPES, kind
    schema = field.get("schema")
    kind = (schema.get("type") if isinstance(schema, dict) else None) or field.get("type")
    return kind == "string", str(kind)


def validate_identity_field(target: str, fields_json: object, field_id: str) -> CheckResult:
    """The identity field exists and is a text field (ClickUp short_text/text, Jira string)."""
    cid = "publish.identity_field"
    if target not in CONTAINER_KEYS:
        return _err(cid, f"unknown target '{target}'")
    fields = _field_list(fields_json)
    if fields is None:
        return CheckResult(cid, CheckStatus.FAILED, "the field list has no recognizable fields array")
    field = next((f for f in fields if field_id in _field_ids(f)), None)
    if field is None:
        return CheckResult(cid, CheckStatus.FAILED, f"field '{field_id}' not found among {len(fields)} fields")
    ok, kind = _is_text(target, field)
    if not ok:
        return CheckResult(cid, CheckStatus.FAILED, f"field '{field_id}' has type '{kind}', expected a text field")
    return CheckResult(cid, CheckStatus.PASSED, f"field '{field_id}' ({field.get('name', '?')}) is a text field")


def parse_container(target: str, items: list[str]) -> tuple[dict[str, str] | None, CheckResult | None]:
    cid = "publish.setup.container"
    keys = CONTAINER_KEYS[target]
    allowed = (*keys["required"], *keys["optional"])
    out: dict[str, str] = {}
    for item in items:
        key, sep, value = item.partition("=")
        if not sep or not value:
            return None, _err(cid, f"container item '{item}' is not KEY=VALUE")
        if key not in allowed:
            return None, _err(cid, f"unknown container key '{key}' for {target} (allowed: {', '.join(allowed)})")
        out[key] = value
    missing = [k for k in keys["required"] if k not in out]
    if missing:
        return None, _err(cid, f"missing container key(s) for {target}: {', '.join(missing)}")
    return out, None


def merged_publish(existing: dict | None, target: str, container: dict[str, str], identity: str) -> dict:
    block = dict(existing or {})
    block["target"] = target
    block[target] = {**(block.get(target) or {}), **container}
    block["field_map"] = {**(block.get("field_map") or {}), "identity": identity}
    return block


def validate_publish(block: dict) -> CheckResult | None:
    try:
        validate_config({"publish": block})
    except ConfigError as exc:
        return _err("publish.setup.config", str(exc))
    return None


def _q(value: str) -> str:
    return '"' + value.replace("\\", "\\\\").replace('"', '\\"') + '"'


def render_block(block: dict, nl: str = "\n") -> str:
    lines = ["publish:"]

    def emit(mapping: dict, indent: int) -> None:
        for key, value in mapping.items():
            pad = "  " * indent
            if isinstance(value, dict):
                lines.append(f"{pad}{key}:")
                emit(value, indent + 1)
            elif isinstance(value, str) and key != "target":
                lines.append(f"{pad}{key}: {_q(value)}")
            else:
                lines.append(f"{pad}{key}: {yaml.safe_dump(value, default_flow_style=True).splitlines()[0]}")

    emit(block, 1)
    return nl.join(lines) + nl


_PUBLISH_KEY_RE = re.compile(r"^publish[ \t]*:(.*)$")


def _locate_block(lines: list[str]) -> tuple[int, int] | None | str:
    """(start, end) line range of a block style `publish:`, None when absent, an error message when unsafe."""
    starts = [i for i, ln in enumerate(lines) if _PUBLISH_KEY_RE.match(ln.rstrip("\r\n"))]
    if not starts:
        return None
    if len(starts) > 1:
        return "config has more than one top-level 'publish:' key"
    start = starts[0]
    rest = _PUBLISH_KEY_RE.match(lines[start].rstrip("\r\n")).group(1)
    rest = re.sub(r"\s+#.*$", "", rest).strip()
    if rest and not rest.startswith("#"):
        return "the 'publish:' block is not in block style (cannot edit it safely)"
    end = start + 1
    while end < len(lines) and (not lines[end].strip() or lines[end][:1] in (" ", "\t")):
        end += 1
    while end > start + 1 and not lines[end - 1].strip():
        end -= 1  # trailing blank lines belong to what follows
    return start, end


def _atomic_write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd = tempfile.NamedTemporaryFile(dir=path.parent, prefix=path.name + ".", suffix=".tmp", delete=False)
    try:
        with fd:
            fd.write(text.encode("utf-8"))
        os.replace(fd.name, path)
    except BaseException:
        Path(fd.name).unlink(missing_ok=True)
        raise


class _Unsafe(Exception):
    pass


_KEY_LINE_RE = re.compile(r"^( *)([A-Za-z_][\w-]*):([ \t]*)(.*)$")


def _indent_of(line: str) -> int:
    return len(line) - len(line.lstrip(" "))


def _is_content(line: str) -> bool:
    s = line.strip()
    return bool(s) and not s.startswith("#")


def _split_value(rest: str) -> tuple[str, str]:
    """(value, trailing inline comment with its leading whitespace) of the text after `key:`."""
    if rest.startswith("#"):
        return "", rest
    if rest[:1] in ("'", '"'):
        quote, i = rest[0], 1
        while i < len(rest) and rest[i] != quote:
            i += 2 if (quote == '"' and rest[i] == "\\") else 1
        return rest[: i + 1], rest[i + 1:]
    m = re.search(r"\s#", rest)
    if not m:
        return rest, ""
    value = rest[: m.start()].rstrip()
    return value, rest[len(value):]


def _render_scalar(path: tuple[str, ...], value: object) -> str:
    if path == ("target",) or not isinstance(value, str):
        return yaml.safe_dump(value, default_flow_style=True).splitlines()[0]
    return _q(value)


def _set_line(lines: list[str], lo: int, hi: int, indent: int, path: tuple[str, ...], value: str) -> int:
    """Set a (possibly nested) key inside lines[lo:hi] whose keys sit at `indent`; return the new hi."""
    key = path[0]
    for i in range(lo, hi):
        m = _KEY_LINE_RE.match(lines[i])
        if not (m and _is_content(lines[i]) and len(m.group(1)) == indent and m.group(2) == key):
            continue
        current, tail = _split_value(m.group(4))
        if len(path) == 1:
            if not current or current[0] in "|>&*!":
                raise _Unsafe(f"existing value of '{key}' cannot be replaced safely")
            lines[i] = f"{m.group(1)}{key}:{m.group(3) or ' '}{value}{tail}"
            return hi
        if current:
            raise _Unsafe(f"'{key}' is not in block style (cannot edit it safely)")
        j = i + 1
        while j < hi and (not lines[j].strip() or _indent_of(lines[j]) > indent):
            j += 1
        while j > i + 1 and not lines[j - 1].strip():
            j -= 1
        first = next((lines[k] for k in range(i + 1, j) if _is_content(lines[k])), None)
        child = _indent_of(first) if first is not None else indent + 2
        new_j = _set_line(lines, i + 1, j, child, path[1:], value)
        return hi + (new_j - j)
    pos = hi
    while pos > lo and not lines[pos - 1].strip():
        pos -= 1
    added = [f"{' ' * (indent + 2 * k)}{p}:" for k, p in enumerate(path[:-1])]
    added.append(f"{' ' * (indent + 2 * (len(path) - 1))}{path[-1]}: {value}")
    lines[pos:pos] = added
    return hi + len(added)


def _leaves(block: dict, prefix: tuple[str, ...] = ()):
    for key, value in block.items():
        if isinstance(value, dict):
            yield from _leaves(value, (*prefix, key))
        else:
            yield (*prefix, key), value


def _get(block: dict, path: tuple[str, ...]):
    for key in path:
        if not isinstance(block, dict) or key not in block:
            return None
        block = block[key]
    return block


def _edit_block(old_lines: list[str], block: dict, existing: dict) -> list[str]:
    """Line-level merge: only the changed leaves are touched, comments and other keys stay as they are."""
    lines = [ln.rstrip("\r\n") for ln in old_lines]
    if any("\t" in ln[: len(ln) - len(ln.lstrip())] for ln in lines):
        raise _Unsafe("the 'publish:' block is indented with tabs")
    first = next((ln for ln in lines if _is_content(ln)), None)
    indent = _indent_of(first) if first is not None else 2
    for path, value in _leaves(block):
        if _get(existing, path) == value:
            continue
        _set_line(lines, 0, len(lines), indent, path, _render_scalar(path, value))
        # a block that was empty or whose first key moved: indentation stays the one detected first
    return lines


def write_publish_block(config_path: Path, block: dict) -> CheckResult:
    """Add or merge the `publish:` block textually; every other line, comments included, stays as it is.

    Inside an existing block only the changed keys are edited (inline comments kept). Refuses (error, nothing
    written) a block it cannot edit safely, and verifies by re-parsing that nothing else changed.
    """
    cid = "publish.setup.write"
    raw = config_path.read_bytes().decode("utf-8") if config_path.is_file() else ""
    nl = "\r\n" if "\r\n" in raw else "\n"
    lines = raw.splitlines(keepends=True)
    located = _locate_block(lines)
    if isinstance(located, str):
        return _err(cid, located)
    try:
        before = yaml.safe_load(raw) if raw.strip() else {}
    except yaml.YAMLError as exc:
        return _err(cid, f"config is not valid YAML, nothing written: {exc}")
    before = before if isinstance(before, dict) else {}
    if located is None:
        prefix = raw if not raw or raw.endswith("\n") else raw + nl
        text = prefix + render_block(block, nl)
    else:
        start, end = located
        existing = before.get("publish")
        try:
            edited = _edit_block(lines[start + 1:end], block, existing if isinstance(existing, dict) else {})
        except _Unsafe as exc:
            return _err(cid, str(exc))
        body = "".join(ln + nl for ln in edited)
        text = "".join(lines[: start + 1]) + body + "".join(lines[end:])
        if not lines[start].endswith("\n"):
            text = "".join(lines[:start]) + lines[start] + nl + body
    try:
        after = yaml.safe_load(text)
    except yaml.YAMLError as exc:
        return _err(cid, f"edit would produce invalid YAML, nothing written: {exc}")
    if not isinstance(after, dict) or after.get("publish") != block or \
            {k: v for k, v in after.items() if k != "publish"} != {k: v for k, v in before.items() if k != "publish"}:
        return _err(cid, "could not edit the config safely, nothing written")
    _atomic_write(config_path, text)
    return CheckResult(cid, CheckStatus.PASSED, "publish block written", str(config_path))
