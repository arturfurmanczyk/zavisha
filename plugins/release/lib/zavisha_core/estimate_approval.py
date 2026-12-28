"""What stops the approval of an estimate, a cost case, a work log, a request for proposal or an offer, whatever its
gate report says."""
from __future__ import annotations

import os
import re
from dataclasses import replace
from pathlib import Path
from typing import Callable

from .artifact import Artifact
from .estimate_spec import ESTIMATE_ARTIFACTS
from .offer_paths import is_offer_path, offer_round
from .results import CheckResult, CheckStatus
from .rfp_paths import round_of as request_round

APPROVAL_ID = "estimate.approval"
WORK_LOG = "work-log"
RFP = "rfp"
OFFER = "offer"
_STOPPING = (CheckStatus.FAILED, CheckStatus.ERROR, CheckStatus.UNVERIFIED)
# Wider than `round_of`: `Estimate-R01.md` with another label is refused too.
_NAME_RE = re.compile(r"(estimate|cost-case)-r[0-9]+\.md")
_REQUEST_NAME_RE = re.compile(r"rfp-r[0-9]+\.md")
# `cost case` counts as `cost-case` with a space in it.
_LABELS = frozenset(ESTIMATE_ARTIFACTS) | {name.replace("-", "") for name in ESTIMATE_ARTIFACTS}
_WORK_LOG_LABELS = frozenset((WORK_LOG, WORK_LOG.replace("-", "")))


def is_estimate_type(art: Artifact) -> bool:
    name = art.meta.get("artifact")
    return isinstance(name, str) and name in ESTIMATE_ARTIFACTS


def _is_work_log(art: Artifact) -> bool:
    return art.meta.get("artifact") == WORK_LOG


def _is_request(art: Artifact) -> bool:
    return art.meta.get("artifact") == RFP


def _is_offer(art: Artifact) -> bool:
    return art.meta.get("artifact") == OFFER


def is_digest_type(art: Artifact) -> bool:
    """True for the types that are checked here and get a digest when they are approved."""
    return is_estimate_type(art) or _is_work_log(art) or _is_request(art) or _is_offer(art)


def _places(path: Path) -> list[tuple[list[str], str]]:
    """(folders, file name) of the path as given and of the file it leads to: a link is judged by both of its names.
    Case is ignored."""
    places = []
    for candidate in (Path(os.path.abspath(path)), Path(path).resolve()):
        *folders, name = (part.casefold() for part in candidate.parts)
        places.append((folders, name))
    return places


def _named_type(path: Path) -> str | None:
    """The type that the name of a file inside `knowledge/estimates/` stands for, else None."""
    for folders, name in _places(path):
        match = _NAME_RE.fullmatch(name)
        if match and ("knowledge", "estimates") in zip(folders, folders[1:]):
            return match.group(1)
    return None


def _named_work_log(path: Path) -> bool:
    """True for a file in `knowledge/work-log/` whose name is a period."""
    for folders, name in _places(path):
        if folders[-2:] != ["knowledge", "work-log"] or not name.endswith(".md"):
            continue
        from .work_log_spec import parse_period  # late: approval loads this module for every type of artifact
        try:
            parse_period(name.removesuffix(".md"))
        except ValueError:
            continue
        return True
    return False


def _named_request(path: Path) -> bool:
    """True for a file in `knowledge/rfps/<slug>/` whose name is a round of a request."""
    return any(folders[-3:-1] == ["knowledge", "rfps"] and _REQUEST_NAME_RE.fullmatch(name)
               for folders, name in _places(path))


def _named_offer(path: Path) -> bool:
    """True for a file in `knowledge/offers/<slug>/` whose name is a version of an offer."""
    return any(folders[-3:-1] == ["knowledge", "offers"] and offer_round(Path(name)) is not None
               for folders, name in _places(path))


def _label_problem(art: Artifact) -> str | None:
    """Why the `artifact` value may hide an estimate, a cost case, a work log, a request or an offer; None when it does
    not."""
    value = art.meta.get("artifact")
    named = _named_type(art.path)
    if named is not None and value != named:
        return f"a file with this name in knowledge/estimates/ must have `artifact: {named}`"
    if value != WORK_LOG and _named_work_log(art.path):
        return f"a file with this name in knowledge/work-log/ must have `artifact: {WORK_LOG}`"
    if value != RFP and _named_request(art.path):
        return f"a file with this name in knowledge/rfps/ must have `artifact: {RFP}`"
    if value != OFFER and _named_offer(art.path):
        return f"a file with this name in knowledge/offers/ must have `artifact: {OFFER}`"
    if isinstance(value, str) and not is_digest_type(art):
        label = "".join(value.split()).casefold()
        if label in _LABELS:
            return f"`artifact` must be written exactly as {' or '.join(ESTIMATE_ARTIFACTS)}"
        if label in _WORK_LOG_LABELS:
            return f"`artifact` must be written exactly as {WORK_LOG}"
        if label == RFP:
            return f"`artifact` must be written exactly as {RFP}"
        if label == OFFER:
            return f"`artifact` must be written exactly as {OFFER}"
    return None


def _in_work_log_folder(path: Path, root: Path) -> bool:
    """True when the file itself, not only a link to it, lies in the folder where the checks look for work logs and
    has a name that they find."""
    from .work_log_spec import FOLDER, is_work_log_path

    folder, path = Path(root) / FOLDER, Path(path).resolve()
    return is_work_log_path(path) and folder.is_dir() and path.parent.samefile(folder)


def _in_request_folder(path: Path, root: Path) -> bool:
    """True when the file itself lies in `knowledge/rfps/<slug>/` of the project and is named as a round."""
    folder, path = Path(root) / "knowledge" / "rfps", Path(path).resolve()
    return request_round(path) is not None and folder.is_dir() and path.parent.parent.samefile(folder)


def _in_offer_folder(path: Path, root: Path) -> bool:
    """True when the file itself lies in `knowledge/offers/<slug>/` of the project and is named as a version."""
    folder, path = Path(root) / "knowledge" / "offers", Path(path).resolve()
    return is_offer_path(path) and folder.is_dir() and path.parent.parent.samefile(folder)


def _guarded(art: Artifact, check: Callable, *args: object) -> object:
    """The outcome of `check`; an exception becomes an error result. Its text may hold a rate, so only its type
    is named."""
    try:
        return check(*args)
    except Exception as exc:  # fail closed: a check that cannot finish has not passed
        return CheckResult(APPROVAL_ID, CheckStatus.ERROR,
                           f"a check could not finish ({type(exc).__name__}), so the file cannot be approved",
                           str(art.path))


def _work_log_outcomes(art: Artifact, root: Path) -> list[object]:
    from . import work_log_checks as checks
    from .estimate_digest import check_frozen
    from .estimate_leaks import check_no_rates
    from .work_log_spec import load_all, load_work_log

    log = _guarded(art, load_work_log, art.path)
    if isinstance(log, CheckResult):
        return [log]
    logs = _guarded(art, load_all, root)
    if isinstance(logs, CheckResult):  # corrections and carried over hours cannot be judged without every log
        return [logs]
    own = art.path.resolve()
    others = [other for other in logs if other.path.resolve() != own]
    return [
        _guarded(art, checks._check_entries, log, others, root),
        _guarded(art, checks._check_hours, log),
        _guarded(art, checks._check_settings, log),
        _guarded(art, checks._check_periods, log, root),
        _guarded(art, checks._check_totals, log, others),
        _guarded(art, check_no_rates, art, root),
        _guarded(art, check_frozen, art),
    ]


def _estimate_outcomes(art: Artifact, root: Path) -> list[object]:
    from . import estimate_checks as checks
    from .estimate_cost_case import check_source
    from .estimate_digest import check_frozen
    from .estimate_leaks import check_no_rates
    from .estimate_spec import PRIVATE_CALCULATION, load_estimate

    if art.meta["artifact"] == "estimate":
        est = _guarded(art, load_estimate, art.path)
        outcomes = [est] if isinstance(est, CheckResult) else [
            _guarded(art, check, est, root)
            for check in (checks._check_confirmed, checks._check_range, checks._check_scenarios, checks._check_totals)]
        if not isinstance(est, CheckResult) and est.past_work:
            outcomes.append(CheckResult(APPROVAL_ID, CheckStatus.FAILED, PRIVATE_CALCULATION, str(art.path)))
    else:
        outcomes = [_guarded(art, check_source, art)]
    return outcomes + [_guarded(art, check_no_rates, art, root), _guarded(art, check_frozen, art)]


def _request_outcomes(art: Artifact, root: Path) -> list[object]:
    """The `rfp.` checks that fail. A check of a request that is `unverified` is a remark and stops nothing."""
    from .config import project_language
    from .rfp_checks import check_request

    rows = _guarded(art, check_request, art, root, _guarded(art, project_language, root))
    if isinstance(rows, CheckResult):
        return [rows]
    return [r for r in rows if r.check_id.startswith(f"{RFP}.") and r.status is not CheckStatus.UNVERIFIED]


def _offer_outcomes(art: Artifact, root: Path) -> list[object]:
    """Every check of the offer: a decision that is missing stops the approval like a wrong one."""
    from .config import project_language
    from .offer_checks import check_offer

    rows = _guarded(art, check_offer, art, root, _guarded(art, project_language, root))
    return [rows] if isinstance(rows, CheckResult) else rows


def approval_problems(art: Artifact, root: Path) -> list[CheckResult]:
    """Everything that stops the approval of a type checked here, as failed results. Other types: empty."""
    if not is_digest_type(art):
        return []
    # The checks are imported inside: approval loads this module for every type of artifact.
    gather = (_work_log_outcomes if _is_work_log(art) else
              _request_outcomes if _is_request(art) else
              _offer_outcomes if _is_offer(art) else _estimate_outcomes)
    outcomes = gather(art, Path(root))
    results = [r for outcome in outcomes for r in (outcome if isinstance(outcome, list) else [outcome])]
    return [replace(r, status=CheckStatus.FAILED) for r in results if r.status in _STOPPING]


def approval_refusals(art: Artifact, root: Path, outside: bool) -> list[CheckResult]:
    """`approval_problems`, and before them a label that hides the type and a file in a place where it cannot be
    checked."""
    problem = _label_problem(art)
    if problem is None and outside and is_estimate_type(art):
        problem = "an estimate or a cost case outside the project root cannot be checked, so it cannot be approved"
    if problem is None and _is_work_log(art):
        if outside:
            problem = "a work log outside the project root cannot be checked, so it cannot be approved"
        elif not _in_work_log_folder(art.path, root):
            problem = "a work log must lie in knowledge/work-log/ of the project"
    if problem is None and _is_request(art):
        if outside:
            problem = "a request outside the project root cannot be checked, so it cannot be approved"
        elif not _in_request_folder(art.path, root):
            problem = "a request must lie in knowledge/rfps/<slug>/ of the project as rfp-r<N>.md"
    if problem is None and _is_offer(art):
        if outside:
            problem = "an offer outside the project root cannot be checked, so it cannot be approved"
        elif not _in_offer_folder(art.path, root):
            problem = "an offer must lie in knowledge/offers/<slug>/ of the project as offer-r<N>.md"
    if problem is not None:
        return [CheckResult(APPROVAL_ID, CheckStatus.FAILED, problem, art.path.as_posix())]
    return approval_problems(art, root)
