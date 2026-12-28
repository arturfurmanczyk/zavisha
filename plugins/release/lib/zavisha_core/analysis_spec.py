"""Analysis artifacts: registry of the types, ID allocation and creation from templates."""
from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date, timedelta
from pathlib import Path

from .artifact import Artifact
from .config import project_language
from .i18n import localize_template
from .knowledge_checks import collect_ids, file_defined_ids
from .results import CheckResult, CheckStatus
from .spec_engine import slugify

REVIEW_DAYS = 180
DEFAULT_SLUG = "stories"


@dataclass(frozen=True)
class ArtifactType:
    name: str
    layer: str
    path_pattern: str          # relative to knowledge/; {int}, {proc}, {rel} and {slug} are filled at creation
    sections: tuple[str, ...]
    id_prefix: str | None      # prefix of the ID that names the file, if any


ARTIFACTS: dict[str, ArtifactType] = {t.name: t for t in (
    ArtifactType("interview-plan", "domain", "analysis/interviews/{int}-plan.md",
                 ("goals", "participants", "questions", "logistics", "open-questions"), "INT"),
    ArtifactType("interview-transcript", "domain", "analysis/interviews/{int}-transcript.md",
                 ("summary", "transcript", "findings", "open-questions"), "INT"),
    ArtifactType("stakeholders", "domain", "analysis/stakeholders.md",
                 ("stakeholders", "raci", "open-questions"), None),
    ArtifactType("process-model", "domain", "analysis/processes/{proc}-model.md",
                 ("flow", "diagram", "open-questions"), "PROC"),
    ArtifactType("process-card", "domain", "analysis/processes/{proc}-card.md",
                 ("overview", "trigger", "inputs-outputs", "exceptions", "kpis", "open-questions"), "PROC"),
    ArtifactType("user-stories", "product", "analysis/user-stories/{slug}.md",
                 ("context", "stories", "acceptance-criteria", "open-questions"), None),
    ArtifactType("problem-frame", "product", "analysis/problems/{slug}.md",
                 ("context", "problems", "proposed-goals", "open-questions"), None),
    ArtifactType("research-synthesis", "product", "analysis/research/{slug}.md",
                 ("context", "sources", "themes", "open-questions"), None),
    ArtifactType("gaps", "product", "analysis/gaps/{slug}.md",
                 ("context", "gaps", "closed", "sessions", "open-questions"), None),
    ArtifactType("requirements-spec", "product", "analysis/requirements.md",
                 ("scope", "functional", "non-functional", "constraints", "traceability", "open-questions"), None),
    ArtifactType("assumptions", "product", "analysis/assumptions.md", ("questions", "assumptions"), None),
    ArtifactType("flags", "product", "analysis/flags.md", ("flags", "decisions", "coverage"), None),
    ArtifactType("legal-case", "product", "analysis/legal/{slug}.md",
                 ("context", "material", "areas", "questions", "provisions", "options", "briefs", "answers",
                  "open-questions"), None),
    ArtifactType("legal-brief", "product", "analysis/legal/briefs/{slug}.md",
                 ("summary", "what-we-build", "data-and-parties", "facts", "assumptions", "questions", "options",
                  "decision", "attachments", "not-checked", "confidential"), None),
    ArtifactType("reference-review","product", "analysis/references/{slug}.md",
                 ("context", "sources", "flow", "features", "decisions", "missing", "open-questions"), None),
    ArtifactType("release-plan", "architecture", "releases/{rel}.md",
                 ("summary", "scope", "trace", "checks", "findings", "threats", "acceptance", "deployment", "rollback",
                  "open-questions"), "REL"),
)}

_NUM_RE_CACHE: dict[str, re.Pattern[str]] = {}


def _number_re(prefix: str) -> re.Pattern[str]:
    if prefix not in _NUM_RE_CACHE:
        _NUM_RE_CACHE[prefix] = re.compile(rf"^{re.escape(prefix)}-(\d+)$")
    return _NUM_RE_CACHE[prefix]


def next_id(knowledge_dir: Path, prefix: str) -> str:
    """<PREFIX>-NNN: the largest number among IDs defined in knowledge/ (table rows and file names) plus one."""
    pattern = _number_re(prefix)
    ids = set(collect_ids(Path(knowledge_dir))) | file_defined_ids(Path(knowledge_dir))
    numbers = [int(m.group(1)) for i in ids if (m := pattern.match(i))]
    return f"{prefix}-{max(numbers, default=0) + 1:03d}"


def artifact_type(art: Artifact) -> ArtifactType | None:
    return ARTIFACTS.get(str(art.meta.get("artifact")))


def _result(check_id: str, status: CheckStatus, message: str, location: Path | str | None = None) -> CheckResult:
    return CheckResult(check_id, status, message, str(location) if location is not None else None)


def _set_meta(text: str, values: dict[str, str]) -> str:
    """Replace top-level scalar lines inside the frontmatter; keys absent from it are left alone."""
    head, sep, rest = text.partition("\n---\n")
    for key, value in values.items():
        head = re.sub(rf"(?m)^{re.escape(key)}:.*$", lambda _m, k=key, v=value: f"{k}: {v}", head, count=1)
    return head + sep + rest


def _read(path: Path) -> str:
    return path.read_bytes().decode("utf-8").replace("\r\n", "\n")


def _write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(text.encode("utf-8"))


def _ensure_knowledge_file(root: Path, name: str, template_dir: Path, now: date) -> list[CheckResult]:
    target = root / "knowledge" / name
    if target.is_file():
        return []
    source = template_dir / name
    if not source.is_file():
        return [_result("analysis.knowledge", CheckStatus.FAILED, f"template {name} not found", source)]
    text = _set_meta(localize_template(_read(source), project_language(root)), {"date": now.isoformat(),
                                     "review_by": (now + timedelta(days=REVIEW_DAYS)).isoformat()})
    _write(target, text)
    return [_result("analysis.knowledge", CheckStatus.PASSED, f"created knowledge/{name} from template", target)]


def _add_to_index(index: Path, rel: str, layer: str, type_name: str) -> CheckResult:
    text = _read(index)
    if re.search(rf"(?<![\w./\-]){re.escape(rel)}(?![\w.\-])", text):
        return _result("analysis.index", CheckStatus.PASSED, f"{rel} already listed in index.md", index)
    if text and not text.endswith("\n"):
        text += "\n"
    _write(index, text + f"| {rel} | {layer} | {type_name} (analysis artifact) | TBD |\n")
    return _result("analysis.index", CheckStatus.PASSED, f"listed {rel} in index.md", index)


def create_artifact(root: Path, type_name: str, templates_dir: Path, now: date, slug: str | None = None,
                    proc_id: str | None = None, int_id: str | None = None,
                    knowledge_templates: Path | None = None) -> tuple[Path, list[CheckResult]]:
    """Create one analysis artifact from its template. Never overwrites an existing file."""
    root = Path(root)
    templates_dir = Path(templates_dir)
    atype = ARTIFACTS.get(type_name)
    if atype is None:
        return root, [_result("analysis.type", CheckStatus.FAILED,
                              f"unknown artifact type '{type_name}'; known: {', '.join(ARTIFACTS)}")]
    kdir = root / "knowledge"
    for given, prefix in ((int_id, "INT"), (proc_id, "PROC")):
        if given is not None and not re.fullmatch(rf"{prefix}-\d{{3,}}", given):
            return root, [_result("analysis.id", CheckStatus.FAILED,
                                  f"'{given}' is not a valid {prefix} ID (expected {prefix}-NNN)")]
    if int_id is not None and atype.id_prefix != "INT":
        return root, [_result("analysis.id", CheckStatus.FAILED, f"{type_name} does not take an INT ID")]
    if proc_id is not None and atype.id_prefix != "PROC":
        return root, [_result("analysis.id", CheckStatus.FAILED, f"{type_name} does not take a PROC ID")]
    values = {"int": "", "proc": "", "rel": "", "slug": ""}
    extra_meta = ""
    if atype.id_prefix == "INT":
        values["int"] = int_id or next_id(kdir, "INT")
        extra_meta = values["int"]
    elif atype.id_prefix == "PROC":
        values["proc"] = proc_id or next_id(kdir, "PROC")
        extra_meta = values["proc"]
    elif atype.id_prefix == "REL":
        values["rel"] = extra_meta = next_id(kdir, "REL")
    if "{slug}" in atype.path_pattern:
        values["slug"] = slugify(slug or "") or DEFAULT_SLUG
    rel = atype.path_pattern.format(**values)
    path = kdir / rel
    if path.exists():
        return path, [_result("analysis.create", CheckStatus.FAILED,
                              f"{rel} already exists; refusing to overwrite", path)]
    template = templates_dir / f"{type_name}.md"
    if not template.is_file():
        return path, [_result("analysis.create", CheckStatus.FAILED, f"template {template.name} not found", template)]

    text = _set_meta(localize_template(_read(template), project_language(root)), {
        "date": now.isoformat(), "review_by": (now + timedelta(days=REVIEW_DAYS)).isoformat(),
        "status": "draft", "ai_generated": "true", "owner": "TBD", "inputs": "[]",
        "chain_started": now.isoformat(),
    })
    if extra_meta:
        if "\ninputs: []\n" not in text:
            return path, [_result("analysis.create", CheckStatus.ERROR,
                                  f"template {template.name} has no 'inputs: []' line to place the id after",
                                  template)]
        text = text.replace("\ninputs: []\n", f"\ninputs: []\nid: {extra_meta}\n", 1)
    results: list[CheckResult] = []
    knowledge_templates = Path(knowledge_templates) if knowledge_templates else templates_dir.parent / "knowledge"
    for name in ("index.md", "domain.md"):
        results += _ensure_knowledge_file(root, name, knowledge_templates, now)
    if type_name == "problem-frame":
        results += _ensure_knowledge_file(root, "product.md", knowledge_templates, now)
    if any(r.status is CheckStatus.FAILED for r in results):
        return path, results

    _write(path, text)
    results.append(_result("analysis.create", CheckStatus.PASSED, f"created knowledge/{rel}", path))
    results.append(_add_to_index(kdir / "index.md", rel, atype.layer, type_name))
    return path, results
