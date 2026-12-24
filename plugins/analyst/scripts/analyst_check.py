# /// script
# requires-python = ">=3.11"
# dependencies = ["pyyaml>=6", "jsonschema>=4"]
# ///
"""Check analysis artifacts: uv run --script analyst_check.py [PATHS...] [--root PATH]

Runs the deterministic analysis checks (sections, inputs, quotes against sources/, and the checks of each
artifact type) without the zavisha plugin. Without PATHS it checks every artifact under knowledge/analysis/.
A named knowledge layer file (knowledge/product.md, domain.md or architecture.md, which has no `artifact:`
field) runs the knowledge-base lint (`lint_knowledge`) instead, once per invocation.
Without PATHS it also checks the rows of knowledge/product.md and domain.md that cite a reference source
(`analysis.reference-as-source`) or rest on law or on a lawyer's answer (`legal.law-as-source`, `legal.decision`).
A diagram host (a process model, and `knowledge/domain.md` when named) is drawn after its own checks pass: the generated files and
its generated section (`diagram_host.render_host`), unless `diagrams.sections` is `off`;
`diagram.section-current` follows.
Project root: --root, else $CLAUDE_PROJECT_DIR, else the current directory.
Exit codes: 0 all passed, 1 a check failed, 2 unverified or error.
"""
from __future__ import annotations

import argparse
import os
import sys
from datetime import date
from pathlib import Path

PLUGIN = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PLUGIN / "lib"))

from zavisha_core.analysis_checks import check_artifact  # noqa: E402
from zavisha_core.analysis_spec import artifact_type  # noqa: E402
from zavisha_core.artifact import parse_artifact  # noqa: E402
from zavisha_core.knowledge_checks import LAYER_FILES, knowledge_legal_rows, lint_knowledge  # noqa: E402
from zavisha_core.config import ConfigError, load_config  # noqa: E402
from zavisha_core.diagram_host import checked_and_drawn, host_type, located_in  # noqa: E402
from zavisha_core.reference_checks import knowledge_reference_rows  # noqa: E402
from zavisha_core.results import CheckResult, CheckStatus, exit_code, format_results  # noqa: E402


def _language(root: Path) -> str:
    try:
        return load_config(root).language
    except ConfigError:
        return "en"


def run(root: Path, paths: list[Path] | None = None) -> list[CheckResult]:
    root = Path(root)
    explicit = bool(paths)
    if not paths:
        base = root / "knowledge" / "analysis"
        paths = sorted(base.rglob("*.md")) if base.is_dir() else []
    lang = _language(root)
    results: list[CheckResult] = []
    lint: list[CheckResult] | None = None
    layers: set[Path] = set()  # layer files named so far: each is linted and drawn once
    for path in paths:
        path = Path(path)
        if not path.is_file():
            results.append(CheckResult("analysis.file", CheckStatus.ERROR, "file not found", str(path)))
            continue
        art = parse_artifact(path)
        if (explicit and path.stem in LAYER_FILES and path.suffix == ".md"
                and path.resolve().parent == (root / "knowledge").resolve()
                and not isinstance(art, CheckResult) and artifact_type(art) is None
                and not art.meta.get("artifact")):
            if path.resolve() in layers:
                continue
            layers.add(path.resolve())
            if lint is None:
                lint = lint_knowledge(root, date.today())
                results += lint
            if host_type(art) == "domain":  # domain.md hosts the domain diagrams: drawn after its own lint passes
                own = [r for r in lint if located_in(r, path)]
                results += [r for r in checked_and_drawn(art, root, lambda a: own) if r not in own]
        elif isinstance(art, CheckResult):
            results.append(art)
        elif artifact_type(art) is None:
            if explicit:
                results.append(CheckResult("analysis.type", CheckStatus.ERROR,
                                           "not an analysis artifact (no known `artifact:` field)", str(path)))
        else:
            results += checked_and_drawn(art, root, lambda a: check_artifact(a, root, lang, diagram_section=False))
    if not explicit:
        results += knowledge_reference_rows(root)
        results += knowledge_legal_rows(root)
    # `legal.decision` reads the reasons of the flag register for every file: report each row once
    return [r for i, r in enumerate(results) if r.check_id != "legal.decision" or r not in results[:i]]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Check analysis artifacts.")
    parser.add_argument("paths", nargs="*", help="artifact files (default: all under knowledge/analysis/)")
    parser.add_argument("--root", default=None, help="project root (default: $CLAUDE_PROJECT_DIR or cwd)")
    args = parser.parse_args(argv)
    root = Path(args.root or os.environ.get("CLAUDE_PROJECT_DIR") or Path.cwd())
    results = run(root, [Path(p) for p in args.paths])
    sys.stdout.reconfigure(encoding="utf-8")
    if not results:
        print("No analysis artifacts found under knowledge/analysis/.")
        return 0
    sys.stdout.write(format_results(results))
    return exit_code(results)


if __name__ == "__main__":
    sys.exit(main())
