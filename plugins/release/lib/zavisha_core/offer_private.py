"""The private file of an offer: `.zavisha/estimate/offers/<slug>-rN.yml`, a file that git must ignore.

It holds the parties, the pricing and the computed prices. None of them leaves this module in a message, a `repr` or
an exception: a message names a line and a rule only, never what stands there.
"""
from __future__ import annotations

import datetime as dt
import hashlib
import hmac
import json
import re
import secrets
from dataclasses import asdict, dataclass, field, fields
from decimal import Decimal
from pathlib import Path
from typing import Callable

import yaml

from .estimate_rates import _write, protected_path
from .estimate_spec import format_number, parse_number
from .results import CheckResult, CheckStatus
from .spec_engine import run_bounded

PRIVATE_REL = ".zavisha/estimate/offers"
PRIVATE_CHECK = "offer.private-file"

_SLUG_RE = re.compile(r"[a-z0-9]+(?:-[a-z0-9]+)*")
_FILE_RE = re.compile(r"(?P<slug>.+)-r(?P<number>[1-9][0-9]*)\.yml")
_AMOUNT_NAME_RE = re.compile(r"[a-z][a-z0-9-]{0,39}")
_KEY_RE = re.compile(r"[0-9a-f]{64}")
_DATE_RE = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}")
_UNCLEAR_RE = re.compile(r"[.,][0-9]{3}$")  # 12.500: twelve and a half, or twelve thousand five hundred


@dataclass(frozen=True)
class Party:
    name: str = field(default="", repr=False)
    address: str = field(default="", repr=False)
    tax_number: str = field(default="", repr=False)
    contact: str = field(default="", repr=False)


@dataclass(frozen=True)
class Settings:
    reserve: Decimal | None = field(default=None, repr=False)
    step: Decimal = field(default=Decimal(1), repr=False)
    own_total: Decimal | None = field(default=None, repr=False)
    own_stages: dict[str, Decimal] = field(default_factory=dict, repr=False)
    cost_set: str = field(default="", repr=False)
    amounts: dict[str, Decimal] = field(default_factory=dict, repr=False)  # named amounts


@dataclass(frozen=True)
class Looked:
    """Digests of what was checked when the finished file was last looked at."""

    text: str = field(repr=False)
    private: str = field(repr=False)
    letterhead: str = field(repr=False)
    code: str = field(repr=False)
    day: dt.date = field(repr=False)


@dataclass(frozen=True)
class PrivateOffer:
    seller: Party = field(default_factory=Party)
    client: Party = field(default_factory=Party)
    settings: Settings = field(default_factory=Settings)
    prices: dict[str, Decimal] = field(default_factory=dict, repr=False)
    letterhead: str = field(default="", repr=False)
    looked: Looked | None = None
    key: str = field(default="", repr=False)


def new_private() -> PrivateOffer:
    return PrivateOffer(key=secrets.token_hex(32))


def private_number(text: str) -> Decimal:
    """A number typed by a person. The error never repeats the text."""
    value = None
    if not _UNCLEAR_RE.search(text.strip()):
        try:
            value = parse_number(text)
        except ValueError:
            pass
    if value is None:  # raised outside `except`: the error of `parse_number` quotes the text
        raise ValueError("not a clear number: write digits, without a point or comma between thousands")
    return value


def private_path(root: Path, slug: str, number: int) -> Path:
    if not _SLUG_RE.fullmatch(slug) or number < 1:
        raise ValueError("not a name and version of an offer")
    return Path(root) / PRIVATE_REL / f"{slug}-r{number}.yml"


# --- seal --------------------------------------------------------------------------------------------

def _canonical(value: object) -> object:
    """One form for every way of writing the same value, so that a saved and read file keeps its seal."""
    if isinstance(value, dict):
        return {key: _canonical(item) for key, item in value.items()}
    if isinstance(value, Decimal):
        return format_number(value)
    if isinstance(value, dt.date):
        return value.isoformat()
    if isinstance(value, str):
        return _clean(value)
    return value


def _clean(text: str) -> str:
    return text.replace("\r\n", "\n").replace("\r", "\n").strip()


def _hmac(value: PrivateOffer, without: tuple[str, ...]) -> str:
    if not _KEY_RE.fullmatch(value.key):
        raise ValueError("the private file has no usable key")
    content = {name: item for name, item in asdict(value).items() if name not in without}
    text = json.dumps(_canonical(content), sort_keys=True, separators=(",", ":"))
    return hmac.new(bytes.fromhex(value.key), text.encode("ascii"), hashlib.sha256).hexdigest()


def seal(value: PrivateOffer) -> str:
    return _hmac(value, ("key",))


def private_digest(value: PrivateOffer) -> str:
    return _hmac(value, ("key", "looked"))


# --- reading -----------------------------------------------------------------------------------------

class _Malformed(Exception):
    """A problem in a private file. The message never repeats a value or a key of the file."""

    def __init__(self, message: str, node: yaml.Node | None = None, line: int | None = None) -> None:
        super().__init__(message)
        self.line = node.start_mark.line + 1 if node is not None else line


def _compose(data: bytes) -> yaml.Node:
    """The YAML tree, so that values are read as written and every problem has a line."""
    problem = None
    try:
        node = yaml.compose(data.decode("utf-8-sig"), Loader=yaml.SafeLoader)
    except UnicodeDecodeError:
        problem = _Malformed("the file is not UTF-8 text")
    except (yaml.YAMLError, ValueError, OverflowError, RecursionError) as exc:  # the original error quotes the file
        mark = getattr(exc, "problem_mark", None)
        problem = _Malformed("the file is not valid YAML", line=mark.line + 1 if mark is not None else None)
    if problem is not None:
        raise problem
    if node is None:  # not an empty offer: the file may have been cut short, and a write would hide that
        raise _Malformed("the file is empty: restore it, or delete it to start again")
    return node


def _empty(node: yaml.Node) -> bool:
    return isinstance(node, yaml.ScalarNode) and (node.tag == "tag:yaml.org,2002:null" or not node.value.strip())


def _mapping(node: yaml.Node | None, where: str, valid: Callable[[str], object],
             rule: str) -> dict[str, yaml.Node]:
    if node is None or _empty(node):
        return {}
    if not isinstance(node, yaml.MappingNode):
        raise _Malformed(f"{where} must be a mapping", node)
    found: dict[str, yaml.Node] = {}
    for key, value in node.value:
        if not isinstance(key, yaml.ScalarNode) or not valid(key.value):
            raise _Malformed(f"{where} has a key that is not allowed: {rule}", key)
        if key.value in found:
            raise _Malformed(f"{where} has a key more than once", key)
        found[key.value] = value
    return found


def _text(node: yaml.Node | None, where: str) -> str:
    if node is None or _empty(node):
        return ""
    if not isinstance(node, yaml.ScalarNode):
        raise _Malformed(f"{where} must be a text", node)
    return _clean(node.value)


def _number(node: yaml.Node | None, where: str, *, zero: bool = False, most: int | None = None) -> Decimal | None:
    """A number above zero (or from zero), at most `most`; None when the field is empty."""
    text = _text(node, where)
    if not text:
        return None
    try:
        value = private_number(text)
    except ValueError:
        value = None
    if value is None or value < 0 or (value == 0 and not zero) or (most is not None and value > most):
        rule = f"from 0 to {most}" if most is not None else "from 0" if zero else "above zero"
        raise _Malformed(f"{where} must be a number {rule}, without a point or comma between thousands", node)
    return value


def _numbers(node: yaml.Node | None, where: str, valid: Callable[[str], object], rule: str, *,
             zero: bool = False) -> dict[str, Decimal]:
    found: dict[str, Decimal] = {}
    for key, value in _mapping(node, where, valid, rule).items():
        number = _number(value, f"{where}, this entry", zero=zero)
        if number is None:
            raise _Malformed(f"{where}: this entry has no number", value)
        found[key] = number
    return found


def _names(cls: type) -> tuple[str, ...]:
    return tuple(f.name for f in fields(cls))


def _record(node: yaml.Node | None, where: str, cls: type) -> dict[str, yaml.Node]:
    known = _names(cls)
    return _mapping(node, where, known.__contains__, f"the keys are {', '.join(known)}")


def _party(node: yaml.Node | None, where: str) -> Party:
    found = _record(node, where, Party)
    return Party(**{name: _text(value, f"{where}, {name}") for name, value in found.items()})


def _settings(node: yaml.Node | None) -> Settings:
    found = _record(node, "settings", Settings)
    step = _number(found.get("step"), "step")
    value = Settings(
        reserve=_number(found.get("reserve"), "reserve", zero=True, most=100),
        step=Decimal(1) if step is None else step,
        own_total=_number(found.get("own_total"), "own_total"),
        own_stages=_numbers(found.get("own_stages"), "own_stages", str.strip, "a stage number"),
        cost_set=_text(found.get("cost_set"), "cost_set"),
        amounts=_numbers(found.get("amounts"), "amounts", _AMOUNT_NAME_RE.fullmatch,
                         "a name has 1 to 40 small letters, digits and '-', and starts with a letter"),
    )
    if value.own_total is not None and value.own_stages:
        raise _Malformed("give own_total or own_stages, not both", found["own_total"])
    return value


def _looked(node: yaml.Node | None) -> Looked | None:
    if node is None or _empty(node):
        return None
    found = _record(node, "looked", Looked)
    texts = {name: _text(found.get(name), f"looked, {name}") for name in _names(Looked)}
    if not all(texts.values()):
        raise _Malformed(f"looked needs {', '.join(texts)}", node)
    day = None
    if _DATE_RE.fullmatch(texts["day"]):
        try:
            day = dt.date.fromisoformat(texts["day"])
        except ValueError:
            pass
    if day is None:
        raise _Malformed("looked, day must be YYYY-MM-DD", found["day"])
    return Looked(**{**texts, "day": day})


def _parse(data: bytes) -> PrivateOffer:
    node = _compose(data)
    top = _record(node, "the file", PrivateOffer)
    key = _text(top.get("key"), "key")
    if not _KEY_RE.fullmatch(key):
        raise _Malformed("key must be the 64 characters the file was made with: restore the file",
                         top.get("key", node))
    return PrivateOffer(
        seller=_party(top.get("seller"), "seller"),
        client=_party(top.get("client"), "client"),
        settings=_settings(top.get("settings")),
        prices=_numbers(top.get("prices"), "prices", str.strip, "a name of a price", zero=True),
        letterhead=_text(top.get("letterhead"), "letterhead"),
        looked=_looked(top.get("looked")),
        key=key,
    )


def load_private(root: Path, slug: str, number: int) -> PrivateOffer | None | CheckResult:
    """The private file of a version; None without a file; an `offer.private-file` error for a malformed one."""
    path = private_path(root, slug, number)
    try:
        return _parse(path.read_bytes())
    except FileNotFoundError:
        return None
    except OSError:
        return CheckResult(PRIVATE_CHECK, CheckStatus.ERROR, "the private file cannot be read", str(path))
    except _Malformed as exc:
        location = f"{path}:{exc.line}" if exc.line else str(path)
        return CheckResult(PRIVATE_CHECK, CheckStatus.ERROR, str(exc), location)


def all_private(root: Path) -> dict[tuple[str, int], PrivateOffer] | CheckResult:
    """Every private file by (slug, version); the error of the first one that cannot be read."""
    folder = Path(root) / PRIVATE_REL
    try:
        names = sorted(p.name for p in folder.iterdir())
    except FileNotFoundError:
        return {}
    except OSError:
        return CheckResult(PRIVATE_CHECK, CheckStatus.ERROR, "the private files cannot be listed", str(folder))
    found: dict[tuple[str, int], PrivateOffer] = {}
    for name in names:
        match = _FILE_RE.fullmatch(name)
        if match is None or not _SLUG_RE.fullmatch(match["slug"]):
            continue
        value = load_private(root, match["slug"], int(match["number"]))
        if isinstance(value, CheckResult):
            return value
        if value is not None:
            found[match["slug"], int(match["number"])] = value
    return found


# --- writing -----------------------------------------------------------------------------------------

_HEAD = ("# Private file of an offer. Git ignores it: keep a copy, like the rates file.\n"
         "# Never paste it into a conversation. Write thousands without a point or comma: 12500 or 12 500,00.\n")
_NOTES = {
    "seller": "# Who makes the offer: name, address, tax number, contact.",
    "client": "# Who gets the offer: the same four fields.",
    "settings": ("# reserve: percent, 0 to 100. step: prices are rounded to it. Give own_total or own_stages\n"
                 "# (by stage number), never both. cost_set: the rate set with own costs.\n"
                 "# amounts: named amounts of the terms, by name."),
    "prices": "# Written by the program. Do not edit.",
    "letterhead": "# Written by the program: the digest of the copied letterhead.",
    "looked": "# Written by the program: the last check of the finished file.",
    "key": "# Made with the file. Never change it: the offer is sealed with it.",
}


def _plain(value: object) -> object:
    """Every value as a text, so that YAML never turns a number into a float or a name into something else."""
    if isinstance(value, dict):
        return {key: _plain(item) for key, item in value.items()}
    if value is None:
        return ""
    if isinstance(value, Decimal):
        text = format_number(value)
        return f"{text}0" if _UNCLEAR_RE.search(text) else text  # 99.125 would read as unclear
    if isinstance(value, dt.date):
        return value.isoformat()
    return value


def _dump(value: PrivateOffer) -> str:
    content = asdict(value)
    parts = [_HEAD]
    for name, note in _NOTES.items():  # `key` last: a file cut short has none and is refused
        if name == "looked" and value.looked is None:
            continue
        parts.append(f"{note}\n" + yaml.safe_dump({name: _plain(content[name])}, sort_keys=False, allow_unicode=True,
                                                  default_flow_style=False, width=1_000_000))
    return "".join(parts)


def save_private(root: Path, slug: str, number: int, value: PrivateOffer,
                 run: Callable = run_bounded) -> list[CheckResult]:
    """Write the private file in one step, only where git ignores it. With any problem the file stays as it was."""
    path = private_path(root, slug, number)
    guard = protected_path(Path(root), f"{PRIVATE_REL}/{path.name}", run)
    if guard.status is not CheckStatus.PASSED:
        return [guard]
    old = load_private(root, slug, number)
    if isinstance(old, CheckResult):
        return [old]
    try:
        text = _dump(value)
        _parse(text.encode("utf-8"))  # never write a file that could not be read back
        _write(path, text)
    except _Malformed as exc:
        return [CheckResult(PRIVATE_CHECK, CheckStatus.FAILED, str(exc), str(path))]
    except (OSError, ValueError):  # a ValueError here may quote a value
        return [CheckResult(PRIVATE_CHECK, CheckStatus.ERROR, "the private file cannot be written", str(path))]
    return [CheckResult(PRIVATE_CHECK, CheckStatus.PASSED, "the private file is saved", str(path))]
