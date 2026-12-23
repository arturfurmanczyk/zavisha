"""The client's look as design tokens: values read from the client's site or files become the starter's tokens.

`prototype/brand/tokens.json` (W3C Design Tokens format) is the one source; `tokens.css`, which replaces the starter's
file in the app, and the generated part of `brand.md` are written from it. Values come from somebody else's page, so
only plain colours, lengths, numbers, font names and shadows get in: nothing that could load a file or break out of a
CSS declaration. Imported by `proto.py`, which puts `lib` on sys.path.
"""
from __future__ import annotations

import json
import re
import shutil
import subprocess
import tempfile
import urllib.parse
from datetime import datetime
from pathlib import Path
from typing import Callable

from zavisha_core import pii
from zavisha_core.prototype import find_browsers
from zavisha_core.results import CheckResult, CheckStatus
from zavisha_core.spec_engine import run_bounded
from zavisha_core.web_address import check_url, record_url, resolve_public

BRAND = "prototype/brand"
METHODS = {"browser": "computed styles read in the browser (approximate: one page, one state)",
           "files": "values read from the client's files"}
DEFAULT = "neutral default, not read"
PAIRS = (("color-text", "color-bg"), ("color-text", "color-surface"), ("color-muted", "color-bg"),
         ("color-primary", "color-bg"), ("color-primary-text", "color-primary"), ("color-danger", "color-bg"))
MIN_CONTRAST = 4.5
START, END = "<!-- generated: start -->", "<!-- generated: end -->"
PLACEHOLDER = "Not looked at."
SHOT_TIMEOUT_S = 60

# token: (kind, neutral default), in the order of templates/app/tokens.css; numbers are the accepted range
TOKENS: dict[str, tuple[str, str]] = {
    "color-bg": ("color", "#ffffff"),
    "color-surface": ("color", "#f5f6f7"),
    "color-text": ("color", "#1f2328"),
    "color-muted": ("color", "#5f6670"),
    "color-border": ("color", "#d0d4d9"),
    "color-primary": ("color", "#3d5a80"),
    "color-primary-text": ("color", "#ffffff"),
    "color-danger": ("color", "#b42318"),
    "font-family": ("fontFamily", 'system-ui, -apple-system, "Segoe UI", Roboto, sans-serif'),
    "font-size-base": ("dimension", "16px"),
    "font-size-small": ("dimension", "0.875rem"),
    "font-size-h1": ("dimension", "1.5rem"),
    "line-height": ("number", "1.5"),
    "space-1": ("dimension", "4px"),
    "space-2": ("dimension", "8px"),
    "space-3": ("dimension", "16px"),
    "space-4": ("dimension", "24px"),
    "space-5": ("dimension", "40px"),
    "radius": ("dimension", "6px"),
    "shadow": ("shadow", "0 1px 2px rgba(0, 0, 0, 0.08)"),
    "content-width": ("dimension", "960px"),
}
_RANGES = {"font-size-base": (12, 24), "font-size-small": (10, 20), "font-size-h1": (16, 96), "content-width": (320, 1920),
           "radius": (0, 9999), "line-height": (1, 2.5)}
_SPACE = (0, 160)
_GENERIC = ("sans-serif", "serif", "monospace", "system-ui", "cursive", "fantasy")

_NUM = r"-?(?:\d{1,6}(?:\.\d{1,20})?|\.\d{1,20})"
_LENGTH_RE = re.compile(rf"({_NUM})(px|rem)")
_HEX_RE = re.compile(r"#(?:[0-9a-f]{3}|[0-9a-f]{6})")
_RGB_RE = re.compile(rf"rgba?\(\s*(\d{{1,3}})\s*[, ]\s*(\d{{1,3}})\s*[, ]\s*(\d{{1,3}})\s*(?:[,/]\s*({_NUM})\s*)?\)")
_FONT_RE = re.compile(r"[^\W_][\w .&+-]{0,60}|-apple-system")
_SOURCE_RE = re.compile(r"(S-\d{3,})(?:#page-\d+)?")
_NOTE_BAD = re.compile(r"[\x00-\x1f|<>`\[\]()!\\]|://")  # nothing Markdown or HTML would act on
_PATH_SAFE = "/%:@-._~$&'()*+,;="


def _r(check_id: str, status: CheckStatus, message: str, location: str | None = None) -> CheckResult:
    return CheckResult(check_id, status, message, location)


def _verdict(check_id: str, problems: list[str], ok: str) -> CheckResult:
    if problems:
        return _r(check_id, CheckStatus.FAILED, "; ".join(problems))
    return _r(check_id, CheckStatus.PASSED, ok)


# --- values: text in, W3C design token value out ---------------------------------------------------------------

def _number(text: str) -> float | int:
    value = round(float(text), 4)
    return int(value) if value == int(value) else value


def _color(text: str) -> dict:
    text = text.strip().lower()
    alpha: float | int = 1
    if _HEX_RE.fullmatch(text):
        digits = text[1:] if len(text) == 7 else "".join(c * 2 for c in text[1:])
        rgb = [int(digits[i:i + 2], 16) for i in (0, 2, 4)]
    elif m := _RGB_RE.fullmatch(text):
        rgb = [int(m.group(i)) for i in (1, 2, 3)]
        alpha = _number(m.group(4) or "1")
        if max(rgb) > 255 or not 0 <= alpha <= 1:
            raise ValueError("a colour part is out of range")
    else:
        raise ValueError("expected a colour as #rrggbb or rgb(r, g, b)")
    value = {"colorSpace": "srgb", "components": [round(c / 255, 4) for c in rgb],
             "hex": "#" + "".join(f"{c:02x}" for c in rgb)}
    return value if alpha == 1 else {**value, "alpha": alpha}


def _dimension(text: str) -> dict:
    text = text.strip().lower()
    m = _LENGTH_RE.fullmatch("0px" if text == "0" else text)
    if not m:
        raise ValueError("expected a length in px or rem")
    return {"value": _number(m.group(1)), "unit": m.group(2)}


def _shadow(text: str) -> dict | list:
    """`none` is an empty list; a list of shadows keeps the first one, enough for a prototype."""
    text = text.strip()
    if text.lower() == "none":
        return []
    first = re.split(r",(?![^(]*\))", text)[0].strip()
    colour = re.search(r"rgba?\([^)]*\)|#[0-9a-fA-F]{3,6}\b", first)
    if not colour:
        raise ValueError("expected a shadow as lengths and one colour, or none")
    rest = (first[:colour.start()] + " " + first[colour.end():]).split()
    inset = "inset" in rest
    lengths = [_dimension(p) for p in rest if p != "inset"]
    if not 2 <= len(lengths) <= 4 or any(abs(_px(d)) > 100 for d in lengths):
        raise ValueError("expected a shadow with two to four lengths up to 100px")
    lengths += [{"value": 0, "unit": "px"}] * (4 - len(lengths))
    value = {"color": _color(colour.group(0)), **dict(zip(("offsetX", "offsetY", "blur", "spread"), lengths))}
    return {**value, "inset": True} if inset else value


def _font_family(text: str) -> list[str]:
    names = [n.strip().strip("\"'").strip() for n in text.split(",")]
    names = list(dict.fromkeys(n for n in names if n))
    if not names or any(not _FONT_RE.fullmatch(n) for n in names):
        raise ValueError("expected font names separated by commas")
    names = names[:12]
    return names if names[-1] in _GENERIC else [*names[:11], "sans-serif"]


def _px(value: dict) -> float:
    return value["value"] * (16 if value["unit"] == "rem" else 1)


def parse(token: str, text: str) -> object:
    """The design token value of `text`, or ValueError. The message never repeats the value."""
    kind = TOKENS[token][0]
    if not isinstance(text, (str, int, float)) or isinstance(text, bool) or len(str(text)) > 400:
        raise ValueError(f"{token}: expected a short text value")
    text = str(text)
    try:
        if kind == "color":
            value = _color(text)
            if "alpha" in value:
                raise ValueError("a see-through colour is not usable here, take the colour as it looks on the page")
            return value
        if kind == "fontFamily":
            return _font_family(text)
        if kind == "shadow":
            return _shadow(text)
        if kind == "number":
            if not re.fullmatch(_NUM, text.strip()):
                raise ValueError("expected a plain number")
            value = size = _number(text)
        else:
            value = _dimension(text)
            size = _px(value)
        low, high = _RANGES.get(token, _SPACE)
        if not low <= size <= high:
            raise ValueError(f"out of range ({low} to {high})")
        return value
    except ValueError as exc:
        raise ValueError(f"{token}: {exc}") from None


def css(token: str, value: object) -> str:
    kind = TOKENS[token][0]
    if kind == "color":
        return value["hex"]
    if kind == "fontFamily":
        return ", ".join(n if re.fullmatch(r"[A-Za-z-]+", n) else f'"{n}"' for n in value)
    if kind == "number":
        return str(value)
    if kind == "dimension":
        return f"{value['value']}{value['unit']}"
    if not value:
        return "none"
    rgb = [int(value["color"]["hex"][i:i + 2], 16) for i in (1, 3, 5)]
    colour = f"rgba({rgb[0]}, {rgb[1]}, {rgb[2]}, {value['color'].get('alpha', 1)})"
    lengths = " ".join(f"{value[k]['value']}{value[k]['unit']}" for k in ("offsetX", "offsetY", "blur", "spread"))
    return f"{'inset ' if value.get('inset') else ''}{lengths} {colour}"


# --- the source and the record ----------------------------------------------------------------------------------

def check_source(root: Path, source: object) -> str:
    """Where the look comes from: the client's address, a registered source, or a file of the project."""
    text = source.strip() if isinstance(source, str) else ""
    if re.match(r"https?://", text, re.IGNORECASE):
        check_url(text)
        parts = urllib.parse.urlsplit(record_url(text, keep_query=False)[0])
        return f"{parts.scheme}://{parts.netloc}{urllib.parse.quote(parts.path, safe=_PATH_SAFE)}"
    if m := _SOURCE_RE.fullmatch(text):
        manifest = Path(root) / "sources" / "manifest.yml"
        if not manifest.is_file() or not re.search(rf"\b{m.group(1)}\b", manifest.read_text(encoding="utf-8")):
            raise ValueError(f"{m.group(1)} is not registered in sources/manifest.yml")
        return text
    base = Path(root).resolve()
    target = (base / text).resolve()
    if not text or not target.is_relative_to(base) or not target.is_file():
        raise ValueError("source: expected an http(s) address, a source id S-NNN or a file of this project")
    relative = target.relative_to(base).as_posix()
    if re.search(r"[\x00-\x1f`]", relative):
        raise ValueError("source: rename the file, its name holds a backtick or a control character")
    if relative.lower().startswith("raw/"):
        raise ValueError("source: files in raw/ are not read; import the file first and give its S-NNN")
    return relative


def _origin(token: str, text: object) -> str:
    text = " ".join(text.split()) if isinstance(text, str) else ""
    if not text or len(text) > 160 or _NOTE_BAD.search(text) or pii.detect(text, [], [], []):
        raise ValueError(f"{token}: 'from' must say in one short plain line where the value was read")
    return text


def _document(tokens: dict[str, tuple[object, str]], record: dict) -> dict:
    doc: dict = {"$description": "The client's look for the prototype. Written by proto.py brand.",
                 "$extensions": {"zavisha": record}}
    for name, (kind, _) in TOKENS.items():
        value, origin = tokens[name]
        if name == "shadow" and not value:  # the format has no "none": a shadow without size and colour
            value = parse(name, "0 0 rgba(0, 0, 0, 0)")
        doc[name] = {"$type": kind, "$value": value, "$description": origin}
    return doc


def load(root: Path) -> tuple[dict[str, tuple[object, str]], dict]:
    """(token -> (value, origin), record) of tokens.json; ValueError when it is not one this script would write."""
    path = Path(root) / BRAND / "tokens.json"
    try:
        doc = json.loads(path.read_text(encoding="utf-8"))
        record = doc["$extensions"]["zavisha"]
        tokens = {}
        for name in TOKENS:
            value, origin = doc[name]["$value"], doc[name]["$description"]
            if parse(name, css(name, value)) != value:
                raise ValueError
            tokens[name] = (value, _origin(name, origin))
        if record["method"] not in METHODS or not re.fullmatch(r"\d{4}-\d{2}-\d{2}", record["date"]) \
                or not re.fullmatch(r"[^\x00-\x1f`]{1,2100}", record["source"]):
            raise ValueError
    except FileNotFoundError:
        raise ValueError(f"{BRAND}/tokens.json does not exist; run `proto.py brand -` first") from None
    except (KeyError, TypeError, ValueError, AttributeError, IndexError):
        raise ValueError(f"{BRAND}/tokens.json was changed by hand or is broken; write it with `proto.py brand -`") from None
    return tokens, record


def render_css(tokens: dict[str, tuple[object, str]]) -> str:
    lines = ["/* The client's look. Written by proto.py brand from tokens.json; change it there, not here. */", ":root {"]
    lines += [f"  --{name}: {css(name, tokens[name][0])};" for name in TOKENS]
    return "\n".join([*lines, "}", ""])


def render_record(tokens: dict[str, tuple[object, str]], record: dict) -> str:
    unread = [n for n in TOKENS if tokens[n][1] == DEFAULT]
    lines = [START, "", f"- Source: `{record['source']}`", f"- Read on: {record['date']}",
             f"- Method: {METHODS[record['method']]}",
             f"- Not read, neutral default used: {', '.join(unread) or 'none'}", "",
             "| Token | Value | Where it was read |", "|---|---|---|"]
    lines += [f"| {n} | `{css(n, tokens[n][0])}` | {tokens[n][1]} |" for n in TOKENS]
    return "\n".join([*lines, "", END])


def _split(text: str) -> tuple[str, str, str]:
    if text.count(START) != 1 or text.count(END) != 1 or text.index(START) > text.index(END):
        raise ValueError(f"{BRAND}/brand.md has lost its generated part markers; restore them or delete the file")
    before, rest = text.split(START)
    generated, after = rest.split(END)
    return before, f"{START}{generated}{END}", after


def write_brand(root: Path, text: str, template: Path, now: datetime) -> list[CheckResult]:
    """Write the brand files from `{source, method, tokens: {name: {value, from}}}`.

    A second call for the same source changes only the tokens it names; another source starts again."""
    try:
        data = json.loads(text)
    except ValueError:
        raise ValueError("standard input is not JSON") from None
    if not isinstance(data, dict) or not isinstance(data.get("tokens"), dict) or not data["tokens"]:
        raise ValueError("expected {source, method, tokens: {name: {value, from}}} with at least one token")
    if data.get("method") not in METHODS:
        raise ValueError(f"method: expected one of {', '.join(METHODS)}")
    source = check_source(root, data.get("source"))
    unknown = sorted(str(n)[:40] for n in set(data["tokens"]) - set(TOKENS))
    if unknown:
        raise ValueError(f"unknown tokens: {', '.join(unknown)}; known: {', '.join(TOKENS)}")

    directory = Path(root) / BRAND
    tokens = {n: (parse(n, default), DEFAULT) for n, (_, default) in TOKENS.items()}
    notes = template
    if (directory / "tokens.json").is_file():
        old, record = load(root)
        if record["source"] == source:
            tokens = old
            notes = directory / "brand.md" if (directory / "brand.md").is_file() else template
    for name, entry in data["tokens"].items():
        if not isinstance(entry, dict):
            raise ValueError(f"{name}: expected {{value, from}}")
        tokens[name] = (parse(name, entry.get("value")), _origin(name, entry.get("from")))

    record = {"source": source, "method": data["method"], "date": now.date().isoformat()}
    before, _, after = _split(notes.read_text(encoding="utf-8"))
    directory.mkdir(parents=True, exist_ok=True)
    document = json.dumps(_document(tokens, record), indent=2, ensure_ascii=False) + "\n"
    (directory / "tokens.json").write_text(document, encoding="utf-8", newline="\n")
    tokens, record = load(root)
    (directory / "tokens.css").write_text(render_css(tokens), encoding="utf-8", newline="\n")
    (directory / "brand.md").write_text(before + render_record(tokens, record) + after, encoding="utf-8",
                                        newline="\n")
    return check_brand(root)


# --- picture of the source --------------------------------------------------------------------------------------

def take_picture(root: Path, browsers: list[Path] | None = None, run: Callable = run_bounded,
                 resolve: Callable = resolve_public) -> list[CheckResult]:
    """A picture of the recorded address, taken with the browser of this machine and an empty profile."""
    cid = "prototype.brand.picture"
    source = load(root)[1]["source"]
    if not source.startswith(("http://", "https://")):
        return [_r(cid, CheckStatus.SKIPPED, "the look comes from a file; name its page in brand.md")]
    address = check_url(source)
    resolve(address.host, address.port)
    by_hand = f"save it by hand as {BRAND}/source.png"
    browsers = find_browsers() if browsers is None else list(browsers)
    with tempfile.TemporaryDirectory(prefix="zavisha-brand-", ignore_cleanup_errors=True) as tmp:
        for i, browser in enumerate(browsers):
            picture = Path(tmp) / f"source-{i}.png"
            command = [str(browser), "--headless=new", "--disable-gpu", "--hide-scrollbars", "--no-first-run",
                       "--disable-extensions", "--disable-sync", f"--user-data-dir={Path(tmp) / f'profile-{i}'}",
                       "--window-size=1280,1600", "--virtual-time-budget=8000", f"--screenshot={picture}", source]
            try:
                run(command, timeout=SHOT_TIMEOUT_S)
            except (subprocess.TimeoutExpired, OSError):
                continue
            if picture.is_file() and picture.stat().st_size:
                shutil.copyfile(picture, Path(root) / BRAND / "source.png")
                return [_r(cid, CheckStatus.PASSED, "source.png (look at it: a cookie window may cover the page)")]
    return [_r(cid, CheckStatus.UNVERIFIED, f"no browser wrote a picture; {by_hand}")]


# --- checks -----------------------------------------------------------------------------------------------------

def _luminance(value: dict) -> float:
    parts = [int(value["hex"][i:i + 2], 16) / 255 for i in (1, 3, 5)]
    r, g, b = (c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4 for c in parts)
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def contrast(a: dict, b: dict) -> float:
    high, low = sorted((_luminance(a), _luminance(b)), reverse=True)
    return (high + 0.05) / (low + 0.05)


def check_brand(root: Path) -> list[CheckResult]:
    directory = Path(root) / BRAND
    try:
        tokens, record = load(root)
    except ValueError as exc:
        return [_r("prototype.brand.tokens", CheckStatus.FAILED, str(exc))]
    read = [n for n in TOKENS if tokens[n][1] != DEFAULT]
    results = [_r("prototype.brand.tokens", CheckStatus.PASSED, f"{len(read)} of {len(TOKENS)} values read")]

    sheet = directory / "tokens.css"
    same = sheet.is_file() and sheet.read_text(encoding="utf-8") == render_css(tokens)
    results.append(_verdict("prototype.brand.css", [] if same else ["tokens.css differs from tokens.json; run "
                   "`proto.py brand -` again with the value to change"], "tokens.css matches tokens.json"))

    low = [f"{a} on {b} is {contrast(tokens[a][0], tokens[b][0]):.1f}:1" for a, b in PAIRS
           if contrast(tokens[a][0], tokens[b][0]) < MIN_CONTRAST]
    results.append(_verdict("prototype.brand.contrast", [f"{p}, needs {MIN_CONTRAST}:1" for p in low],
                            f"text is readable (at least {MIN_CONTRAST}:1)"))

    problems = []
    notes = directory / "brand.md"
    text = notes.read_text(encoding="utf-8") if notes.is_file() else ""
    try:
        if _split(text)[1] != render_record(tokens, record):
            problems.append("the generated part differs from tokens.json")
        if PLACEHOLDER in text:
            problems.append(f"replace every \"{PLACEHOLDER}\"")
    except ValueError as exc:
        problems.append(str(exc))
    if pii.detect(re.sub(re.escape(START) + r".*?" + re.escape(END), "", text, flags=re.DOTALL), [], [], []):
        problems.append("brand.md holds an e-mail address, a phone or an id number; take it out")
    results.append(_verdict("prototype.brand.notes", problems, "brand.md is filled in"))
    return results
