"""Diagrams drawn from a host artifact's own tables (process model, domain, architecture hosts).

A host adapter maps the host's tables onto the shared `Diagram` model (`diagram_model`) and keeps, for every node
and edge, a `RowRef` to the host row it came from, so findings and a later import point at that row. The diagram
never holds a fact of its own: no copied `nodes`/`edges` tables. `render_host` writes the generated files with the
existing Mermaid and draw.io writers, the host's generated section and the pictures; `section_current` only
compares (it writes nothing). Both honour `diagrams.sections` (`diagram_pictures.sections_mode`).

Every generated file names its host: the first line of a `.mmd` is `%% zavisha-host: <path from root>#<key>`, the
`<mxfile>` of a `.drawio` carries the attribute `zavisha-host="<path from root>#<key>"` and its first `<diagram>` page
the id `zavisha-host:<path from root>#<key>` (draw.io Desktop may drop the `<mxfile>` attribute on save but keeps the
page id); import falls back to the file's place and name when both are gone. Their notes say the check
script wrote them and name `/diagram:import` only where it takes the file back (`importable`); `diagram_host_import`
writes such edits into the host rows, and `render_host` keeps a `.drawio` whose edits were never imported.

A generated section holds the same Mermaid as the files, so each of its blocks starts with that marker line too.

A later host type adds an adapter class and one `register` call. An adapter may also define
`checks(art, root) -> list[CheckResult]`: the host's own structural checks, run before the model checks; any FAILED
result among them writes nothing. And `kept_section(art, root) -> str | None`: a reason to leave the host's
hand-written section as it is (nothing drawn, nothing written but the removal of files it once generated, see
`render_host`; `diagram.section-current` reports the reason as a warning under every mode but `off`). And `drawn_despite`: model check ids whose failures do not stop the drawing
(still reported; under `required` they stop it as any other), and `reword(found, hd)`: the model findings in the
host's own words. Standard library only; output is deterministic (LF, UTF-8, fixed order).
"""
from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Callable, Protocol
from xml.sax.saxutils import escape, quoteattr

from . import bpmn, diagram_drawio, diagram_mermaid
from .analysis_spec import _result
from .artifact import Artifact, parse_artifact
from .chain import _atomic_write
from .config import ConfigError, load_config, project_language
from .diagram_checks import validate_diagram
from .diagram_drawio import to_drawio
from .diagram_import import (HOST_MARKER, PAGE_MARKER, drawio_marker, imported_digest, initial_as_edges, read_drawio,
                             same_content)
from .diagram_mermaid import to_mermaid
from .diagram_model import INITIAL, Diagram, Edge, Group, Node
from .diagram_pictures import find_renderer, sections_mode
from .diagram_spec import _NO_RENDERER, MERMAID_CLI, VIEWS, PictureExporter, _pictures, _read_lf, _read_view
from .diagram_types import SCHEMAS, TypeSchema
from .i18n import EN_TERMS, section_title
from .i18n import text as i18n_text
from .knowledge_checks import is_placeholder, table_rows
from .results import CheckResult, CheckStatus
from .states import _FINAL_RE as _FINAL, _START, question_texts

SECTION_CHECK = "diagram.section-current"
# the English texts of a generated section (`_section_body` writes them in the project's content language)
NO_DATA = EN_TERMS["diagram.no_data"]
NOT_DRAWN = EN_TERMS["diagram.not_drawn"]
GENERATED = "Generated from the tables by the check script"  # the first words of every English generated section
_BLOCK_MARKER = re.compile(rf"```mermaid[ \t]*\r?\n%% {HOST_MARKER}: (\S+)")
SINGLE_VIEW = "business"  # the view written when a host has no audience split


@dataclass(frozen=True)
class RowRef:
    """The host row a node or edge came from."""
    section: str
    row_id: str
    line: int


@dataclass
class HostDiagram:
    """One diagram of a host. `refs` keys: a node id, or `edge:<src>-><dst>#<n>` (n counts repeats from 1).
    `files_base`: the generated files are `<base>.mmd|drawio`, or `<base>.business|tech.mmd|drawio` with
    `split_audience`. `section`: the host section its Mermaid goes into ("" = none, files only); several diagrams
    may share one section, each block in list order under its own `heading` ("" = none). A diagram with no nodes
    has no data yet: no files, the line `No data yet.`; one whose model checks fail gets no files and the line
    `NOT_DRAWN` (the other diagrams of the host are still written)."""
    key: str
    diagram: Diagram
    refs: dict[str, RowRef]
    files_base: Path
    split_audience: bool
    section: str
    heading: str


class HostAdapter(Protocol):
    host_type: str  # an adapter whose files are export only also sets `importable = False`

    def diagrams(self, art: Artifact, root: Path) -> list[HostDiagram]: ...


_ADAPTERS: dict[str, HostAdapter] = {}


def register(adapter: HostAdapter) -> None:
    """Make `adapter` the one for its `host_type` (a later call for the same type replaces it)."""
    _ADAPTERS[adapter.host_type] = adapter


def host_type(art: Artifact) -> str:
    """The artifact's `artifact` type; `domain` for `knowledge/domain.md`, which has none."""
    kind = str(art.meta.get("artifact") or "")
    if not kind and art.path.name == "domain.md" and art.path.parent.name == "knowledge":
        return "domain"
    return kind


def adapter_for(art: Artifact) -> HostAdapter | None:
    return _ADAPTERS.get(host_type(art))


# --- helpers for adapters ----------------------------------------------------------------------------

def diagram_id(raw: str, schema: TypeSchema, taken: set[str]) -> str:
    """A valid id of the diagram type for the host row id `raw`, unique in `taken` (which it joins): `raw` itself
    when it fits the type's grammar, else other characters become the type's separator and a leading non-letter
    gets an `n` prefix (ASCII only: `Księgowość` -> `Ksi_gowo__`); a clash gets `<sep>2`, `<sep>3` ..."""
    sep = schema.slug_sep
    base = raw if schema.id_pattern.match(raw) else re.sub(r"[^A-Za-z0-9_-]" if sep == "-" else r"[^A-Za-z0-9_]", sep, raw)
    if sep == "_":
        base = base.replace("-", "_")
    if not re.match(r"[A-Za-z]", base):
        base = "n" + base
    out, n = base, 1
    while out in taken:
        n += 1
        out = f"{base}{sep}{n}"
    taken.add(out)
    return out


def edge_ref_key(src: str, dst: str, seen: dict[str, int]) -> str:
    """`edge:<src>-><dst>#<n>` of the next edge between the two nodes (`seen` counts them)."""
    base = f"{src}->{dst}"
    seen[base] = seen.get(base, 0) + 1
    return f"edge:{base}#{seen[base]}"


def _plain(text: str) -> str:
    return re.sub(r"[*`]", "", text).strip()


# --- what render_host writes -------------------------------------------------------------------------

def _views(hd: HostDiagram) -> list[tuple[str, str]]:
    """(audience, file suffix) of each view written."""
    return [(a, f".{a}") for a, _ in VIEWS] if hd.split_audience else [(SINGLE_VIEW, "")]


def _marker(art: Artifact, root: Path, key: str) -> str:
    try:
        rel = art.path.resolve().relative_to(Path(root).resolve()).as_posix()
    except ValueError:
        rel = art.path.as_posix()
    return f"{rel}#{key}"


_ID_ATTR = re.compile(r"""\s+id=(?:"[^"]*"|'[^']*')""")


def _mark_drawio(text: str, marker: str, audience: str) -> str:
    """The marker on `<mxfile>` and, as the page `id` (which draw.io keeps when it rebuilds `<mxfile>`), on the
    diagram's own page: the one the writer named `<audience> (generated from the tables...`, not a page of the user's
    that render kept around it. The page's attributes may come in any order; an id it already has is replaced."""
    text = text.replace("<mxfile>", f"<mxfile {HOST_MARKER}={quoteattr(marker)}>", 1)
    own = re.compile(rf'<diagram\b(?=[^>]*\sname="{re.escape(escape(audience))} \(generated from the tables)'
                     r'([^>]*)>')
    page_id = f"<diagram id={quoteattr(PAGE_MARKER + marker)}"
    return own.sub(lambda m: page_id + _ID_ATTR.sub("", m.group(1)) + ">", text, count=1)


def importable(adapter: HostAdapter | None, hd: HostDiagram) -> bool:
    """Can `/diagram:import` bring edits of this host diagram's files back into the host? Not for an adapter whose
    files are export only (`importable = False`: the process flowchart) nor for a type that is not importable
    (`sequence`)."""
    return bool(getattr(adapter, "importable", True)) and SCHEMAS[hd.diagram.type].importable


HOST_NOTE = "generated by the Zavisha check script from the host tables; edit the tables, not this file"
HOST_NOTE_IMPORTABLE = ("generated by the Zavisha check script from the host tables; edit the tables, or edit the "
                        "diagram and bring the edits back with /diagram:import")
EXPORT_PAGE_NOTE = EN_TERMS["diagram.page.export"]
SEQUENCE_PAGE_NOTE = EN_TERMS["diagram.page.host_sequence"]


def _host_texts(mermaid: str, drawio: str, audience: str, hd: HostDiagram, can_import: bool,
                lang: str = "en") -> tuple[str, str]:
    """The Mermaid and draw.io texts of the shared writers with their notes in a host's words: written by the check
    script (not `diagram.py`), and `/diagram:import` named only where import takes the file back. The page name is
    in the content language `lang`."""
    note = HOST_NOTE_IMPORTABLE if can_import else HOST_NOTE
    mermaid = mermaid.replace(diagram_mermaid.NOTE, f"%% {note}", 1)
    drawio = drawio.replace(f"<!--{diagram_drawio.NOTE}-->", f"<!-- {note} -->", 1)
    if not can_import:
        ordered = SCHEMAS[hd.diagram.type].ordered_edges
        old = diagram_drawio.SEQUENCE_PAGE_NOTE if ordered else diagram_drawio.PAGE_NOTE
        new = SEQUENCE_PAGE_NOTE if ordered else EXPORT_PAGE_NOTE
        drawio = drawio.replace(f'name="{escape(f"{audience} {old}", {chr(34): "&quot;"})}"',
                                f'name="{escape(f"{audience} {new}", {chr(34): "&quot;"})}"', 1)
        key = "diagram.page.host_sequence" if ordered else "diagram.page.export"
    else:
        key = "diagram.page.render"
    return mermaid, diagram_drawio.localize_page(drawio, audience, key, lang)


def _section_re(section: str) -> re.Pattern:
    return re.compile(rf"(<!--\s*section:\s*{re.escape(section)}\s*-->)(.*?)(?=<!--\s*section:|\Z)", re.DOTALL)


def _section_body(section: str, parts: list[tuple[HostDiagram, dict[str, str]]], names: list[str],
                  lang: str = "en") -> str:
    """A generated section in the content language `lang` (English for a language without a dictionary)."""
    title = section_title(section, lang, section.replace("-", " ").capitalize())
    files = f" ({', '.join(f'`{n}`' for n in names)})" if names else ""
    out = [f"\n## {title}\n\n{i18n_text('diagram.generated_host', lang).format(files=files)}\n"]
    for hd, mermaid in parts:
        level = "###"
        if hd.heading:
            out.append(f"\n### {hd.heading}\n")
            level = "####"
        if not hd.diagram.nodes and not hd.diagram.edges:
            out.append(f"\n{i18n_text('diagram.no_data', lang)}\n")
        elif not mermaid:  # its model checks failed
            out.append(f"\n{i18n_text('diagram.not_drawn', lang)}\n")
        elif hd.split_audience:
            out += [f"\n{level} {i18n_text(f'diagram.view.{a}', lang)}\n\n```mermaid\n{mermaid[a]}```\n"
                    for a, _ in VIEWS]
        else:
            out.append(f"\n```mermaid\n{mermaid[SINGLE_VIEW]}```\n")
    return "".join(out) + "\n"


def expected_host_output(art: Artifact, root: Path,
                         keep_layout: bool = True) -> tuple[list[CheckResult], dict[Path, str], str | None]:
    """Results of the host's own checks and the model checks of each diagram, and what `render_host` would write:
    the generated files and the host text with its generated sections. A FAILED result of the host's own checks
    gives no files and None; a diagram whose model checks fail is left out (no files, `NOT_DRAWN` in its section)
    and the others are still given.
    A host that is not one (no adapter) gives no results, no files and its text unchanged. `keep_layout` False gives
    the `.drawio` files in the plain layout (what the tables say, ignoring the existing files)."""
    host, model, files, text = _expected(art, root, keep_layout)
    return host + model, files, text


def _expected(art: Artifact, root: Path, keep_layout: bool, lang: str | None = None
              ) -> tuple[list[CheckResult], list[CheckResult], dict[Path, str], str | None]:
    """`expected_host_output` with the adapter's own results and the model check results apart; the generated
    sections in `lang` (default: the project's content language)."""
    root = Path(root)
    lang = lang or project_language(root)
    text = art.path.read_bytes().decode("utf-8")
    adapter = adapter_for(art)
    if adapter is None:
        return [], [], {}, text
    checks = getattr(adapter, "checks", None)
    host: list[CheckResult] = list(checks(art, root)) if checks else []
    if any(r.status is CheckStatus.FAILED for r in host):
        return host, [], {}, None
    if _kept(art, root):
        return host, [], {}, text
    diagrams = adapter.diagrams(art, root)
    model: list[CheckResult] = []
    drawn: set[str] = set()  # keys of the diagrams with data whose model checks pass
    # model check ids that do not stop the drawing (the adapter's `drawn_despite`), except under `required`
    despite = set(getattr(adapter, "drawn_despite", ())) if sections_mode(root) != "required" else set()
    for hd in diagrams:
        if hd.diagram.nodes or hd.diagram.edges:  # edges alone (every endpoint unknown) are data that fails
            questions = question_texts(art.path, open_only=True) if hd.diagram.type == "state-machine" else []
            found = validate_diagram(hd.diagram, questions)
            reword = getattr(adapter, "reword", None)
            found = reword(found, hd) if reword else found
            model += found
            if not any(r.status is CheckStatus.FAILED and r.check_id not in despite for r in found):
                drawn.add(hd.key)
    files: dict[Path, str] = {}
    by_section: dict[str, list[tuple[HostDiagram, dict[str, str]]]] = {}
    names: dict[str, list[str]] = {}
    for hd in diagrams:
        marker = _marker(art, root, hd.key)
        mermaid: dict[str, str] = {}
        if hd.key in drawn:
            for audience, suffix in _views(hd):
                mmd = hd.files_base.with_name(f"{hd.files_base.name}{suffix}.mmd")
                drawio = hd.files_base.with_name(f"{hd.files_base.name}{suffix}.drawio")
                keep = _read_view(drawio) if keep_layout else None
                text_mmd, text_drawio = _host_texts(to_mermaid(hd.diagram, audience),
                                                    to_drawio(hd.diagram, audience, keep), audience, hd,
                                                    importable(adapter, hd), lang)
                mermaid[audience] = f"%% {HOST_MARKER}: {marker}\n{text_mmd}"
                files[mmd] = mermaid[audience]
                files[drawio] = _mark_drawio(text_drawio, marker, audience)
                names.setdefault(hd.section, []).extend((mmd.name, drawio.name))
        if hd.section:
            by_section.setdefault(hd.section, []).append((hd, mermaid))
    nl = "\r\n" if "\r\n" in text else "\n"  # the host file keeps its own line endings
    for section, parts in by_section.items():
        body = _section_body(section, parts, names.get(section, []), lang).replace("\n", nl)
        pattern = _section_re(section)
        if pattern.search(text):
            text = pattern.sub(lambda m: m.group(1) + body, text, count=1)
        else:  # a host file from before the section existed: the section is added at the end, after a blank
            # line (a body ends in one already, so a second appended section adds none: the next run is the same)
            text += "".join(nl for end in (nl, nl + nl) if not text.endswith(end))
            text += f"<!-- section: {section} -->{body}"
    return host, model, files, text


def _kept(art: Artifact, root: Path) -> str | None:
    """The adapter's reason to keep the host's hand-written section as it is, or None."""
    hook = getattr(adapter_for(art), "kept_section", None)
    return hook(art, root) if hook else None


def is_generated(art: Artifact, root: Path, section: str, body: str) -> bool:
    """A body of the host's `section` written by the check script: a Mermaid block starting with the marker of this
    host file and one of its diagrams in `section`, or (a section without a block) exactly the generated
    `No data yet.` or `NOT_DRAWN` body. A block pasted from another file (its marker names that file) is not."""
    adapter = adapter_for(art)
    if adapter is None:
        return False
    markers = {_marker(art, root, hd.key) for hd in adapter.diagrams(art, root) if hd.section == section}
    if any(m.group(1) in markers for m in _BLOCK_MARKER.finditer(body)):
        return True
    body = body.replace("\r\n", "\n")
    for lang in _section_languages(root):  # a section written in English by an older version is still generated
        head = _section_body(section, [], [], lang)[:-1]  # the heading and the generated sentence
        if body in {f"{head}\n{i18n_text(key, lang)}\n\n" for key in ("diagram.no_data", "diagram.not_drawn")}:
            return True
    return False


def _section_languages(root: Path) -> list[str]:
    """The languages a generated section of this project may be in: its content language first, then English
    (what versions before the translated sections wrote)."""
    return list(dict.fromkeys((project_language(root), "en")))


def _same_section(found: str, section: str, art: Artifact, root: Path, expected_text: str | None) -> bool:
    """The host's `section` body `found` is what the check script writes now: in the project's language, or in English
    as an older version wrote it (an approved host keeps its old section until a new draft)."""
    for lang in _section_languages(root):
        text = expected_text if lang == _section_languages(root)[0] else _expected(art, root, False, lang)[3]
        expected = _section_re(section).search(text) if text is not None else None
        if expected is not None and found == expected.group(2):
            return True
    return False


def generated_current(art: Artifact, root: Path, section: str) -> bool | None:
    """True when the host's `section` is generated and matches its tables, False when it is generated but stale
    (or the tables do not make a valid diagram), None when it is not a generated section (hand-written, kept by the
    adapter, missing, or not a host). Under `diagrams.sections: off` a generated section is not compared: True.
    Writes nothing."""
    if adapter_for(art) is None or _kept(art, root):
        return None
    found = _section_re(section).search(art.path.read_bytes().decode("utf-8"))
    if found is None or not is_generated(art, root, section, found.group(2)):
        return None
    if sections_mode(root) == "off":
        return True
    _, _, _, new_text = _expected(art, root, False)
    return _same_section(found.group(2), section, art, root, new_text)


def _renderer(root: Path) -> PictureExporter | None:
    """The picture renderer of this project (`diagrams.pictures`); an unreadable config behaves as no key."""
    try:
        pictures = load_config(Path(root)).diagram_pictures
    except ConfigError:
        pictures = None
    return find_renderer(pictures)


def _rendered_blocks(art: Artifact, root: Path, hd: HostDiagram) -> dict[str, str]:
    """File suffix of each view (`""`, `.business`, `.tech`) -> its Mermaid block in the host's generated section as
    the last render wrote it (the blocks carrying this diagram's marker, in view order); empty when they cannot be
    told apart."""
    found = _section_re(hd.section).search(art.path.read_bytes().decode("utf-8").replace("\r\n", "\n")) \
        if hd.section else None
    if found is None:
        return {}
    marker = f"%% {HOST_MARKER}: {_marker(art, root, hd.key)}\n"
    blocks = [b for b in re.findall(r"```mermaid[ \t]*\n(.*?)```", found.group(2), re.DOTALL) if b.startswith(marker)]
    views = _views(hd)
    return {suffix: block for (_, suffix), block in zip(views, blocks)} if len(blocks) == len(views) else {}


def _unimported(art: Artifact, root: Path, files: dict[Path, str]) -> list[Path]:
    """The importable `.drawio` files about to be written whose existing content holds edits never imported (as
    `diagram_spec._unimported` for standalone diagrams): a file whose bytes match the digest `import --apply`
    recorded is accepted; otherwise it must show what its last render (the `.mmd` beside it, or its block in the
    generated section, which stays the last render when the `.mmd` itself was edited and imported) or the current
    tables (the plain layout) show. Both forms of a lifecycle's first transitions read alike (`initial_as_edges`).
    Export-only files (process, sequence) are never kept: their edits cannot be imported."""
    adapter = adapter_for(art)
    plain: dict[Path, str] | None = None
    refused = []
    for hd in adapter.diagrams(art, root):
        if not importable(adapter, hd):
            continue
        schema = SCHEMAS[hd.diagram.type]
        same_form = initial_as_edges if hd.diagram.type == "state-machine" else (lambda v: v)
        for _, suffix in _views(hd):
            drawio = hd.files_base.with_name(f"{hd.files_base.name}{suffix}.drawio")
            existing = _read_view(drawio) if drawio in files else None
            if existing is None:
                continue
            recorded = imported_digest(root, drawio)
            try:
                if recorded is not None and hashlib.sha256(drawio.read_bytes()).hexdigest() == recorded:
                    continue
            except OSError:
                pass
            if plain is None:
                plain = _expected(art, root, False)[2]
            references = []
            last = _read_lf(drawio.with_suffix(".mmd"))
            for text, reader in ((last, schema.read_mermaid), (_rendered_blocks(art, root, hd).get(suffix),
                                                               schema.read_mermaid),
                                 (plain.get(drawio), read_drawio)):
                try:
                    if text is not None and reader is not None:
                        references.append(same_form(reader(text)))
                except Exception:  # noqa: BLE001 - an unreadable reference is skipped
                    pass
            if references and not any(same_content(same_form(existing), ref, diagram_type=hd.diagram.type)
                                      for ref in references):
                refused.append(drawio)
    return refused


def _remove_leftovers(art: Artifact, root: Path) -> list[CheckResult]:
    """While the adapter keeps a hand-written section (`kept_section`), the files the check script once generated
    for this host draw nothing any more: remove each view's `.mmd` and `.drawio` (and their pictures) when both
    still carry this host's marker and read as the same diagram, so no edit is lost. A view whose files do not
    (an edited `.drawio`, one file of the pair gone) is kept and named in a warning: the user deletes it."""
    removed: list[str] = []
    left: list[str] = []
    for hd in adapter_for(art).diagrams(art, root):
        marker = _marker(art, root, hd.key)
        schema = SCHEMAS[hd.diagram.type]
        for _, suffix in _views(hd):
            mmd = hd.files_base.with_name(f"{hd.files_base.name}{suffix}.mmd")
            drawio = mmd.with_suffix(".drawio")
            text_mmd, text_drawio = _read_lf(mmd), _read_lf(drawio)
            ours = [p for p, t in ((mmd, text_mmd), (drawio, text_drawio)) if t is not None and (
                t.startswith(f"%% {HOST_MARKER}: {marker}\n") if p.suffix == ".mmd" else drawio_marker(t) == marker)]
            if not ours:
                continue
            try:
                same = len(ours) == 2 and schema.read_mermaid is not None and same_content(
                    schema.read_mermaid(text_mmd), read_drawio(text_drawio), schema.ordered_edges, hd.diagram.type)
            except Exception:  # noqa: BLE001 - a hand-edited file may break a reader: it is kept
                same = False
            if not same:
                left += [p.name for p in ours]
                continue
            for p in (mmd, drawio, *(mmd.with_suffix(f".{pic}") for pic in ("png", "svg"))):
                if p.is_file():
                    p.unlink()
                    removed.append(p.name)
    out = []
    if removed:
        out.append(_result("diagram.render", CheckStatus.PASSED, f"removed {', '.join(removed)}: generated from "
                           "tables that draw nothing now", art.path))
    if left:
        out.append(_result("diagram.render", CheckStatus.UNVERIFIED, f"{', '.join(left)} were generated from the "
                           "tables but hold edits; delete them when they are no longer needed", art.path))
    return out


def render_host(path: Path, root: Path) -> list[CheckResult]:
    """Write the generated files, the generated sections and the pictures of a host file. Nothing at all (no result
    either) under `diagrams.sections: off` or for a file that is not a host; nothing written when one of the
    adapter's own checks fails.
    A failed model check (`validate_diagram`, new with this stage) leaves out only that diagram (the others are
    written) and is FAILED only under `required`; under
    `suggested` it is reported as a warning (UNVERIFIED), so an old host that passed its gates still does. The
    adapter's own checks stay FAILED. Pictures are exported only for generated files that changed or whose
    pictures are missing. Nothing is written either when an importable `.drawio` holds edits never imported
    (`diagram.render-unimported`, FAILED under `required`, a warning under `suggested`), nor for an approved host
    (`status: approved`) whose file or generated files would change: `diagram.render` is a warning (UNVERIFIED) and
    the redraw waits for a new draft version, so B1's `b1.version-bump` keeps passing. An approved host that is
    current gets no missing pictures either (`diagram.picture` SKIPPED). While the adapter keeps a hand-written
    section, the files it once generated are removed unless they hold edits (`_remove_leftovers`)."""
    path, root = Path(path), Path(root)
    mode = sections_mode(root)
    if mode == "off":
        return []
    art = parse_artifact(path) if path.is_file() else None
    if not isinstance(art, Artifact) or adapter_for(art) is None:
        return []
    host, model, files, new_text = _expected(art, root, True)
    model_failed = any(r.status is CheckStatus.FAILED for r in model)
    if mode != "required":
        model = [replace(r, status=CheckStatus.UNVERIFIED) if r.status is CheckStatus.FAILED else r for r in model]
    results = host + model
    if new_text is None:
        return results
    kept = _kept(art, root)
    if kept:
        results.append(_result("diagram.render", CheckStatus.SKIPPED, kept, path))
        return results if art.meta.get("status") == "approved" else results + _remove_leftovers(art, root)
    refused = _unimported(art, root, files)
    if refused:  # all or nothing for the host, as `render` of a standalone diagram: no file, no section, no picture
        bad = CheckStatus.FAILED if mode == "required" else CheckStatus.UNVERIFIED
        return results + [_result("diagram.render-unimported", bad, f"{p.name} has edits that are not in the tables "
                                  "yet; bring them back with /diagram:import (or delete the file to discard them); "
                                  "nothing written", p) for p in refused]
    changed = [p for p, content in files.items() if _read_lf(p) != content]
    rewrites = bool(changed) or new_text != path.read_bytes().decode("utf-8")
    if rewrites and art.meta.get("status") == "approved":  # an approved file changes only in a new draft version
        return results + [_result("diagram.render", CheckStatus.UNVERIFIED, f"{path.name} is approved: make a new "
                                  "draft version to redraw its diagram; nothing written", path)]
    for target in changed:
        target.parent.mkdir(parents=True, exist_ok=True)
        _atomic_write(target, files[target])
    if new_text != path.read_bytes().decode("utf-8"):
        _atomic_write(path, new_text)
    if not files:
        return results if model_failed else results + [_result("diagram.render", CheckStatus.PASSED,
                                                               "no data yet; no diagram drawn", path)]
    results.append(_result("diagram.render", CheckStatus.PASSED,
                           f"wrote {', '.join(p.name for p in changed)}" if changed
                           else f"{', '.join(p.name for p in files)} already match the tables", path))
    renderer = _renderer(root)
    if renderer is None:
        results.append(_result("diagram.picture", CheckStatus.SKIPPED, _NO_RENDERER, path))
        return results
    ext = ".mmd" if renderer.name == MERMAID_CLI else ".drawio"
    jobs = [(src, src.with_suffix(f".{pic}")) for src in files if src.suffix == ext for pic in ("png", "svg")]
    jobs = [(src, out) for src, out in jobs if src in changed or not out.is_file()]
    if jobs and art.meta.get("status") == "approved":  # nothing of an approved host is written, pictures included
        results.append(_result("diagram.picture", CheckStatus.SKIPPED, f"{path.name} is approved: its missing "
                               "pictures are exported with a new draft version", path))
    elif jobs:
        results.append(_pictures(renderer, jobs))
    return results


def located_in(result: CheckResult, path: Path) -> bool:
    """`result` points at `path` (its location is the file, or `<file>:<line>`)."""
    if not result.location:
        return False
    return Path(re.sub(r"(:\d+)+$", "", result.location)).resolve() == Path(path).resolve()


def checked_and_drawn(art: Artifact, root: Path,
                      check: Callable[[Artifact], list[CheckResult]]) -> list[CheckResult]:
    """A check script's results for one file: `check(art)`, its own checks without `diagram.section-current`. For a
    host file, when none of them FAILED, `render_host` draws it; when that rewrote the file, `check` runs again on
    the new text, so the results describe the file as the script leaves it. Then the drawing results not already
    among them (the process adapter's own checks repeat the `bpmn.*` failures of the type checks) and
    `diagram.section-current`, once."""
    own = check(art)
    if adapter_for(art) is None:
        return own
    drawn: list[CheckResult] = []
    if not any(r.status is CheckStatus.FAILED for r in own):
        before = art.path.read_bytes()
        drawn = render_host(art.path, root)
        if art.path.read_bytes() != before:
            parsed = parse_artifact(art.path)
            if isinstance(parsed, Artifact):
                art, own = parsed, check(parsed)
    return own + [r for r in drawn if r not in own] + section_current(art, root)


# --- the check ---------------------------------------------------------------------------------------

def _drawio_current(path: Path, expected: str, ordered: bool = False, diagram_type: str = "") -> bool:
    """Same content as `expected` (positions are free; with `ordered`, a sequence diagram's, the message order is
    content; with `diagram_type`, a box redrawn in a shape that names another kind is content) and the same host
    marker (on `<mxfile>` or on the page)."""
    existing = _read_lf(path)
    if existing is None:
        return False
    try:
        if not same_content(read_drawio(existing), read_drawio(expected), ordered, diagram_type):
            return False
        return drawio_marker(existing) == drawio_marker(expected)
    except Exception:  # noqa: BLE001 - a hand-edited file may break the reader in any way: it is stale
        return False


def section_current(art: Artifact, root: Path) -> list[CheckResult]:
    """`diagram.section-current`: the generated files and sections of a host match its tables. FAILED under
    `diagrams.sections: required`, a warning (UNVERIFIED) under `suggested`, nothing under `off` or for a file that
    is not a host. A hand-written section the adapter keeps (`kept_section`) is a warning under every mode but
    `off`. Writes nothing."""
    root = Path(root)
    mode = sections_mode(root)
    if mode == "off" or adapter_for(art) is None:
        return []
    bad = CheckStatus.FAILED if mode == "required" else CheckStatus.UNVERIFIED
    results, files, new_text = expected_host_output(art, root, keep_layout=False)
    despite = set(getattr(adapter_for(art), "drawn_despite", ())) if mode != "required" else set()
    first = next((r for r in results if r.status is CheckStatus.FAILED and r.check_id not in despite), None)
    if first is not None:
        return [_result(SECTION_CHECK, bad, f"the tables do not make a valid diagram yet ({first.check_id}: "
                                            f"{first.message}); fix them and run the check again", art.path)]
    kept = _kept(art, root)
    if kept:  # a warning also under `required`: the hand-written section is still valid
        return [_result(SECTION_CHECK, CheckStatus.UNVERIFIED, kept, art.path)]
    stale = []
    diagrams = adapter_for(art).diagrams(art, root)
    types = {hd.files_base.with_name(f"{hd.files_base.name}{suffix}.drawio"): hd.diagram.type for hd in diagrams
             for _, suffix in _views(hd)}
    for p, content in files.items():
        if p.suffix == ".drawio":
            dtype = types.get(p, "")
            if not _drawio_current(p, content, bool(dtype) and SCHEMAS[dtype].ordered_edges, dtype):
                stale.append(p.name)
        elif _read_lf(p) != content:
            stale.append(p.name)
    text = art.path.read_bytes().decode("utf-8")
    for section in dict.fromkeys(hd.section for hd in diagrams if hd.section):
        found = _section_re(section).search(text)
        if found is None:
            stale.append(f"the {section} section (missing)")
        elif not _same_section(found.group(2), section, art, root, new_text):
            stale.append(f"the {section} section")
    if stale:
        return [_result(SECTION_CHECK, bad, f"{', '.join(stale)} differ(s) from the tables; run the check script "
                                            "to draw the diagram again", art.path)]
    if not files:
        return [_result(SECTION_CHECK, CheckStatus.PASSED, "no data yet for a diagram", art.path)]
    return [_result(SECTION_CHECK, CheckStatus.PASSED, "the generated diagram matches the tables", art.path)]


# --- process-model -----------------------------------------------------------------------------------

_PROCESS_KINDS = {"start": "actor", "end": "actor", "task": "process", "user-task": "process",
                  "gateway-xor": "external", "gateway-and": "external"}  # data-flow kinds: round, box, framed box


class ProcessAdapter:
    """`PROC-NNN-model.md`: the flow table as a left-to-right flowchart (`data-flow` model): steps are nodes (start
    and end round, tasks boxes, gateways framed boxes), lanes are groups, gateway conditions edge labels. Writes
    `PROC-NNN.mmd` and `PROC-NNN.drawio` only; the BPMN and the Mermaid `diagram` section stay with `bpmn.render`."""
    host_type = "process-model"
    importable = False  # export only: the flow table is edited, `.bpmn` import comes in a later stage
    drawn_despite = ("diagram.source",)  # an empty Source cell (old flows): drawn, a warning (FAILED under required)

    @staticmethod
    def _rows(path: Path) -> tuple[list[bpmn.Step], dict[int, str]]:
        """Real steps (the template's sample row, `<name>`, and `Example:` rows left out) and Source per line."""
        steps, _ = bpmn.parse_flow(path)
        rows = {r.line: r for r in table_rows(path, "flow")}
        sample = {line for line, r in rows.items() if is_placeholder(r)
                  or any(_plain(c).startswith("<") for c in r.cells[1:4])}
        sources = {line: _plain(bpmn._col(r, "source")) for line, r in rows.items()}
        return [s for s in steps if s.line not in sample], sources

    def checks(self, art: Artifact, root: Path) -> list[CheckResult]:
        """The flow's own failures (as `bpmn.render` sees them); none while the flow has no steps yet."""
        steps, _ = self._rows(art.path)
        if not steps:
            return []
        if bpmn.process_id(art.path, art.meta) is None:
            return [_result("bpmn.file", CheckStatus.FAILED, "no PROC-NNN id in frontmatter `id` or file name",
                            art.path)]
        all_steps, results = bpmn.parse_flow(art.path)
        results += bpmn.validate_flow(all_steps)
        return [r for r in results if r.status is CheckStatus.FAILED]

    @staticmethod
    def reword(found: list[CheckResult], hd: HostDiagram) -> list[CheckResult]:
        """`diagram.source` findings as one per flow row, naming its Step id (a step and its outgoing edges share
        the row)."""
        steps = {ref.line: ref.row_id for ref in hd.refs.values()}
        out, seen = [], set()
        for r in found:
            line = int(m.group(1)) if r.check_id == "diagram.source" and (m := re.search(r":(\d+)$", r.location or "")) \
                else None
            if line is None or line not in steps:
                out.append(r)
            elif line not in seen:
                seen.add(line)
                out.append(replace(r, message=f"flow row {steps[line]}: the Source cell is empty; write a source "
                                              "or ASSUMPTION"))
        return out

    def diagrams(self, art: Artifact, root: Path) -> list[HostDiagram]:
        path = art.path
        pid = bpmn.process_id(path, art.meta)
        if pid is None:
            return []
        steps, sources = self._rows(path)
        schema = SCHEMAS["data-flow"]
        taken: set[str] = set()
        ids = {s.id: diagram_id(s.id, schema, taken) for s in steps}
        lanes = list(dict.fromkeys(s.lane for s in steps))
        lane_ids = {lane: diagram_id(f"lane-{lane}", schema, taken) for lane in lanes}
        names = bpmn.lane_names(root)
        refs: dict[str, RowRef] = {}
        nodes = []
        for s in steps:
            nodes.append(Node(ids[s.id], _PROCESS_KINDS.get(s.type, "process"), s.name or s.id, lane_ids[s.lane],
                              "all", sources.get(s.line, ""), s.line))
            refs[ids[s.id]] = RowRef("flow", s.id, s.line)
        edges = []
        seen: dict[str, int] = {}
        for s in steps:
            for target, cond in s.next:
                if target not in ids:
                    continue  # an unknown step: bpmn.next-exists fails first
                edges.append(Edge(ids[s.id], ids[target], cond or "", "", "", "all", sources.get(s.line, ""), s.line))
                refs[edge_ref_key(ids[s.id], ids[target], seen)] = RowRef("flow", s.id, s.line)
        groups = [Group(lane_ids[lane], names.get(lane, lane), "group", "", lane,
                        next(s.line for s in steps if s.lane == lane)) for lane in lanes]
        d = Diagram("data-flow", nodes, edges, groups, path)
        return [HostDiagram("process", d, refs, path.parent / pid, False, "", "")]


register(ProcessAdapter())


# --- domain (knowledge/domain.md) --------------------------------------------------------------------

_TERM_ID = re.compile(r"^TERM-\d+$")


def _cell(row, column: str, keep_stars: bool = False) -> str:
    """A cell of `row` by header name (case-insensitive), emphasis taken out ("" when the column is missing). With
    `keep_stars` only backticks go (a multiplicity `0..*` keeps its star)."""
    header = [_plain(h).lower() for h in (row.header or [])]
    i = header.index(column) if column in header else -1
    text = row.cells[i] if 0 <= i < len(row.cells) else ""
    return re.sub(r"`", "", text).strip() if keep_stars else _plain(text)


def _real_rows(path: Path, section: str) -> list:
    """Data rows of a section: the template's `Example:` rows and `<...>` placeholders left out."""
    return [r for r in table_rows(path, section)
            if r.cells and not is_placeholder(r) and not _plain(r.cells[0]).startswith("<")]


class DomainAdapter:
    """`knowledge/domain.md`. One `state-machine` per `Object` of the `states` table (key `states-TERM-NNN`, a
    block headed by the term's name in `state-diagrams`): each `From` `-` row is a transition from the implicit
    initial (`INITIAL`, Mermaid `[*]`, no state of its own) with its Event and Rule, a `To` with `(final)` a final
    state, `Event` the transition's event and `Rule` its guard. One `domain-model` (key
    `domain-model`, the block of `domain-model-diagram`) from the `relations` table: its concepts are only the
    glossary terms a relation names; a relation to a term the glossary lacks has no node to end at
    (`diagram.edge-endpoints`). States and concepts get valid diagram ids; `refs` lead back to the row (a state:
    `states` and its name as first written; a concept: its `glossary` row). Files in `knowledge/domain-diagrams/`,
    no audience split. An `Object` that is not a TERM- id is not drawn (`domain.state-term` fails it)."""
    host_type = "domain"

    @staticmethod
    def _glossary(path: Path) -> dict[str, tuple[str, str, int]]:
        """Glossary id -> (Term, Source, line) of the real rows."""
        return {_plain(r.cells[0]): (_cell(r, "term"), _cell(r, "source"), r.line)
                for r in _real_rows(path, "glossary")}

    def checks(self, art: Artifact, root: Path) -> list[CheckResult]:
        """`diagram.glossary-term` (warning) of the domain model: a concept's glossary id is a TERM- id."""
        named = {_cell(r, c) for r in _real_rows(art.path, "relations") for c in ("from", "to")}
        glossary = self._glossary(art.path)
        concepts = [t for t in glossary if t in named]
        if not concepts:
            return []
        out = [_result("diagram.glossary-term", CheckStatus.UNVERIFIED,
                       f"concept '{t}' is a glossary row but not a TERM- id; give it a TERM-NNN id",
                       f"{art.path}:{glossary[t][2]}") for t in concepts if not _TERM_ID.match(t)]
        return out or [_result("diagram.glossary-term", CheckStatus.PASSED, "every concept is a glossary term",
                               art.path)]

    def diagrams(self, art: Artifact, root: Path) -> list[HostDiagram]:
        path = art.path
        out_dir = path.parent / "domain-diagrams"
        glossary = self._glossary(path)
        return [*self._state_machines(path, glossary, out_dir), self._domain_model(path, glossary, out_dir)]

    @staticmethod
    def _state_machines(path: Path, glossary: dict[str, tuple[str, str, int]], out_dir: Path) -> list[HostDiagram]:
        by_object: dict[str, list] = {}
        for row in _real_rows(path, "states"):
            by_object.setdefault(_cell(row, "object"), []).append(row)
        schema = SCHEMAS["state-machine"]
        out = []
        for obj, rows in by_object.items():
            if not _TERM_ID.match(obj):
                continue
            taken: set[str] = set()
            states: dict[str, Node] = {}  # state key (lower case, single spaces) -> node
            refs: dict[str, RowRef] = {}
            final: set[str] = set()
            pairs = []
            for row in rows:
                ends = []
                for column in ("from", "to"):
                    raw = _cell(row, column)
                    name = " ".join(_FINAL.sub("", raw).split())
                    if raw in _START or not name:
                        ends.append(None)
                        continue
                    key = name.lower()
                    if column == "to" and _FINAL.search(raw):
                        final.add(key)
                    if key not in states:
                        nid = diagram_id(name, schema, taken)
                        states[key] = Node(nid, "state", name, "", "all", _cell(row, "source"), row.line)
                        refs[nid] = RowRef("states", name, row.line)
                    ends.append(key)
                src, dst = ends
                if dst is not None:  # a `-` row (src None) leaves the implicit initial
                    pairs.append((src, dst, row))
            nodes = [replace(n, kind="final" if key in final else "state") for key, n in states.items()]
            edges = []
            seen: dict[str, int] = {}
            for src, dst, row in pairs:
                a, b = (INITIAL if src is None else states[src].id), states[dst].id
                edges.append(Edge(a, b, _cell(row, "event"), _cell(row, "rule"), "", "all", _cell(row, "source"),
                                  row.line))
                left = "-" if src is None else states[src].name
                refs[edge_ref_key(a, b, seen)] = RowRef("states", f"{left} -> {states[dst].name}", row.line)
            heading = glossary.get(obj, ("", "", 0))[0] or obj
            out.append(HostDiagram(f"states-{obj}", Diagram("state-machine", nodes, edges, [], path), refs,
                                   out_dir / f"{obj}.states", False, "state-diagrams", heading))
        if not out:  # no lifecycle yet: the section says so
            out.append(HostDiagram("states", Diagram("state-machine", [], [], [], path), {}, out_dir / "states",
                                   False, "state-diagrams", ""))
        return out

    @staticmethod
    def _domain_model(path: Path, glossary: dict[str, tuple[str, str, int]], out_dir: Path) -> HostDiagram:
        relations = _real_rows(path, "relations")
        schema = SCHEMAS["domain-model"]
        taken: set[str] = set()
        ids: dict[str, str] = {}
        nodes = []
        refs: dict[str, RowRef] = {}
        for term in (t for r in relations for t in (_cell(r, "from"), _cell(r, "to"))):
            if term in glossary and term not in ids:  # in the order the relations name them
                name, source, line = glossary[term]
                ids[term] = diagram_id(term, schema, taken)
                nodes.append(Node(ids[term], "concept", name or term, "", "all", source, line, term=term))
                refs[ids[term]] = RowRef("glossary", term, line)
        edges = []
        seen: dict[str, int] = {}
        for r in relations:
            src, dst = _cell(r, "from"), _cell(r, "to")
            a, b = ids.get(src, src), ids.get(dst, dst)  # a term the glossary lacks keeps its raw id: no such node
            edges.append(Edge(a, b, _cell(r, "verb"), _cell(r, "multiplicity", keep_stars=True), "", "all",
                              _cell(r, "source"), r.line))
            refs[edge_ref_key(a, b, seen)] = RowRef("relations", f"{src} -> {dst}", r.line)
        return HostDiagram("domain-model", Diagram("domain-model", nodes, edges, [], path), refs,
                           out_dir / "domain-model", False, "domain-model-diagram", "")


register(DomainAdapter())


# --- as-is-architecture (knowledge/architecture/as-is.md) --------------------------------------------

_SYS_ID = re.compile(r"\bSYS-\d+\b")
_ENDPOINT = re.compile(r"^(?:SYS|SRC)-\d+$")
_MEMBER = re.compile(r"\b[A-Z]+-\d+\b")
_NO_DATA_END = re.compile(r"^no data\b", re.I)  # an unknown counterpart, recorded as an open question


def _id_rows(path: Path, section: str, pattern: str) -> list:
    """Rows of `section` whose first cell is an id of `pattern`; template rows (`XXX-NNN`, `<...>`, `Example:`) are
    not."""
    return [r for r in table_rows(path, section)
            if r.cells and re.fullmatch(pattern, _plain(r.cells[0])) and not is_placeholder(r)]


class AsIsAdapter:
    """`knowledge/architecture/as-is.md`: one `data-flow` diagram (key `as-is`, section `diagram`, files
    `as-is.business|tech.mmd|drawio` beside the host). Systems (`systems` rows, `process`; a `see SYS-NNN` row takes
    its name from `knowledge/architecture.md`, else its own `System` cell) and data stores (`data-stores` rows,
    `store`) are nodes; `integrations` rows whose `From` and `To` are `SYS-`/`SRC-` ids are edges labelled with the
    integration's name, with Data and Personal from the `data-flows` row of the same `IF-NNN`; `boundaries` rows
    are `boundary` groups holding their `Members`. The tables have no Audience column: every row is in both views
    (the business view keeps Data only on an edge that crosses a boundary).
    A store is linked to a system only by a host fact: an integration naming its `SRC-` id, or else its `Owner` when
    that is a `SYS-` id (an edge owner -> store carrying `Holds`). Nothing else is drawn."""
    host_type = "as-is-architecture"

    @staticmethod
    def _tables(path: Path) -> tuple[list, list, list, list, list]:
        """(systems, data-stores, integrations, data-flows, boundaries): rows with a real id, template rows left out."""
        systems = [r for r in table_rows(path, "systems") if r.cells and _SYS_ID.search(_plain(r.cells[0]))
                   and not is_placeholder(r) and not _plain(r.cells[0]).startswith("<")]
        return (systems, _id_rows(path, "data-stores", r"SRC-\d+"), _id_rows(path, "integrations", r"IF-\d+"),
                [r for r in _real_rows(path, "data-flows") if not re.fullmatch(r"[A-Z]+-NNN", _plain(r.cells[0]))],
                _id_rows(path, "boundaries", r"BND-\d+"))

    def checks(self, art: Artifact, root: Path) -> list[CheckResult]:
        """`diagram.data-flow`: each data-flows row cites an integration of this file, at most one row per
        integration. `diagram.boundary-member`: each member is a system or data store of this file, in one boundary
        only. Nothing while the tables have no such rows. `diagram.integration-endpoints` (a note): an integration whose
        From or To is neither one SYS-/SRC- id nor `no data` is not drawn."""
        path = art.path
        systems, stores, integrations, flows, boundaries = self._tables(path)
        out: list[CheckResult] = []
        if flows:
            known = {_plain(r.cells[0]) for r in integrations}
            bad, seen = [], set()
            for r in flows:
                ref = _plain(r.cells[0])
                if ref not in known:
                    bad.append(_result("diagram.data-flow", CheckStatus.FAILED, f"data flow '{ref}' is not an "
                                       "integration of this file; cite an IF- id of the integrations table",
                                       f"{path}:{r.line}"))
                elif ref in seen:
                    bad.append(_result("diagram.data-flow", CheckStatus.FAILED, f"a second data-flows row for "
                                       f"{ref}; keep one row per integration", f"{path}:{r.line}"))
                seen.add(ref)
            out += bad or [_result("diagram.data-flow", CheckStatus.PASSED,
                                   "every data flow cites one integration of this file", path)]
        if boundaries:
            nodes = {_SYS_ID.search(_plain(r.cells[0])).group(0) for r in systems} | {_plain(r.cells[0])
                                                                                     for r in stores}
            bad, owner = [], {}
            for r in boundaries:
                bid = _plain(r.cells[0])
                for member in _MEMBER.findall(_cell(r, "members")):
                    if member not in nodes:
                        bad.append(_result("diagram.boundary-member", CheckStatus.FAILED,
                                           f"boundary {bid}: member '{member}' is not a system or data store of "
                                           "this file", f"{path}:{r.line}"))
                    elif member in owner and owner[member] != bid:
                        bad.append(_result("diagram.boundary-member", CheckStatus.FAILED,
                                           f"{member} is in boundaries {owner[member]} and {bid}; keep it in one",
                                           f"{path}:{r.line}"))
                    else:
                        owner[member] = bid
            out += bad or [_result("diagram.boundary-member", CheckStatus.PASSED,
                                   "every boundary member is a system or data store of this file", path)]
        for r in integrations:  # not drawn, so no boundary check sees it: say so (`no data` is skipped on purpose)
            if any(not (_ENDPOINT.match(e) or _NO_DATA_END.match(e)) for e in (_cell(r, "from"), _cell(r, "to"))):
                out.append(_result("diagram.integration-endpoints", CheckStatus.UNVERIFIED,
                                   f"{_plain(r.cells[0])} not drawn: From/To is not a single SYS- or SRC- id",
                                   f"{path}:{r.line}"))
        return out

    @staticmethod
    def _architecture_names(root: Path) -> dict[str, str]:
        """SYS- id -> System name of the real rows of `knowledge/architecture.md`'s `systems` table."""
        target = Path(root) / "knowledge" / "architecture.md"
        if not target.is_file():
            return {}
        return {_plain(r.cells[0]): _cell(r, "system") for r in _real_rows(target, "systems")}

    def diagrams(self, art: Artifact, root: Path) -> list[HostDiagram]:
        path = art.path
        systems, stores, integrations, flows, boundaries = self._tables(path)
        schema = SCHEMAS["data-flow"]
        taken: set[str] = set()
        ids: dict[str, str] = {}  # host id -> diagram id
        refs: dict[str, RowRef] = {}
        group_of: dict[str, str] = {}  # host id -> boundary diagram id
        groups = []
        for r in boundaries:
            bid = _plain(r.cells[0])
            gid = diagram_id(bid, schema, taken)
            groups.append(Group(gid, _cell(r, "name") or bid, "boundary", "", _cell(r, "source"), r.line))
            refs[gid] = RowRef("boundaries", bid, r.line)
            for member in _MEMBER.findall(_cell(r, "members")):
                group_of.setdefault(member, gid)
        names = self._architecture_names(root)
        nodes = []
        for r in systems:
            first = _plain(r.cells[0])
            sid = _SYS_ID.search(first).group(0)
            if sid in ids:
                continue
            own = "" if _cell(r, "system").startswith("<") else _cell(r, "system")
            defined_elsewhere = first != sid  # a `see SYS-NNN` row
            name = (names.get(sid, "") if defined_elsewhere else "") or own or sid
            ids[sid] = diagram_id(sid, schema, taken)
            nodes.append(Node(ids[sid], "process", name, group_of.get(sid, ""), "all", _cell(r, "source"), r.line))
            refs[ids[sid]] = RowRef("systems", sid, r.line)
        for r in stores:
            src = _plain(r.cells[0])
            if src in ids:
                continue
            ids[src] = diagram_id(src, schema, taken)
            nodes.append(Node(ids[src], "store", _cell(r, "store") or src, group_of.get(src, ""), "all",
                              _cell(r, "source"), r.line))
            refs[ids[src]] = RowRef("data-stores", src, r.line)
        flow_of = {}
        for r in flows:
            flow_of.setdefault(_plain(r.cells[0]), r)
        edges = []
        seen: dict[str, int] = {}
        linked: set[str] = set()  # host ids an integration names
        for r in integrations:
            src, dst = _cell(r, "from"), _cell(r, "to")
            if not (_ENDPOINT.match(src) and _ENDPOINT.match(dst)):
                continue  # `no data` or another counterpart that is not one id: not drawn (`checks` notes it)
            iid = _plain(r.cells[0])
            flow = flow_of.get(iid)
            data, personal = (_cell(flow, "data"), _cell(flow, "personal")) if flow is not None else ("", "")
            a, b = ids.get(src, src), ids.get(dst, dst)  # a system the file lacks keeps its raw id: no such node
            edges.append(Edge(a, b, _cell(r, "integration"), data, personal, "all", _cell(r, "source"), r.line))
            refs[edge_ref_key(a, b, seen)] = RowRef("integrations", iid, r.line)
            linked |= {src, dst}
        for r in stores:
            src, owner = _plain(r.cells[0]), _cell(r, "owner")
            if not re.fullmatch(r"SYS-\d+", owner) or src in linked:
                continue
            a, b = ids.get(owner, owner), ids[src]
            edges.append(Edge(a, b, "", _cell(r, "holds"), "", "all", _cell(r, "source"), r.line))
            refs[edge_ref_key(a, b, seen)] = RowRef("data-stores", src, r.line)
        d = Diagram("data-flow", nodes, edges, groups, path)
        return [HostDiagram("as-is", d, refs, path.parent / path.stem, True, "diagram", "")]


register(AsIsAdapter())


# --- solution-concept (knowledge/architecture/concepts/<slug>.md) ------------------------------------

_ACTOR_KINDS = ("person", "external")
_CONCEPT_END = re.compile(r"^(?:CNT|ACT)-\d+$")
# Clear database products only (the template's containers section says so): a cache, broker or search engine is a
# container, and so is an application whose Technology names its database next to other technology.
_DATABASE = re.compile(r"\b(?:database|db|postgres(?:ql)?|mysql|mariadb|sql server|mssql|sqlite|mongodb|cassandra"
                       r"|dynamodb|couchdb|neo4j)\b", re.I)
_TECH_PARTS = re.compile(r"\s*(?:[,;+/]|\band\b)\s*", re.I)
KEPT_CONCEPT = ("the diagram section is hand-written and not generated yet: it is kept as it is while the relations "
                "table has no rows; add relations (and actors) rows to draw it from the tables")


def is_database(technology: str) -> bool:
    """A container whose Technology names nothing but database technology (every part of the cell)."""
    parts = [p for p in _TECH_PARTS.split(technology) if p.strip()]
    return bool(parts) and all(_DATABASE.search(p) for p in parts)


class ConceptAdapter:
    """`knowledge/architecture/concepts/<slug>.md`: one `c4-container` diagram (key `concept`, section `diagram`,
    files `<slug>.business|tech.mmd|drawio` beside the host). Containers (`containers` rows: `database` when
    `is_database(Technology)`, else `container`; Technology on the node) and actors (`actors` rows, Kind `person` or
    `external`) are nodes; `relations` rows are edges (Label, Data, Personal, Technology). Components are not drawn.
    The tables have no Audience column: every row is in both views.
    Owner variant A: while `relations` has no rows, nothing is drawn and a hand-written `diagram` section (one that
    `is_generated` does not recognise) is kept byte for byte (`kept_section`); from the first row on the section is
    generated and replaces it."""
    host_type = "solution-concept"

    @staticmethod
    def _tables(path: Path) -> tuple[list, list, list]:
        """(containers, actors, relations): rows with a real id (relations: real rows), template rows left out."""
        relations = [r for r in _real_rows(path, "relations") if not re.fullmatch(r"[A-Z]+-NNN", _plain(r.cells[0]))]
        return _id_rows(path, "containers", r"CNT-\d+"), _id_rows(path, "actors", r"ACT-\d+"), relations

    def checks(self, art: Artifact, root: Path) -> list[CheckResult]:
        """`diagram.actor-kind`: an actor's Kind is `person` or `external`. `diagram.relation-endpoint`: a relation's
        From and To are each a container or an actor of this concept. Nothing while the tables have no such rows."""
        path = art.path
        containers, actors, relations = self._tables(path)
        out: list[CheckResult] = []
        if actors:
            bad = [_result("diagram.actor-kind", CheckStatus.FAILED, f"actor {_plain(r.cells[0])}: Kind "
                           f"'{_cell(r, 'kind')}' is not {' or '.join(_ACTOR_KINDS)}", f"{path}:{r.line}")
                   for r in actors if _cell(r, "kind").lower() not in _ACTOR_KINDS]
            out += bad or [_result("diagram.actor-kind", CheckStatus.PASSED, "every actor is a person or external",
                                   path)]
        if relations:
            known = {_plain(r.cells[0]) for r in containers + actors}
            bad = [_result("diagram.relation-endpoint", CheckStatus.FAILED, f"relation {_cell(r, 'from')} -> "
                           f"{_cell(r, 'to')}: '{end}' is not a container (CNT-) or actor (ACT-) of this concept",
                           f"{path}:{r.line}")
                   for r in relations for end in dict.fromkeys((_cell(r, "from"), _cell(r, "to")))
                   if end not in known]
            out += bad or [_result("diagram.relation-endpoint", CheckStatus.PASSED,
                                   "every relation joins containers or actors of this concept", path)]
        return out

    def kept_section(self, art: Artifact, root: Path) -> str | None:
        """KEPT_CONCEPT while `relations` has no rows and the `diagram` section is hand-written; else None."""
        if self._tables(art.path)[2]:
            return None
        found = _section_re("diagram").search(art.path.read_bytes().decode("utf-8"))
        if found is None or is_generated(art, root, "diagram", found.group(2)):
            return None
        return KEPT_CONCEPT

    def diagrams(self, art: Artifact, root: Path) -> list[HostDiagram]:
        path = art.path
        containers, actors, relations = self._tables(path)
        schema = SCHEMAS["c4-container"]
        taken: set[str] = set()
        ids: dict[str, str] = {}
        refs: dict[str, RowRef] = {}
        nodes = []
        if relations:  # no relation yet: nothing is drawn (the section says no data yet)
            for section, rows in (("containers", containers), ("actors", actors)):
                for r in rows:
                    rid = _plain(r.cells[0])
                    if rid in ids:
                        continue
                    ids[rid] = diagram_id(rid, schema, taken)
                    if section == "containers":
                        tech = _cell(r, "technology")
                        kind, name = ("database" if is_database(tech) else "container"), _cell(r, "container")
                    else:
                        tech, kind, name = "", _cell(r, "kind").lower(), _cell(r, "name")
                    nodes.append(Node(ids[rid], kind, name or rid, "", "all", _cell(r, "source"), r.line, tech=tech))
                    refs[ids[rid]] = RowRef(section, rid, r.line)
        edges = []
        seen: dict[str, int] = {}
        for r in relations:
            src, dst = _cell(r, "from"), _cell(r, "to")
            a, b = ids.get(src, src), ids.get(dst, dst)  # an unknown end keeps its raw id (checks fail it first)
            edges.append(Edge(a, b, _cell(r, "label"), _cell(r, "data"), _cell(r, "personal"), "all",
                              _cell(r, "source"), r.line, tech=_cell(r, "technology")))
            refs[edge_ref_key(a, b, seen)] = RowRef("relations", f"{src} -> {dst}", r.line)
        d = Diagram("c4-container", nodes, edges, [], path)
        return [HostDiagram("concept", d, refs, path.parent / path.stem, True, "diagram", "")]


register(ConceptAdapter())


# --- interface-spec (knowledge/architecture/interfaces/<slug>.md) ------------------------------------

_PARTICIPANT_KINDS = {"actor": "actor", "system": "system", "provider": "system"}  # host Kind -> sequence kind
_PARTICIPANT_IDS = {"actor": re.compile(r"^(?:ROLE|ACT)-\d+$"), "system": re.compile(r"^SYS-\d+$"),
                    "provider": re.compile(r"^SYS-\d+$")}
_PARTICIPANT_ID_TEXT = {"actor": "a ROLE- or ACT- id", "system": "a SYS- id", "provider": "a SYS- id"}
_UNFILLED = re.compile(r"^(?:[A-Z]+-NNN|<.*)$")
_CONTRACT_BLOCK = re.compile(r"```ya?ml[ \t]*\r?\n(.*?)```", re.DOTALL)
_NAME_BEFORE = r"(?<![\w/{}-])"  # an operation name is not part of a longer word or path
_NAME_AFTER = r"(?![\w/{}-]|\.\w)"


def contract_operations(contract_section: str) -> list[str]:
    """Names of the operations of the one YAML block of an interface spec's `contract` section, in document order
    (none when there is not exactly one block or it does not parse as a mapping). OpenAPI: every `operationId` and
    every `METHOD /path` (method in upper case) under `paths`. AsyncAPI 2.x: every channel name and every
    `operationId` of its `publish`/`subscribe`; 3.x: every key of `operations` (the operation id) and every channel
    key and `address`."""
    import yaml  # the contract's own reader (architecture_checks); loaded only for interface specs

    from .architecture_checks import HTTP_METHODS  # lazy: architecture_checks imports this module

    blocks = _CONTRACT_BLOCK.findall(contract_section)
    try:
        doc = yaml.safe_load(blocks[0]) if len(blocks) == 1 else None
    except yaml.YAMLError:
        doc = None
    if not isinstance(doc, dict):
        return []

    def mapping(value) -> dict:
        return value if isinstance(value, dict) else {}

    names: list[str] = []
    if doc.get("openapi") is not None:
        for route, item in mapping(doc.get("paths")).items():
            for method, op in mapping(item).items():
                if str(method).lower() in HTTP_METHODS:
                    names.append(f"{str(method).upper()} {route}")
                    if mapping(op).get("operationId"):
                        names.append(str(op["operationId"]))
    elif doc.get("asyncapi") is not None:
        for channel, item in mapping(doc.get("channels")).items():
            names.append(str(channel))
            if mapping(item).get("address"):
                names.append(str(item["address"]))
            for action in ("publish", "subscribe"):
                op = mapping(mapping(item).get(action))
                if op.get("operationId"):
                    names.append(str(op["operationId"]))
        names += [str(key) for key in mapping(doc.get("operations"))]
    return list(dict.fromkeys(n for n in names if n.strip()))


def names_operation(message: str, operations: list[str]) -> bool:
    """`message` names one of `operations` as a whole word: an operation id or channel name not inside a longer one,
    a `METHOD /path` with the method in any case and the path exactly."""
    for op in operations:
        method, _, route = op.partition(" ")
        if route.startswith("/") and method.isalpha():
            pattern = rf"(?<![A-Za-z])(?i:{method})\s+{re.escape(route)}{_NAME_AFTER}"
        else:
            pattern = rf"{_NAME_BEFORE}{re.escape(op)}{_NAME_AFTER}"
        if re.search(pattern, message):
            return True
    return False


class InterfaceAdapter:
    """`knowledge/architecture/interfaces/<slug>.md`: one `sequence` diagram (key `interface`, section `diagram`,
    files `<slug>.business|tech.mmd|drawio` beside the host). The `participants` rows are lifelines in table order
    (`actor` an actor, `system` and `provider` a system); the `flow` rows are the messages in table order (`#` the
    order, Message the text, Data shown in the technical view). The tables have no Audience column: every row is in
    both views. Nothing is drawn while `flow` has no rows. A participant `Id` cites an id defined elsewhere in
    `knowledge/` (`actor`: a `ROLE-` of the domain or an `ACT-` of a concept; `system`, `provider`: a `SYS-`); the
    participants table defines nothing (`knowledge_checks.REFERENCE_TABLES`)."""
    host_type = "interface-spec"

    @staticmethod
    def _tables(path: Path) -> tuple[list, list]:
        """(participants, flow): real rows, the template's placeholder rows left out."""
        participants = [r for r in _real_rows(path, "participants") if not _UNFILLED.match(_plain(r.cells[0]))]
        flow = [r for r in table_rows(path, "flow") if r.cells and not is_placeholder(r)
                and not any(_UNFILLED.match(_cell(r, c)) for c in ("from", "to"))]
        return participants, flow

    def checks(self, art: Artifact, root: Path) -> list[CheckResult]:
        """`diagram.participant`: a participant's Kind is `actor`, `system` or `provider`, its Id fits the kind, and
        no Id is listed twice. `diagram.provider`: exactly one provider (none is fine while the flow is empty).
        `diagram.flow-endpoint`: a message's From and To are participants. `diagram.contract-operation` (a warning):
        a message to the provider names an operation of the contract (`contract_operations`). Nothing while the
        tables have no such rows."""
        path = art.path
        participants, flow = self._tables(path)
        out: list[CheckResult] = []
        if participants:
            bad, seen = [], set()
            for r in participants:
                pid, kind = _plain(r.cells[0]), _cell(r, "kind").lower()
                if kind not in _PARTICIPANT_KINDS:
                    bad.append(_result("diagram.participant", CheckStatus.FAILED, f"participant {pid}: Kind "
                                       f"'{_cell(r, 'kind')}' is not actor, system or provider", f"{path}:{r.line}"))
                elif not _PARTICIPANT_IDS[kind].match(pid):
                    bad.append(_result("diagram.participant", CheckStatus.FAILED, f"participant {pid}: Kind {kind} "
                                       f"needs {_PARTICIPANT_ID_TEXT[kind]}", f"{path}:{r.line}"))
                if pid in seen:
                    bad.append(_result("diagram.participant", CheckStatus.FAILED, f"participant {pid} is listed "
                                       "twice; keep one row", f"{path}:{r.line}"))
                seen.add(pid)
            out += bad or [_result("diagram.participant", CheckStatus.PASSED,
                                   "every participant is an actor, system or provider with a fitting id", path)]
        providers = [r for r in participants if _cell(r, "kind").lower() == "provider"]
        if len(providers) > 1:
            out.append(_result("diagram.provider", CheckStatus.FAILED, "more than one provider ("
                               f"{', '.join(_plain(r.cells[0]) for r in providers)}); exactly one participant offers "
                               "this interface", f"{path}:{providers[1].line}"))
        elif flow and not providers:
            out.append(_result("diagram.provider", CheckStatus.FAILED, "no provider among the participants; mark the "
                               "system that offers this interface as provider", path))
        elif providers:
            out.append(_result("diagram.provider", CheckStatus.PASSED, "one provider", path))
        if flow:
            known = {_plain(r.cells[0]) for r in participants}
            bad = [_result("diagram.flow-endpoint", CheckStatus.FAILED, f"message {_cell(r, '#')} "
                           f"{_cell(r, 'from')} -> {_cell(r, 'to')}: '{end}' is not a participant of this interface",
                           f"{path}:{r.line}")
                   for r in flow for end in dict.fromkeys((_cell(r, "from"), _cell(r, "to"))) if end not in known]
            out += bad or [_result("diagram.flow-endpoint", CheckStatus.PASSED,
                                   "every message joins participants of this interface", path)]
        if len(providers) == 1:
            provider = _plain(providers[0].cells[0])
            calls = [r for r in flow if _cell(r, "to") == provider]
            if calls:
                operations = contract_operations(art.sections.get("contract", ""))
                warn = [_result("diagram.contract-operation", CheckStatus.UNVERIFIED, f"message {_cell(r, '#')} "
                                f"to the provider {provider}: '{_cell(r, 'message')}' names no operation of the "
                                "contract; name its operationId or METHOD /path", f"{path}:{r.line}")
                        for r in calls if not names_operation(_cell(r, "message"), operations)]
                out += warn or [_result("diagram.contract-operation", CheckStatus.PASSED,
                                        "every message to the provider names an operation of the contract", path)]
        return out

    def diagrams(self, art: Artifact, root: Path) -> list[HostDiagram]:
        path = art.path
        participants, flow = self._tables(path)
        schema = SCHEMAS["sequence"]
        taken: set[str] = set()
        ids: dict[str, str] = {}
        refs: dict[str, RowRef] = {}
        nodes = []
        if flow:  # no message yet: nothing is drawn (the section says no data yet)
            for r in participants:
                pid = _plain(r.cells[0])
                if pid in ids:
                    continue
                ids[pid] = diagram_id(pid, schema, taken)
                kind = _cell(r, "kind").lower()
                nodes.append(Node(ids[pid], _PARTICIPANT_KINDS.get(kind, kind), _cell(r, "name") or pid, "", "all",
                                  _cell(r, "source"), r.line))
                refs[ids[pid]] = RowRef("participants", pid, r.line)
        edges = []
        seen: dict[str, int] = {}
        for r in flow:
            src, dst = _cell(r, "from"), _cell(r, "to")
            a, b = ids.get(src, src), ids.get(dst, dst)  # an unknown end keeps its raw id (checks fail it first)
            edges.append(Edge(a, b, _cell(r, "message"), _cell(r, "data"), "", "all", _cell(r, "source"), r.line,
                              order=_cell(r, "#")))
            refs[edge_ref_key(a, b, seen)] = RowRef("flow", _cell(r, "#"), r.line)
        d = Diagram("sequence", nodes, edges, [], path)
        return [HostDiagram("interface", d, refs, path.parent / path.stem, True, "diagram", "")]


register(InterfaceAdapter())
