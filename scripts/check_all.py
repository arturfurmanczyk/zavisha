"""Run every repository check: pytest, vendoring drift, i18n lint, skill lint, eval cases.

Usage: python scripts/check_all.py [--no-pytest]
Exit code follows zavisha_core.results.exit_code.
"""
from __future__ import annotations

import importlib.util
import subprocess
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "core"))

from zavisha_core.eval.cases import CaseError, check_case_coverage, load_cases  # noqa: E402
from zavisha_core.i18n import lint_i18n  # noqa: E402
from zavisha_core.paths import DEFAULT_I18N_DIR  # noqa: E402
from zavisha_core.results import CheckResult, CheckStatus, exit_code, format_results  # noqa: E402
from zavisha_core.skill_lint import lint_next_steps, lint_skill, lint_user_commands, repo_commands  # noqa: E402

_spec = importlib.util.spec_from_file_location("sync_core", REPO / "scripts" / "sync_core.py")
sync_core = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(sync_core)

TEMPLATES_DIR = REPO / "plugins" / "zavisha" / "templates" / "knowledge"
ANALYSIS_TEMPLATES_DIR = REPO / "plugins" / "analyst" / "templates" / "analysis"
ARCHITECTURE_TEMPLATES_DIR = REPO / "plugins" / "architect" / "templates" / "architecture"
# every template folder a script writes project files from: their headings and titles need a translation
I18N_TEMPLATE_DIRS = [TEMPLATES_DIR, ANALYSIS_TEMPLATES_DIR, ARCHITECTURE_TEMPLATES_DIR,
                      REPO / "plugins" / "analyst" / "templates" / "knowledge",
                      REPO / "plugins" / "architect" / "templates" / "knowledge",
                      REPO / "plugins" / "architect" / "templates" / "analysis",
                      REPO / "plugins" / "diagram" / "templates" / "diagram",
                      REPO / "plugins" / "zavisha" / "templates" / "change",
                      REPO / "plugins" / "zavisha" / "templates" / "analysis",
                      REPO / "plugins" / "estimate" / "templates" / "estimate",
                      REPO / "plugins" / "estimate" / "templates" / "work-log",
                      REPO / "plugins" / "estimate" / "templates" / "rfp",
                      REPO / "plugins" / "estimate" / "templates" / "offer",
                      REPO / "plugins" / "legal" / "templates" / "analysis",
                      REPO / "plugins" / "release" / "templates" / "analysis"]


def run_pytest() -> list[CheckResult]:
    proc = subprocess.run([sys.executable, "-m", "pytest", "-q"], cwd=REPO, capture_output=True, text=True,
                          encoding="utf-8")
    lines = (proc.stdout or "").strip().splitlines()
    summary = lines[-1] if lines else "no output"
    if proc.returncode == 0:
        return [CheckResult("pytest", CheckStatus.PASSED, summary)]
    return [CheckResult("pytest", CheckStatus.FAILED, summary)]


def skill_dirs() -> list[Path]:
    return sorted(p.parent for p in (REPO / "plugins").glob("*/skills/*/SKILL.md"))


def case_checks(skill_dir: Path) -> list[CheckResult]:
    plugin, skill = skill_dir.parents[1].name, skill_dir.name
    eval_dir = skill_dir.parents[1] / "evals" / skill
    if (plugin, skill) == ("zavisha", "approve"):
        return [CheckResult(f"cases.{plugin}.{skill}", CheckStatus.SKIPPED,
                            "human-only approval; covered by tests/test_approval.py",
                            f"plugins/{plugin}/evals/{skill}")]
    if (plugin, skill) == ("zavisha", "skill-release"):
        return [CheckResult(f"cases.{plugin}.{skill}", CheckStatus.SKIPPED,
                            "human-only release, runs nothing; covered by tests/test_eval_release.py",
                            f"plugins/{plugin}/evals/{skill}")]
    if not any(eval_dir.glob("*/case.yaml")):
        return [CheckResult(f"cases.{plugin}.{skill}", CheckStatus.SKIPPED, "no eval cases yet",
                            f"plugins/{plugin}/evals/{skill}")]
    try:
        cases = load_cases(eval_dir)
    except CaseError as exc:
        return [CheckResult("cases.load", CheckStatus.FAILED, str(exc), f"plugins/{plugin}/evals/{skill}")]
    return check_case_coverage(cases)


def collect(with_pytest: bool = True) -> list[CheckResult]:
    results: list[CheckResult] = []
    if with_pytest:
        results += run_pytest()
    results += sync_core.check(REPO)
    results += lint_i18n(I18N_TEMPLATE_DIRS, DEFAULT_I18N_DIR)
    commands = repo_commands(REPO / "plugins")
    for sd in skill_dirs():
        results += lint_skill(sd)
        results += lint_next_steps(sd, commands)
        results += lint_user_commands(sd)
        results += case_checks(sd)
    return results


def main(argv: list[str] | None = None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    results = collect(with_pytest="--no-pytest" not in argv)
    sys.stdout.write(format_results(results))
    return exit_code(results)


if __name__ == "__main__":
    sys.exit(main())
