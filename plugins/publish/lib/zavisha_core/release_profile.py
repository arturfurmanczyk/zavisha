"""The release profile (.zavisha/release.yml): read it, check it, hash it and tell whether the time is in the window.

No message repeats a value of the file: a value may be a secret. A message names the field."""
from __future__ import annotations

import json
import re
from dataclasses import asdict
from datetime import date, datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import jsonschema
import yaml

from . import release_spec as spec
from .canonical_json import arguments_sha
from .results import CheckResult, CheckStatus

CHECK_ID = "release.profile"
_NAME = spec.PROFILE_PATH.as_posix()
_LOGIN_URL_RE = re.compile(r"[A-Za-z][A-Za-z0-9+.-]*://[^\s/?#\\]*@")
_PLAIN_KEY_RE = re.compile(r"[A-Za-z0-9_.-]{1,40}")
_PROGRAM_SUFFIXES = (".exe", ".cmd", ".bat")
_TYPES = {"object": "a mapping", "array": "a list", "string": "text", "integer": "a whole number",
          "boolean": "true or false", "null": "empty"}


class _Loader(yaml.SafeLoader):
    """SafeLoader that leaves dates as text, so a date needs no quotes and an impossible one does not crash."""


_Loader.yaml_implicit_resolvers = {
    first: [(tag, regexp) for tag, regexp in resolvers if tag != "tag:yaml.org,2002:timestamp"]
    for first, resolvers in yaml.SafeLoader.yaml_implicit_resolvers.items()
}


def load(root: Path) -> spec.Profile:
    """The profile of the project. A date in the future is left to `check`: `load` reads no clock."""
    data, problems = _read(Path(root), None)
    if problems:
        raise spec.ReleaseError(CHECK_ID, problems[0])
    return _build(data)


def check(root: Path, today: date | None = None) -> list[CheckResult]:
    """Every problem of the profile, one row each; one `passed` row when there are none."""
    location = str(Path(root) / spec.PROFILE_PATH)
    _, problems = _read(Path(root), today or date.today())
    if not problems:
        return [CheckResult(CHECK_ID, CheckStatus.PASSED, "the release profile is complete", location)]
    return [CheckResult(CHECK_ID, CheckStatus.FAILED, message, location) for message in problems]


def digest(profile: spec.Profile) -> str:
    return arguments_sha(asdict(profile))


def in_window(profile: spec.Profile, now: datetime) -> bool:
    """Start inclusive, end exclusive, to the minute, in the zone of the window."""
    if now.utcoffset() is None:
        raise ValueError("the time needs a zone")
    window = profile.window
    if window is None:
        return True
    local = now.astimezone(ZoneInfo(window.zone))
    return spec.DAYS[local.weekday()] in window.days and window.start <= local.strftime("%H:%M") < window.end


# --- reading -----------------------------------------------------------------------------------------

def _read(root: Path, today: date | None) -> tuple[object, list[str]]:
    """The parsed file and its problems; without `today` a date in the future is not looked for."""
    try:
        text = (root / spec.PROFILE_PATH).read_bytes().decode("utf-8-sig")
    except FileNotFoundError:
        return None, [f"{_NAME} is missing"]
    except OSError:
        return None, [f"{_NAME} cannot be read"]
    except UnicodeDecodeError:
        return None, [f"{_NAME} is not UTF-8 text"]
    try:
        node = yaml.compose(text, Loader=_Loader)
        duplicates = _duplicate_keys(node)
        if duplicates:
            return None, duplicates
        data = yaml.load(text, Loader=_Loader)  # noqa: S506 - a SafeLoader subclass
    except yaml.MarkedYAMLError as exc:  # its text quotes the file
        line = f" (line {exc.problem_mark.line + 1})" if exc.problem_mark else ""
        return None, [f"{_NAME} is not valid YAML{line}"]
    except Exception:  # noqa: BLE001 - PyYAML lets many kinds through, e.g. IndexError for `!!float ''`
        return None, [f"{_NAME} is not valid YAML"]
    if data is None:
        return None, [f"{_NAME} is empty"]
    if not isinstance(data, dict):
        return None, [f"{_NAME} must be a mapping at the top level"]
    _bare_off(data)
    problems = _schema_problems(data) + _text_problems(data) + _rule_problems(data, today)
    return data, list(dict.fromkeys(problems))


def _duplicate_keys(node: yaml.Node | None) -> list[str]:
    """Keys written twice in one mapping. Looked for in the nodes: a merge key (`<<`) may repeat a key on purpose."""
    found: list[str] = []
    seen: set[int] = set()
    queue = [node]
    while queue:
        current = queue.pop(0)
        if current is None or id(current) in seen:
            continue
        seen.add(id(current))
        if isinstance(current, yaml.SequenceNode):
            queue.extend(current.value)
        elif isinstance(current, yaml.MappingNode):
            keys: set[tuple[str, str]] = set()
            for key, value in current.value:
                if isinstance(key, yaml.ScalarNode):
                    if (key.tag, key.value) in keys:
                        found.append(f"{_key(key.value)}: the key is written twice "
                                     f"(line {key.start_mark.line + 1})")
                    keys.add((key.tag, key.value))
                queue.append(value)
    return found


def _bare_off(data: dict) -> None:
    """YAML 1.1 reads a bare `off` as false."""
    scan = data.get("scan")
    if isinstance(scan, dict):
        for key, value in scan.items():
            if value is False:
                scan[key] = "off"


def _key(key: object) -> str:
    """A key for a message; one that does not look like a field name may be anything, so it is not shown."""
    return key if isinstance(key, str) and _PLAIN_KEY_RE.fullmatch(key) else "<key>"


def _field(path: list) -> str:
    name = ""
    for part in path:
        if isinstance(part, int):
            name += f"[{part}]"
        else:
            name += f".{_key(part)}" if name else _key(part)
    return name


# --- the schema --------------------------------------------------------------------------------------

def _schema_problems(data: dict) -> list[str]:
    schema = json.loads(spec.SCHEMA_PATH.read_text(encoding="utf-8"))
    patterns = {
        schema["$defs"]["id"]["pattern"]: "may hold only small letters, digits and '-'",
        schema["$defs"]["time"]["pattern"]: "must be a time HH:MM",
        schema["$defs"]["text"]["pattern"]: "must not be empty",
        schema["properties"]["health"]["items"]["properties"]["url"]["pattern"]:
            "must start with http:// or https://",
        schema["properties"]["backup"]["properties"]["last_restore_test"]["pattern"]: "must be a date YYYY-MM-DD",
    }
    found: list[tuple[list[int], str]] = []
    for error in jsonschema.Draft202012Validator(schema).iter_errors(data):
        path = list(error.absolute_path)
        if error.validator == "required":
            found += [(_position(data, path + [name]), f"{_field(path + [name])}: is missing")
                      for name in error.validator_value if name not in error.instance]
        elif error.validator == "additionalProperties":
            found += [(_position(data, path + [name]), f"{_field(path + [name])}: unknown field")
                      for name in error.instance if name not in error.schema["properties"]]
        else:
            found.append((_position(data, path), f"{_field(path)}: {_reason(error, patterns)}"))
    return [message for _, message in sorted(found, key=lambda item: item[0])]


def _reason(error: jsonschema.ValidationError, patterns: dict[str, str]) -> str:
    """Why a value is wrong, built from the schema only: the message of jsonschema repeats the value."""
    rule, limit = error.validator, error.validator_value
    if rule == "type":
        kinds = limit if isinstance(limit, list) else [limit]
        return "must be " + " or ".join(_TYPES.get(kind, kind) for kind in kinds)
    if rule == "enum":
        return "must be one of: " + ", ".join(map(str, limit))
    if rule == "const":
        return f"must be {limit}"
    if rule == "pattern":
        return patterns.get(limit, "has a wrong form")
    if rule == "minItems":
        return "must not be an empty list"
    if rule == "uniqueItems":
        return "must not repeat a value"
    if rule == "minimum":
        return f"must be at least {limit}"
    if rule == "maximum":
        return f"must be at most {limit}"
    return "is not valid"


def _position(data: object, path: list) -> list[int]:
    """Where a field stands in the file, to list the problems from the top; a missing field stands at the end."""
    position = []
    for part in path:
        if isinstance(data, dict):
            position.append(list(data).index(part) if part in data else len(data))
            data = data.get(part)
        elif isinstance(data, list):
            position.append(part)
            data = data[part]
    return position


# --- rules beyond the schema -------------------------------------------------------------------------

def _texts(data: object):
    """Every text of the file, keys included, with its field name."""
    seen: set[int] = set()

    def walk(value: object, path: list):
        if isinstance(value, str):
            yield _field(path), value
        elif isinstance(value, (dict, list)) and id(value) not in seen:  # an alias may point at its own parent
            seen.add(id(value))
            if isinstance(value, dict):
                for key, child in value.items():
                    if isinstance(key, str):
                        yield _field(path + [key]), key
                    yield from walk(child, path + [key])
            else:
                for index, child in enumerate(value):
                    yield from walk(child, path + [index])

    yield from walk(data, [])


def _text_problems(data: dict) -> list[str]:
    found = []
    for field, text in _texts(data):
        if _LOGIN_URL_RE.search(text):
            found.append(f"{field}: a URL with a user name or password is not allowed here")
        if any("\ud800" <= char <= "\udfff" for char in text):
            found.append(f"{field}: holds a character that is not valid text")
    return found


def _items(data: object, key: str) -> list[tuple[int, dict]]:
    """The mappings of a list, with their places; what has another shape is a problem the schema reports."""
    value = data.get(key) if isinstance(data, dict) else None
    return [(i, item) for i, item in enumerate(value) if isinstance(item, dict)] if isinstance(value, list) else []


def _mapping(data: dict, key: str) -> dict:
    value = data.get(key)
    return value if isinstance(value, dict) else {}


def _rule_problems(data: dict, today: date | None) -> list[str]:
    return (_id_problems(data) + _program_problems(data) + _backup_problems(data, today)
            + _window_problems(_mapping(data, "window")))


def _id_problems(data: dict) -> list[str]:
    found = []
    for key in ("tests", "steps", "rollback", "health"):
        ids: set[str] = set()
        for index, item in _items(data, key):
            value = item.get("id")
            if not isinstance(value, str):
                continue
            if value != value.strip():  # `$` of the schema pattern lets a last line break through
                found.append(f"{key}[{index}].id: may hold only small letters, digits and '-'")
            if value in ids:
                found.append(f"{key}[{index}].id: this id is used twice")
            ids.add(value)
    return found


def _program_problems(data: dict) -> list[str]:
    found = []
    for index, test in _items(data, "tests"):
        run = test.get("run")
        if not (isinstance(run, list) and run and all(isinstance(part, str) for part in run)):
            continue
        name = re.split(r"[/\\]", run[0])[-1].strip().rstrip(". ").lower()
        for suffix in _PROGRAM_SUFFIXES:
            name = name.removesuffix(suffix)
        arguments = {part.lower() for part in run[1:]}
        pushes = name in ("docker", "docker-compose") and arguments & {"push", "--push", "--push=true"}
        if name in spec.FORBIDDEN_PROGRAMS or pushes:
            found.append(f"tests[{index}].run[0]: a test must not start this program: "
                         "tests must not become a way to production")
    return found


def _backup_problems(data: dict, today: date | None) -> list[str]:
    backup = _mapping(data, "backup")
    found = []
    step = backup.get("step")
    if isinstance(step, str) and step not in {item.get("id") for _, item in _items(data, "steps")
                                              if isinstance(item.get("id"), str)}:
        found.append("backup.step: names no step of `steps`")
    tested = backup.get("last_restore_test")
    if isinstance(tested, str):
        try:
            day = date.fromisoformat(tested)
        except ValueError:
            found.append("backup.last_restore_test: is not a real date (YYYY-MM-DD)")
        else:
            if today is not None and day > today:
                found.append("backup.last_restore_test: the date is in the future")
    return found


def _window_problems(window: dict) -> list[str]:
    found = []
    times = [window.get("from"), window.get("to")]
    if all(isinstance(t, str) and re.fullmatch(r"\d\d:\d\d", t) for t in times):
        if times[0] >= times[1]:
            found.append("window.to: must be later than window.from")
    else:
        found += [f"window.{key}: must be a time HH:MM" for key, t in zip(("from", "to"), times)
                  if isinstance(t, str) and t.endswith("\n")]
    zone = window.get("zone")
    if isinstance(zone, str):
        try:
            ZoneInfo(zone)
        except (KeyError, ValueError, OSError):  # unknown, not a zone name, or a folder of the zone data
            found.append("window.zone: unknown time zone (on Windows, check that the `tzdata` package is installed)")
    return found


# --- building ----------------------------------------------------------------------------------------

def _build(data: dict) -> spec.Profile:
    """The dataclasses of a file without problems; `int` because the schema lets `30.0` through."""
    window, backup, scan = data.get("window"), data.get("backup"), data.get("scan", {})
    return spec.Profile(
        source_ref=data["source_ref"],
        tests=tuple(spec.TestCommand(t["id"], tuple(t["run"]), int(t.get("timeout_min", 30))) for t in data["tests"]),
        steps=tuple(spec.Step(**s) for s in data["steps"]),
        rollback=tuple(spec.Step(**s) for s in data["rollback"]),
        health=tuple(spec.Health(h["id"], h["url"], int(h.get("status", 200)), h.get("contains"))
                     for h in data["health"]),
        migrations=tuple(data.get("migrations", ())),
        window=None if window is None else spec.Window(
            tuple(window["days"]), window["from"], window["to"], window["zone"]),
        backup=None if backup is None else spec.Backup(
            backup["step"], backup["last_restore_test"], int(backup.get("max_age_days", 90))),
        scan_secrets=scan.get("secrets", "auto"),
        scan_dependencies=scan.get("dependencies", "auto"),
    )
