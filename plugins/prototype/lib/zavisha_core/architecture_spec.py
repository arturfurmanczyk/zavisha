"""Architect artifacts: registry of the six types and creation from templates (analogue of analysis_spec)."""
from __future__ import annotations

import re
from datetime import date, timedelta
from pathlib import Path

from .analysis_spec import REVIEW_DAYS, ArtifactType, _read, _set_meta, _write, next_id
from .artifact import Artifact
from .config import project_language
from .i18n import localize_template
from .results import CheckResult, CheckStatus
from .spec_engine import slugify

ARCH_ARTIFACTS: dict[str, ArtifactType] = {t.name: t for t in (
    ArtifactType("solution-concept", "architecture", "architecture/concepts/{slug}.md",
                 ("context", "containers", "components", "diagram", "quality-attributes", "risks",
                  "open-questions"), None),
    ArtifactType("adr", "architecture", "architecture/decisions/{adr}-{slug}.md",
                 ("context", "options", "decision", "consequences", "open-questions"), "ADR"),
    ArtifactType("interface-spec", "architecture", "architecture/interfaces/{slug}.md",
                 ("overview", "contract", "errors", "security", "open-questions"), None),
    ArtifactType("impact-analysis", "architecture", "architecture/impact/{slug}.md",
                 ("change", "affected-systems", "affected-interfaces", "data", "risks", "tests",
                  "open-questions"), None),
    ArtifactType("as-is-architecture", "architecture", "architecture/as-is.md",
                 ("overview", "systems", "modules", "integrations", "data-stores", "risks",
                  "open-questions"), None),
    ArtifactType("tech-debt", "architecture", "architecture/tech-debt.md",
                 ("register", "open-questions"), None),
)}

# Sections a type's template carries but older files of the type may lack: not required (an old file keeps passing),
# yet their tables are read by the checks like the required ones. The as-is, solution-concept and interface-spec
# diagram sections arrived with the diagram default sections.
OPTIONAL_SECTIONS: dict[str, tuple[str, ...]] = {"as-is-architecture": ("data-flows", "boundaries", "diagram"),
                                                 "solution-concept": ("actors", "relations"),
                                                 "interface-spec": ("participants", "flow", "diagram")}


def checked_sections(atype: ArtifactType) -> tuple[str, ...]:
    """The type's required sections, then its optional ones."""
    return atype.sections + OPTIONAL_SECTIONS.get(atype.name, ())


SLUG_REQUIRED = ("solution-concept", "adr", "interface-spec", "impact-analysis")
_EXAMPLE_ADR_ROW = re.compile(r"(?m)^\| ADR-001 \| Example:.*\n")


def architecture_type(art: Artifact) -> ArtifactType | None:
    return ARCH_ARTIFACTS.get(str(art.meta.get("artifact")))


def _result(check_id: str, status: CheckStatus, message: str, location: Path | str | None = None) -> CheckResult:
    return CheckResult(check_id, status, message, str(location) if location is not None else None)


def _ensure_knowledge_file(root: Path, name: str, template_dir: Path, now: date) -> list[CheckResult]:
    target = root / "knowledge" / name
    if target.is_file():
        return []
    source = template_dir / name
    if not source.is_file():
        return [_result("architecture.knowledge", CheckStatus.FAILED, f"template {name} not found", source)]
    text = _set_meta(localize_template(_read(source), project_language(root)), {"date": now.isoformat(),
                                     "review_by": (now + timedelta(days=REVIEW_DAYS)).isoformat()})
    if name == "architecture.md":
        text = _EXAMPLE_ADR_ROW.sub("", text, count=1)  # the new ADR takes ADR-001, no duplicate example row
    _write(target, text)
    return [_result("architecture.knowledge", CheckStatus.PASSED, f"created knowledge/{name} from template", target)]


def _add_to_index(index: Path, rel: str, layer: str, type_name: str) -> CheckResult:
    text = _read(index)
    if re.search(rf"(?<![\w./\-]){re.escape(rel)}(?![\w.\-])", text):
        return _result("architecture.index", CheckStatus.PASSED, f"{rel} already listed in index.md", index)
    if text and not text.endswith("\n"):
        text += "\n"
    _write(index, text + f"| {rel} | {layer} | {type_name} (architecture artifact) | TBD |\n")
    return _result("architecture.index", CheckStatus.PASSED, f"listed {rel} in index.md", index)


def _add_adr_row(architecture: Path, adr_id: str, slug: str, now: date) -> CheckResult:
    """Append `| ADR-NNN | <title> | <date> | proposed |` to the decisions section's table."""
    lines = _read(architecture).split("\n")
    title = slug.replace("-", " ").capitalize()
    row = f"| {adr_id} | {title} | {now.isoformat()} | proposed |"
    start = next((i for i, ln in enumerate(lines) if ln.strip() == "<!-- section: decisions -->"), None)
    if start is None:
        return _result("architecture.adr-row", CheckStatus.FAILED,
                       "architecture.md has no decisions section; add the row by hand", architecture)
    end = next((i for i in range(start + 1, len(lines)) if lines[i].startswith("<!-- section:")), len(lines))
    last_row = max((i for i in range(start + 1, end) if lines[i].startswith("|")), default=None)
    if last_row is None:
        return _result("architecture.adr-row", CheckStatus.FAILED,
                       "decisions section of architecture.md has no table; add the row by hand", architecture)
    lines.insert(last_row + 1, row)
    _write(architecture, "\n".join(lines))
    return _result("architecture.adr-row", CheckStatus.PASSED,
                   f"added {adr_id} to the decisions table in architecture.md", architecture)


def create_arch_artifact(root: Path, type_name: str, templates_dir: Path, now: date, slug: str | None = None,
                         knowledge_templates: Path | None = None) -> tuple[Path, list[CheckResult]]:
    """Create one architect artifact from its template. Never overwrites an existing file."""
    root = Path(root)
    templates_dir = Path(templates_dir)
    atype = ARCH_ARTIFACTS.get(type_name)
    if atype is None:
        return root, [_result("architecture.type", CheckStatus.FAILED,
                              f"unknown artifact type '{type_name}'; known: {', '.join(ARCH_ARTIFACTS)}")]
    clean_slug = slugify(slug or "")
    if type_name in SLUG_REQUIRED and not clean_slug:
        return root, [_result("architecture.slug", CheckStatus.FAILED,
                              f"{type_name} needs --slug (a short name for the file)")]
    template = templates_dir / f"{type_name}.md"
    if not template.is_file():
        return root, [_result("architecture.create", CheckStatus.FAILED,
                              f"template {template.name} not found", template)]
    kdir = root / "knowledge"
    knowledge_templates = Path(knowledge_templates) if knowledge_templates else templates_dir.parent / "knowledge"
    results: list[CheckResult] = []
    is_adr = type_name == "adr"
    adr_id = ""
    if is_adr:
        # a fresh project's example row is dropped when architecture.md is created, so number after that
        results += _ensure_knowledge_file(root, "architecture.md", knowledge_templates, now)
        adr_id = next_id(kdir, "ADR")
    rel = atype.path_pattern.format(slug=clean_slug, adr=adr_id)
    path = kdir / rel
    if path.exists():
        return path, results + [_result("architecture.create", CheckStatus.FAILED,
                                        f"{rel} already exists; refusing to overwrite", path)]
    for name in ("index.md", "architecture.md"):
        results += _ensure_knowledge_file(root, name, knowledge_templates, now)
    if any(r.status is CheckStatus.FAILED for r in results):
        return path, results

    text = _set_meta(localize_template(_read(template), project_language(root)), {
        "date": now.isoformat(), "review_by": (now + timedelta(days=REVIEW_DAYS)).isoformat(),
        "status": "draft", "ai_generated": "true", "owner": "TBD", "inputs": "[]",
    })
    if is_adr:
        if "\ninputs: []\n" not in text:
            return path, results + [_result("architecture.create", CheckStatus.ERROR,
                                            f"template {template.name} has no 'inputs: []' line to place the id after",
                                            template)]
        text = text.replace("\ninputs: []\n", f"\ninputs: []\nid: {adr_id}\n", 1)
    _write(path, text)
    results.append(_result("architecture.create", CheckStatus.PASSED, f"created knowledge/{rel}", path))
    results.append(_add_to_index(kdir / "index.md", rel, atype.layer, type_name))
    if is_adr:
        results.append(_add_adr_row(kdir / "architecture.md", adr_id, clean_slug, now))
    return path, results
