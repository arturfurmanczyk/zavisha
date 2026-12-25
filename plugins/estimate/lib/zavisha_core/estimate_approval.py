"""What stops the approval of an estimate or a cost case, whatever its gate report says."""
from __future__ import annotations

import os
import re
from dataclasses import replace
from pathlib import Path
from typing import Callable

from .artifact import Artifact
from .estimate_spec import ESTIMATE_ARTIFACTS
from .results import CheckResult, CheckStatus

APPROVAL_ID = "estimate.approval"
_STOPPING = (CheckStatus.FAILED, CheckStatus.ERROR, CheckStatus.UNVERIFIED)
# Wider than `round_of`: `Estimate-R01.md` with another label is refused too.
_NAME_RE = re.compile(r"(estimate|cost-case)-r[0-9]+\.md")
# `cost case` counts as `cost-case` with a space in it.
_LABELS = frozenset(ESTIMATE_ARTIFACTS) | {name.replace("-", "") for name in ESTIMATE_ARTIFACTS}


def is_estimate_type(art: Artifact) -> bool:
    name = art.meta.get("artifact")
    return isinstance(name, str) and name in ESTIMATE_ARTIFACTS


def _named_type(path: Path) -> str | None:
    """The type that the name of a file inside `knowledge/estimates/` stands for, else None. Case is ignored."""
    for candidate in (Path(os.path.abspath(path)), Path(path).resolve()):  # a link is judged by both of its names
        *folders, name = (part.casefold() for part in candidate.parts)
        match = _NAME_RE.fullmatch(name)
        if match and ("knowledge", "estimates") in zip(folders, folders[1:]):
            return match.group(1)
    return None


def _label_problem(art: Artifact) -> str | None:
    """Why the `artifact` value may hide an estimate or a cost case; None when it does not."""
    value = art.meta.get("artifact")
    named = _named_type(art.path)
    if named is not None and value != named:
        return f"a file with this name in knowledge/estimates/ must have `artifact: {named}`"
    if isinstance(value, str) and not is_estimate_type(art) and "".join(value.split()).casefold() in _LABELS:
        return f"`artifact` must be written exactly as {' or '.join(ESTIMATE_ARTIFACTS)}"
    return None


def _guarded(art: Artifact, check: Callable, *args: object) -> object:
    """The outcome of `check`; an exception becomes an error result. Its text may hold a rate, so only its type
    is named."""
    try:
        return check(*args)
    except Exception as exc:  # fail closed: a check that cannot finish has not passed
        return CheckResult(APPROVAL_ID, CheckStatus.ERROR,
                           f"a check could not finish ({type(exc).__name__}), so the file cannot be approved",
                           str(art.path))


def approval_problems(art: Artifact, root: Path) -> list[CheckResult]:
    """Everything that stops the approval of an estimate or a cost case, as failed results. Other types: empty."""
    if not is_estimate_type(art):
        return []
    from . import estimate_checks as checks  # late: approval loads this module for every type of artifact
    from .estimate_cost_case import check_source
    from .estimate_digest import check_frozen
    from .estimate_leaks import check_no_rates
    from .estimate_spec import PRIVATE_CALCULATION, load_estimate

    root = Path(root)
    if art.meta["artifact"] == "estimate":
        est = _guarded(art, load_estimate, art.path)
        outcomes = [est] if isinstance(est, CheckResult) else [
            _guarded(art, check, est, root)
            for check in (checks._check_confirmed, checks._check_range, checks._check_totals)]
        if not isinstance(est, CheckResult) and est.past_work:
            outcomes.append(CheckResult(APPROVAL_ID, CheckStatus.FAILED, PRIVATE_CALCULATION, str(art.path)))
    else:
        outcomes = [_guarded(art, check_source, art)]
    outcomes += [_guarded(art, check_no_rates, art, root), _guarded(art, check_frozen, art)]
    results = [r for outcome in outcomes for r in (outcome if isinstance(outcome, list) else [outcome])]
    return [replace(r, status=CheckStatus.FAILED) for r in results if r.status in _STOPPING]


def approval_refusals(art: Artifact, root: Path, outside: bool) -> list[CheckResult]:
    """`approval_problems`, and before them a label that hides the type and a file outside the project root."""
    problem = _label_problem(art)
    if problem is None and outside and is_estimate_type(art):
        problem = "an estimate or a cost case outside the project root cannot be checked, so it cannot be approved"
    if problem is not None:
        return [CheckResult(APPROVAL_ID, CheckStatus.FAILED, problem, art.path.as_posix())]
    return approval_problems(art, root)
