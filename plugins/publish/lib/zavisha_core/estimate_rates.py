"""Hourly costs per role: `.zavisha/estimate/rates.yml`, a file that git must ignore.

A rate never leaves this module in a message, a `repr` or an exception. A message names sets, roles and lines only; a
key or a value that breaks a rule is not repeated either, because it may be a rate typed in the wrong place.
"""
from __future__ import annotations

import datetime as dt
import os
import re
import shutil
import tempfile
from collections.abc import Set
from dataclasses import dataclass, field
from decimal import Decimal
from pathlib import Path, PureWindowsPath
from typing import Callable

import yaml

from .estimate_people import is_hour_code, split_code
from .estimate_spec import format_number, parse_number
from .gates import _git
from .results import CheckResult, CheckStatus
from .spec_engine import run_bounded

RATES_REL = ".zavisha/estimate/rates.yml"
GIT_CHECK = "estimate.git-ignored"
RATES_CHECK = "estimate.rates"
AMOUNTS = ("net", "gross")
DEFAULT_AMOUNTS = "net"
NO_DATA = "no data"
_NO_DATA_WORDS = (NO_DATA, "brak danych")
_PROBE = "zavisha-ignore-probe"

_SET_RE = re.compile(r"[a-z0-9][a-z0-9-]{0,39}")
_CURRENCY_RE = re.compile(r"[A-Z]{3}")
_DATE_RE = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}")
_SET_KEYS = ("date", "currency", "amounts", "rates")  # needed; `market: true` marks a set with market rates
_SET_RULE = "a set name has 1 to 40 small letters, digits and '-', and does not start with '-'"
_KEY_RULE = "must be a ROLE- or STK- id or a known specialisation code"
_RATE_RULE = f"must be a number above zero without an exponent, or '{NO_DATA}'"


@dataclass(frozen=True)
class RateSet:
    name: str
    date: dt.date
    currency: str
    amounts: str
    rates: dict[str, Decimal | None] = field(repr=False)  # None: no data
    market: bool = False  # it holds rates taken from the market; the mark goes along when the set is renamed


def rate_of(rate_set: RateSet | None, code: str) -> Decimal | None:
    """The own rate of `code`; for a code with a mode and no own rate, the rate of its base code; else None."""
    if rate_set is None:
        return None
    own = rate_set.rates.get(code)
    return own if own is not None else rate_set.rates.get(split_code(code)[0])


# --- git ---------------------------------------------------------------------------------------------

def protected_path(root: Path, rel: str, run: Callable = run_bounded) -> CheckResult:
    """`passed` only when git is sure to leave `rel` (a file or a folder in the project) out of the repository.

    A path that does not exist yet counts as a file when its name has a suffix, else as a folder.
    """
    name = str(rel).replace("\\", "/")

    def failed(reason: str) -> CheckResult:
        return CheckResult(GIT_CHECK, CheckStatus.FAILED,
                           f"{reason}; run `/zavisha:upgrade`, which makes git ignore this path", name)

    parts = [p for p in name.split("/") if p not in ("", ".")]
    if not parts or ".." in parts or name.startswith("/") or PureWindowsPath(name).drive:
        return failed("the path is not inside the project")
    try:
        base = Path(root).resolve()
        target = base.joinpath(*parts)
        if target.resolve() != target:
            return failed("the path goes through a link")
        folder = target.is_dir() or (not target.exists() and (name.endswith("/") or not target.suffix))
    except (OSError, RuntimeError, ValueError):
        return failed("the path cannot be resolved")

    inside, reason = _git(base, run, "rev-parse", "--is-inside-work-tree")
    if inside is None:
        return failed(reason or "git could not run")
    if inside.returncode != 0 or (inside.stdout or "").strip() != "true":
        return failed("the project is not in a git repository")

    clean = "/".join(parts)
    # icase: where file names ignore case, a file tracked in another case is the same file.
    tracked, reason = _git(base, run, "ls-files", "-z", "--", f":(icase,literal){clean}")
    if tracked is None:
        return failed(reason or "git could not run")
    if tracked.returncode != 0:
        return failed("git cannot list the tracked files")
    if tracked.stdout:
        return failed("git already tracks this path or a file under it: take it out with `git rm --cached`")

    ignored, reason = _git(base, run, "check-ignore", "-q", "--", f"./{clean}/{_PROBE}" if folder else f"./{clean}")
    if ignored is None:
        return failed(reason or "git could not run")
    if ignored.returncode == 1:
        return failed("git does not ignore this path")
    if ignored.returncode != 0:
        return failed("git cannot tell whether it ignores this path")
    return CheckResult(GIT_CHECK, CheckStatus.PASSED, "git ignores this path and tracks nothing in it", name)


# --- reading -----------------------------------------------------------------------------------------

class _Malformed(Exception):
    """A problem in the rates file. The message must never repeat a value or a key that breaks a rule."""

    def __init__(self, message: str, node: yaml.Node | None = None) -> None:
        super().__init__(message)
        self.line = node.start_mark.line + 1 if node is not None else None


def _parse_rate(text: object) -> tuple[bool, Decimal | None]:
    """(valid, rate); the rate is None for `no data`. Never raises: the error would carry the text."""
    if not isinstance(text, str):
        return False, None
    if text.strip().lower() in _NO_DATA_WORDS:
        return True, None
    try:
        value = parse_number(text)
    except ValueError:
        return False, None
    return (True, value) if value > 0 else (False, None)


def _mapping(node: yaml.Node, where: str, valid: Callable[[str], object], rule: str) -> dict[str, yaml.Node]:
    if not isinstance(node, yaml.MappingNode):
        raise _Malformed(f"{where} must be a mapping", node)
    found: dict[str, yaml.Node] = {}
    for key, value in node.value:
        if not isinstance(key, yaml.ScalarNode) or not valid(key.value):
            raise _Malformed(f"{where} has a key that is not allowed: {rule}", key)
        if key.value in found:
            raise _Malformed(f"{where} has the key '{key.value}' more than once", key)
        found[key.value] = value
    return found


def _text(node: yaml.Node) -> str:
    # The text as written, not the YAML value: YAML would turn 150.10 into a float.
    return node.value.strip() if isinstance(node, yaml.ScalarNode) else ""


def _parse_date(text: str) -> dt.date | None:
    try:
        return dt.date.fromisoformat(text) if _DATE_RE.fullmatch(text) else None
    except ValueError:
        return None


def _rate_set(name: str, node: yaml.Node, root: Path) -> RateSet:
    where = f"set '{name}'"
    known = (*_SET_KEYS, "market")
    fields = _mapping(node, where, known.__contains__, f"the keys are {', '.join(known)}")
    for key in _SET_KEYS:
        if key not in fields:
            raise _Malformed(f"{where} has no '{key}'", node)
    date = _parse_date(_text(fields["date"]))
    if date is None:
        raise _Malformed(f"{where}: date must be YYYY-MM-DD", fields["date"])
    currency, amounts = _text(fields["currency"]), _text(fields["amounts"])
    if not _CURRENCY_RE.fullmatch(currency):
        raise _Malformed(f"{where}: currency must be three capital letters", fields["currency"])
    if amounts not in AMOUNTS:
        raise _Malformed(f"{where}: amounts must be {' or '.join(AMOUNTS)}", fields["amounts"])
    if "market" in fields and _text(fields["market"]) != "true":
        raise _Malformed(f"{where}: market can only be true; leave it out otherwise", fields["market"])
    rates: dict[str, Decimal | None] = {}
    for role, value in _mapping(fields["rates"], f"{where}, rates", lambda key: is_hour_code(key, root),
                                f"a key {_KEY_RULE}").items():
        valid, rates[role] = _parse_rate(value.value if isinstance(value, yaml.ScalarNode) else None)
        if not valid:
            raise _Malformed(f"{where}: the rate of {role} {_RATE_RULE}", value)
    return RateSet(name, date, currency, amounts, rates, "market" in fields)


def _parse(data: bytes, root: Path) -> dict[str, RateSet]:
    try:
        node = yaml.compose(data.decode("utf-8-sig"), Loader=yaml.SafeLoader)
    except UnicodeDecodeError:
        raise _Malformed("the file is not UTF-8 text") from None
    except (yaml.YAMLError, ValueError, OverflowError, RecursionError):  # the original error quotes the file
        raise _Malformed("the file is not valid YAML") from None
    if node is None:  # not `no sets`: the file may have been cut short, and a write would hide that
        raise _Malformed("the file is empty: restore it, or delete it to start again")
    top = _mapping(node, "the file", "sets".__eq__, "the only key is 'sets'")
    if "sets" not in top:
        raise _Malformed("the file has no 'sets'", node)
    return {name: _rate_set(name, value, root)
            for name, value in _mapping(top["sets"], "'sets'", _SET_RE.fullmatch, _SET_RULE).items()}


def load_rates(root: Path) -> dict[str, RateSet] | CheckResult:
    """Every rate set by name; an empty dict without a file; an `estimate.rates` error for a malformed file."""
    path = Path(root) / RATES_REL
    try:
        return _parse(path.read_bytes(), Path(root))
    except FileNotFoundError:
        return {}
    except OSError:
        return CheckResult(RATES_CHECK, CheckStatus.ERROR, "the rates file cannot be read", str(path))
    except _Malformed as exc:
        return CheckResult(RATES_CHECK, CheckStatus.ERROR, str(exc), f"{path}:{exc.line}" if exc.line else str(path))


# --- writing -----------------------------------------------------------------------------------------

def _dump(sets: dict[str, RateSet]) -> str:
    return yaml.safe_dump({"sets": {s.name: {
        "date": s.date.isoformat(),
        "currency": s.currency,
        "amounts": s.amounts,
        **({"market": True} if s.market else {}),
        "rates": {role: NO_DATA if rate is None else format_number(rate) for role, rate in s.rates.items()},
    } for s in sets.values()}}, sort_keys=False)


def _write(path: Path, text: str) -> None:
    """Replace the file in one step. The draft lies in a folder that ignores itself, because the project may ignore
    `rates.yml` only, and a draft left by a crash must not be offered to git."""
    path.parent.mkdir(parents=True, exist_ok=True)
    folder = Path(tempfile.mkdtemp(dir=path.parent, prefix=path.name + ".", suffix=".tmp"))
    try:
        (folder / ".gitignore").write_bytes(b"*\n")
        draft = folder / path.name
        draft.write_bytes(text.encode("utf-8"))
        os.replace(draft, path)
    finally:
        shutil.rmtree(folder, ignore_errors=True)


def set_rates(root: Path, set_name: str, values: dict[str, str], now: dt.date, currency: str | None = None,
              amounts: str | None = None, used_sets: Set[str] = frozenset(),
              run: Callable = run_bounded, *, market: bool = False) -> list[CheckResult]:
    """Add rates to a set, or change them. All or nothing: with any problem the file stays as it was.

    A new set gets `net` amounts unless told otherwise. The date of a set is the day of its last change; a set in
    `used_sets` (approved or sent rounds) keeps its date, and only missing or unknown rates can be filled in. The own
    rate of a code with a mode is not missing there when the base code has a rate: that one was used for it.
    `market` marks the set as one with market rates; the mark is never taken off here.
    """
    root = Path(root)
    path = root / RATES_REL
    guard = protected_path(root, RATES_REL, run)
    if guard.status is not CheckStatus.PASSED:
        return [guard]
    sets = load_rates(root)
    if isinstance(sets, CheckResult):
        return [sets]

    def failed(message: str) -> CheckResult:
        return CheckResult(RATES_CHECK, CheckStatus.FAILED, message, str(path))

    if not _SET_RE.fullmatch(set_name):
        return [failed(_SET_RULE)]
    where = f"set '{set_name}'"
    old = sets.get(set_name)
    if old is None and set_name in used_sets:
        return [failed(f"{where} is used by an approved or sent round but is not in the file: restore the file, or "
                       "make a new set")]
    found: list[CheckResult] = []
    if currency is not None and not _CURRENCY_RE.fullmatch(currency):
        found.append(failed(f"{where}: currency must be three capital letters"))
    if amounts is not None and amounts not in AMOUNTS:
        found.append(failed(f"{where}: amounts must be {' or '.join(AMOUNTS)}"))
    if old is None and currency is None:
        found.append(failed(f"{where} is new and needs a currency"))
    if not values and (old is None or (currency is None and amounts is None)):
        found.append(failed(f"{where}: no role was given"))
    new: dict[str, Decimal | None] = {}
    for position, (role, text) in enumerate(values.items(), start=1):
        if not is_hour_code(role, root):
            found.append(failed(f"{where}: the key of entry {position} {_KEY_RULE}"))
            continue
        valid, new[role] = _parse_rate(text)
        if not valid:
            found.append(failed(f"{where}: the rate of {role} {_RATE_RULE}"))
    if found:
        return found

    before = old.rates if old else {}
    added = [r for r in new if r not in before]
    changed = [r for r in new if r in before and new[r] != before[r]]
    day = now.date() if isinstance(now, dt.datetime) else now
    result = RateSet(set_name, day, currency or old.currency, amounts or (old.amounts if old else DEFAULT_AMOUNTS),
                     {**before, **new}, market or (old is not None and old.market))
    if old is not None:
        fields = [n for n in ("currency", "amounts") if getattr(result, n) != getattr(old, n)]
        if set_name in used_sets:
            # The rate that the round was computed with: the own one, or the general one of a code with a mode.
            # An own `no data` leaves the general one in force.
            frozen = [f"the rate of {r}" for r in new
                      if (before.get(r) is not None and new[r] != before[r])
                      or (before.get(r) is None and new[r] is not None and rate_of(old, r) is not None)] + fields
            if frozen:
                return [failed(f"{where} is used by an approved or sent round, so {what} cannot change: make a new set")
                        for what in frozen]
            result = RateSet(set_name, old.date, result.currency, result.amounts, result.rates, result.market)
        if not (added or changed or fields):
            return [CheckResult(RATES_CHECK, CheckStatus.PASSED, f"{where}: nothing to change", str(path))]
        changed += fields
    try:
        _write(path, _dump({**sets, set_name: result}))
    except OSError:
        return [CheckResult(RATES_CHECK, CheckStatus.ERROR, "the rates file cannot be written", str(path))]
    done = [f"{label} {', '.join(names)}" for label, names in (("added", added), ("changed", changed)) if names]
    return [CheckResult(RATES_CHECK, CheckStatus.PASSED, f"{where}: {'; '.join(done)}", str(path))]
