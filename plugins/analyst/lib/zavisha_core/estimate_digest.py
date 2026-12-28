"""The digest of a finished round: recorded when it is sent, so that every later change is noticed."""
from __future__ import annotations

import hashlib
import json
from datetime import datetime
from pathlib import Path

from .artifact import Artifact, parse_text
from .estimate_spec import ESTIMATE_ARTIFACTS
from .estimate_tables import write_text
from .results import CheckResult, CheckStatus

# Keys that approval and sending write; they are not part of the content of a round.
_UNDIGESTED = ("status", "version", "verified_by", "digest", "sent")
_SENT_ID = "estimate.sent"


def _lf(text: str) -> str:
    return text.replace("\r\n", "\n").replace("\r", "\n")


def _plain(value: object) -> object:
    """The same value with text keys, so that keys of mixed YAML types can be sorted."""
    if isinstance(value, dict):
        return {str(k): _plain(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_plain(v) for v in value]
    return value


def content_digest(art: Artifact) -> str:
    """SHA-256 (hex) of the frontmatter as sorted JSON and of the body with LF line endings."""
    meta = {k: v for k, v in art.meta.items() if k not in _UNDIGESTED}
    front = json.dumps(_plain(meta), sort_keys=True, default=str, ensure_ascii=False)
    return hashlib.sha256(f"{front}\n{_lf(art.body)}".encode("utf-8")).hexdigest()


def _recorded(art: Artifact) -> str:
    value = art.meta.get("digest")
    return "" if value is None else str(value).strip()


def _status(art: Artifact) -> str:
    return str(art.meta.get("status", "")).strip()


def is_frozen(art: Artifact) -> bool:
    """True when the round is approved or carries a digest; such a file is not changed."""
    return _status(art) == "approved" or bool(_recorded(art))


def set_meta(text: str, key: str, value: str) -> str:
    """`text` with the top-level frontmatter line `key: value` set or added. `value` is written as given.

    Everything else, line endings included, is kept. Raises ValueError when there is no frontmatter."""
    lines = text.splitlines(keepends=True)
    if not lines or lines[0].lstrip("\ufeff").strip() != "---":
        raise ValueError("missing frontmatter")
    end = next((i for i in range(1, len(lines)) if lines[i].strip() == "---"), None)
    if end is None:
        raise ValueError("unterminated frontmatter")
    line = f"{key}: {value}"
    for i in range(1, end):
        name, colon, _ = lines[i].partition(":")
        if colon and name.rstrip() == key:
            lines[i] = line + lines[i][len(lines[i].rstrip("\r\n")):]
            return "".join(lines)
    nl = "\r\n" if "\r\n" in text else "\n"
    lines.insert(end, line + nl)
    return "".join(lines)


def mark_sent(path: Path, now: datetime) -> list[CheckResult]:
    """Write `sent` and `digest` into a draft round. An approved or already marked round is left untouched."""
    path = Path(path)

    check_id = _SENT_ID

    def result(status: CheckStatus, message: str) -> list[CheckResult]:
        return [CheckResult(check_id, status, message, str(path))]

    try:
        text = path.read_bytes().decode("utf-8")
    except (OSError, UnicodeDecodeError) as exc:
        return result(CheckStatus.ERROR, f"cannot read artifact: {exc}")
    art = parse_text(text, path)
    if isinstance(art, CheckResult):
        return [art]
    name = art.meta.get("artifact")
    if not isinstance(name, str) or (name not in ESTIMATE_ARTIFACTS and name != "offer"):
        return result(CheckStatus.FAILED, "only an estimate or a cost case is marked as sent")
    if name == "offer":
        check_id = "offer.sent"
    if is_frozen(art):
        round_word = "version" if name == "offer" else "round"
        return result(CheckStatus.SKIPPED, f"the {round_word} is approved or already marked; left untouched")
    if _status(art) != "draft":
        return result(CheckStatus.FAILED, "only a draft is marked as sent")
    digest = content_digest(art)
    edited = set_meta(set_meta(text, "sent", now.date().isoformat()), "digest", f'"{digest}"')
    check = parse_text(edited, path)
    if isinstance(check, CheckResult) or _recorded(check) != digest or content_digest(check) != digest:
        return result(CheckStatus.ERROR, "the frontmatter cannot be edited safely; file left untouched")
    write_text(path, edited)
    return result(CheckStatus.PASSED, "marked as sent")


def check_frozen(art: Artifact) -> list[CheckResult]:
    """`estimate.frozen`, `work-log.frozen` for a work log, `rfp.frozen` for a request or `offer.frozen` for an offer:
    an approved or sent file still matches its recorded digest."""
    if art.meta.get("artifact") == "work-log":
        check_id = "work-log.frozen"
        no_digest = "the period is closed but has no digest"
        still_open = "an open period has no digest"
        differs = "the file differs from its recorded digest; a correction is an entry in the next period"
    elif art.meta.get("artifact") == "rfp":
        check_id = "rfp.frozen"
        no_digest = "the round is approved but has no digest"
        still_open = "a draft has no digest"
        differs = "the file differs from its recorded digest; make a new round with /estimate:rfp"
    elif art.meta.get("artifact") == "offer":
        check_id = "offer.frozen"
        no_digest = "the version is approved but has no digest"
        still_open = "a draft that was not sent has no digest"
        differs = "the file differs from its recorded digest; make a new version with /estimate:offer"
    else:
        check_id = "estimate.frozen"
        no_digest = "the round is approved but has no digest"
        still_open = "a draft that was not sent has no digest"
        differs = "the file differs from its recorded digest; make a new round with /estimate:revise"

    def result(status: CheckStatus, message: str) -> list[CheckResult]:
        return [CheckResult(check_id, status, message, str(art.path))]

    recorded = _recorded(art)
    if not recorded:
        if _status(art) == "approved":
            return result(CheckStatus.FAILED, no_digest)
        return result(CheckStatus.SKIPPED, still_open)
    if recorded != content_digest(art):
        return result(CheckStatus.FAILED, differs)
    return result(CheckStatus.PASSED, "the file matches its digest")
