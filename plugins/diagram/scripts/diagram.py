# /// script
# requires-python = ">=3.11"
# dependencies = ["pyyaml>=6", "jsonschema>=4"]
# ///
"""Diagrams: uv run --script diagram.py {new --type T --slug S | sketch --slug S [--audience A] | render PATH [--force] [--explain]
                                      | check PATH [--explain]
                                      | diff FILE | import FILE --apply [--by ROLE] [--expect N]
                                      | promote SKETCH --type T --slug S
                                      | renderers | setup [--pictures auto|off] [--sections required|suggested|off]} [--root PATH]

new and sketch create knowledge/diagrams/... from a template and list it in knowledge/index.md (never overwrite).
render writes the Mermaid and draw.io files next to the artifact, then PNG and SVG pictures through draw.io Desktop
(or mermaid-cli) as `diagrams.pictures` in .zavisha/config.yml allows (missing key: auto); check verifies the
artifact and its generated files. diff prints what an edited .drawio or .mmd changed against the tables and writes
nothing; import --apply writes those changes into the tables (a new draft; run render next; --expect N refuses
when the file no longer gives the N changes diff showed). A file the check script drew from a host (its
zavisha-host marker names the host) is compared with the host's tables and imported into the host rows; PROC-NNN and
sequence files are refused. promote turns a
sketch into a diagram. The target is `<stem>.md` for `<stem>.business|tech.drawio|mmd`, else give --into and --view. renderers lists the picture renderers found on this computer (read-only);
setup writes only diagrams.pictures and diagrams.sections into .zavisha/config.yml. Nothing is installed.
Project root: --root, else $CLAUDE_PROJECT_DIR, else the current directory. Nothing leaves the computer.
Exit codes: 0 all passed, 1 a check failed, 2 unverified or error.
"""
from __future__ import annotations

import argparse
import os
import sys
import re
from dataclasses import replace
from datetime import date
from pathlib import Path

PLUGIN = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PLUGIN / "lib"))

from zavisha_core.artifact import Artifact, parse_artifact  # noqa: E402
from zavisha_core.config import ConfigError, load_config  # noqa: E402
from zavisha_core.diagram_pictures import PICTURES_VALUES, SECTIONS_VALUES, find_renderer, renderer_report, set_pictures, set_sections  # noqa: E402
from zavisha_core.diagram_import import (  # noqa: E402
    apply_difference, describe, diff_view, read_drawio, read_mermaid, record_import, reopen_note)
from zavisha_core.diagram_host_import import (  # noqa: E402
    apply_host_difference, describe_host, file_marker, host_audience, host_diagram, host_of, plan_host_difference,
    read_host_view, refusal)
from zavisha_core.diagram_model import DIAGRAM_TYPES, parse_diagram  # noqa: E402
from zavisha_core.diagram_types import SCHEMAS  # noqa: E402
from zavisha_core.diagram_spec import (  # noqa: E402
    SKETCH_AUDIENCES, check_diagram_artifact, create_diagram, create_sketch, promote_sketch, render,
    replace_sketch_block)
from zavisha_core.results import CheckResult, CheckStatus, exit_code, format_results  # noqa: E402

TEMPLATES = PLUGIN / "templates" / "diagram"
DRAW_REFERENCES = PLUGIN / "skills" / "draw" / "references"  # read at call time, tests replace it
NOTE_START = "--- for the agent, do not show to the user: {title} ---"
NOTE_END = "--- end of text for the agent ---"


def _note(title: str, body: str) -> str:
    return NOTE_START.format(title=title) + "\n" + body.strip() + "\n" + NOTE_END + "\n"


def _read_reference(path: Path) -> str | None:
    try:
        return path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        return None


def _type_rules(diagram_type: str) -> str:
    path = DRAW_REFERENCES / "types" / f"{diagram_type}.md"
    body = _read_reference(path)
    if body is None:
        return f"The rules of type {diagram_type} could not be read; read {path} before you fill the tables.\n"
    return _note(f"rules of type {diagram_type}", body)


def _check(path: Path, root: Path) -> list[CheckResult]:
    art = parse_artifact(path) if path.is_file() else None
    if art is None:
        return [CheckResult("diagram.file", CheckStatus.ERROR, "file not found", str(path))]
    if not isinstance(art, Artifact):
        return [art]
    if art.meta.get("artifact") not in ("diagram", "diagram-sketch"):
        return [CheckResult("diagram.file", CheckStatus.ERROR,
                            f"artifact '{art.meta.get('artifact')}' is not a diagram or a diagram-sketch", str(path))]
    return check_diagram_artifact(art, root)


def _pictures_setting(root: Path) -> tuple[str | None, list[CheckResult]]:
    """diagrams.pictures from the project config (None: no file or no key, behaves as auto)."""
    try:
        return load_config(root).diagram_pictures, []
    except ConfigError as exc:
        return "off", [CheckResult("diagram.config", CheckStatus.UNVERIFIED,
                                   f"{exc}; pictures are skipped until the config is valid",
                                   str(root / ".zavisha" / "config.yml"))]


_VIEW_FILE = re.compile(r"^(?P<stem>.+)\.(?P<view>business|tech)\.(?:drawio|mmd)$")


def _abs(path: str, root: Path) -> Path:
    p = Path(path)
    return p if p.is_absolute() or p.exists() else root / p


# appended to the errors of a file without the zavisha-host marker that is no standalone diagram file either
NO_MARKER = ("; it has no zavisha-host marker, so it is read as a standalone diagram file (one the check script drew "
             "from a host lost its marker: run the check script again and redo the edits)")


def _source(file: Path, root: Path) -> tuple[str, bool]:
    """(the file as edits.md records it, outside the project?): never a local absolute path."""
    try:
        return file.resolve().relative_to(root.resolve()).as_posix(), False
    except ValueError:
        return file.name, True


def _record(results: list[CheckResult], root: Path, file: Path) -> list[CheckResult]:
    """Record what was applied, so render accepts this file (held changes included: the skill warns that render
    drops them, so a re-import never churns the ids of boxes already applied)."""
    if results and results[-1].status is CheckStatus.PASSED:
        try:
            note = record_import(root, file)
            if note is not None:
                results.append(note)
        except OSError as exc:
            results.append(CheckResult("diagram.import", CheckStatus.UNVERIFIED,
                                       f"applied, but could not record the import ({exc}); render may ask "
                                       "to import this file again", str(file)))
    return results


def _import_host(args, root: Path, apply: bool, file: Path, text: str, host: Path, key: str) -> list[CheckResult]:
    """`diff` / `import --apply` of a file the check script drew from `host` (its marker names the diagram `key`)."""
    check = "diagram.import" if apply else "diagram.diff"
    refused = refusal(key)
    if refused:
        return [CheckResult(check, CheckStatus.FAILED, f"{refused}; nothing written", str(file))]
    found = host_diagram(host, key, root)
    if isinstance(found, CheckResult):
        return [found]
    art, hd = found
    try:
        imported = read_host_view(text, file.suffix, hd.diagram.type)
    except Exception as exc:  # noqa: BLE001 - any failure of a hand-edited file is "unreadable", never a traceback
        return [CheckResult(check, CheckStatus.FAILED, f"cannot read {file.name}: {exc}", str(file))]
    diff = diff_view(hd.diagram, args.view or host_audience(file, hd), imported)
    edits = plan_host_difference(art, hd, diff, root)
    if apply:
        count = sum(1 for e in edits if e.written)
        if args.expect is not None and args.expect != count:
            return [CheckResult("diagram.import", CheckStatus.FAILED,
                                f"the file changed since diff ({args.expect} expected, {count} now); "
                                "run diff again", str(host))]
        source, _ = _source(file, root)
        results = apply_host_difference(host, key, root, diff, source, args.by, date.today(), TEMPLATES)
        if any(r.status is CheckStatus.SKIPPED for r in results):
            return results  # changes left out: not recorded, so render keeps the file until the tables show them
        return _record(results, root, file)
    for line in describe_host(diff, edits, host.name):
        print(line)
    note = reopen_note(art.meta, host.name) if any(e.written for e in edits) else None
    if note:
        print(note)
    return [CheckResult("diagram.diff", CheckStatus.PASSED, "difference shown; nothing written", str(host))]


def _import(args, root: Path, apply: bool) -> list[CheckResult]:
    """`diff` (apply False) and `import --apply`: compare an edited .drawio/.mmd with the tables (a file whose
    zavisha-host marker names a host: with the host's tables)."""
    check = "diagram.import" if apply else "diagram.diff"
    file = _abs(args.file, root)
    ext = file.suffix.lower()
    if ext == ".bpmn":
        return [CheckResult("diagram.import", CheckStatus.ERROR, "BPMN import comes in a later stage", str(file))]
    if ext not in (".drawio", ".mmd"):
        return [CheckResult("diagram.import", CheckStatus.ERROR,
                            f"cannot import '{file.name}': only .drawio and .mmd files", str(file))]
    if not file.is_file():
        return [CheckResult("diagram.file", CheckStatus.ERROR, "file not found", str(file))]
    marker = None if args.into else host_of(file, root)
    if marker is not None:
        try:
            text = file.read_bytes().decode("utf-8-sig").replace("\r\n", "\n")
        except (OSError, UnicodeDecodeError) as exc:
            return [CheckResult(check, CheckStatus.FAILED, f"cannot read {file.name}: {exc}", str(file))]
        if file_marker(file, root) is None:
            print("marker missing; host found by its location")
        return _import_host(args, root, apply, file, text, *marker)
    note = "" if args.into else NO_MARKER
    named = _VIEW_FILE.match(file.name)
    if args.into:
        target = _abs(args.into, root)
    elif named:
        target = file.parent / f"{named['stem']}.md"
    else:
        return [CheckResult("diagram.import", CheckStatus.ERROR,
                            f"cannot tell which diagram '{file.name}' belongs to; name it <stem>.business|tech.{ext[1:]} "
                            f"or pass --into <diagram.md> --view business|tech{note}", str(file))]
    art = parse_artifact(target) if target.is_file() else None
    if art is None:
        return [CheckResult("diagram.file", CheckStatus.ERROR, f"target diagram not found{note}", str(target))]
    if not isinstance(art, Artifact):
        return [art]
    kind = art.meta.get("artifact")
    try:
        text = file.read_bytes().decode("utf-8-sig").replace("\r\n", "\n")
    except (OSError, UnicodeDecodeError) as exc:
        return [CheckResult(check, CheckStatus.FAILED, f"cannot read {file.name}: {exc}", str(file))]
    if kind == "diagram-sketch":
        if ext != ".mmd":
            return [CheckResult(check, CheckStatus.FAILED,
                                "a sketch has no .drawio; import a .mmd file or promote the sketch", str(target))]
        if not apply:
            block = "\n".join(ln for ln in text.split("\n") if not ln.lstrip().startswith("%% generated"))
            try:
                read_mermaid(block)
            except Exception as exc:  # noqa: BLE001 - see above
                return [CheckResult(check, CheckStatus.FAILED,
                                    f"the Mermaid file cannot be read ({exc}); nothing written", str(target))]
            print("the Mermaid block of the sketch would be replaced by this file")
            return [CheckResult(check, CheckStatus.PASSED, "sketch block would be replaced; nothing written", str(target))]
        return replace_sketch_block(target, text)
    if kind != "diagram":
        return [CheckResult("diagram.file", CheckStatus.ERROR,
                            f"artifact '{kind}' is not a diagram or a diagram-sketch{note}", str(target))]
    diagram_type = str(art.meta.get("diagram_type") or "")
    s = SCHEMAS.get(diagram_type)
    if s is not None and not s.importable:
        return [CheckResult(check, CheckStatus.FAILED,
                            f"import of {diagram_type} diagrams comes in a later stage; change the {s.edge_table} "
                            "table and render", str(target))]
    view = args.view or (named["view"] if named else None)
    if view is None:
        return [CheckResult("diagram.import", CheckStatus.ERROR,
                            "--into needs --view business|tech", str(file))]
    # the reader is the target's type's, never guessed from the file (an unknown type: the flowchart reader)
    read_mmd = (s.read_mermaid if s is not None else None) or read_mermaid
    try:
        imported = read_drawio(text) if ext == ".drawio" else read_mmd(text)
    except Exception as exc:  # noqa: BLE001 - any failure of a hand-edited file is "unreadable", never a traceback
        return [CheckResult(check, CheckStatus.FAILED, f"cannot read {file.name}: {exc}", str(file))]
    d, problems = parse_diagram(target, diagram_type)
    broken = [r for r in problems if r.status is CheckStatus.FAILED]
    if broken:
        return broken
    diff = diff_view(d, view, imported)
    applicable = sum(1 for c in diff.changes if c.action != "ambiguous")
    if apply:
        if args.expect is not None and args.expect != applicable:
            return [CheckResult("diagram.import", CheckStatus.FAILED,
                                f"the file changed since diff ({args.expect} expected, {applicable} now); "
                                "run diff again", str(target))]
        source, outside = _source(file, root)
        results = _record(apply_difference(target, root, diff, source, args.by, date.today(), TEMPLATES), root, file)
        if outside and results and results[-1].status is CheckStatus.PASSED and "applied" in results[-1].message \
                and "layout only" not in results[-1].message:
            last = results[-1]
            results[-1] = replace(last, message=f"{last.message}; the file is outside the project, "
                                                f"so edits.md records only its name '{file.name}'")
        return results
    for line in describe(diff):
        print(line)
    for name in imported.other_pages:  # a .drawio with several pages: only the diagram's page is read
        print(f'page "{name}" not read (only the diagram\'s page is; render keeps it unchanged)')
    note = reopen_note(art.meta, target.name) if applicable else None
    if note:
        print(note)
    return [CheckResult("diagram.diff", CheckStatus.PASSED, "difference shown; nothing written", str(target))]


def _failure_help(results: list[CheckResult]) -> str:
    """One note with the fixes.md section of every failed or unverified check id, each id once."""
    ids: list[str] = []
    for r in results:
        if r.status in (CheckStatus.FAILED, CheckStatus.UNVERIFIED) and r.check_id not in ids:
            ids.append(r.check_id)
    if not ids:
        return ""
    path = DRAW_REFERENCES / "fixes.md"
    text = _read_reference(path)
    if text is None:
        return f"The explanations of failed checks could not be read; read {path} for the checks that failed.\n"
    sections: dict[str, str] = {}
    current = None
    for line in text.splitlines():
        m = re.fullmatch(r"## (\S+)", line)
        if m:
            current = m.group(1)
            sections[current] = line + "\n"
        elif current is not None:
            sections[current] += line + "\n"
    found = [sections[i].strip() for i in ids if i in sections]
    return _note("what the failed checks mean", "\n\n".join(found)) if found else ""


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Create, render and check diagrams.")
    parser.add_argument("--root", default=None, help="project root (default: $CLAUDE_PROJECT_DIR or cwd)")
    sub = parser.add_subparsers(dest="command", required=True)
    new = sub.add_parser("new", help="create a diagram from its template")
    new.add_argument("--type", required=True, choices=list(DIAGRAM_TYPES))
    new.add_argument("--slug", required=True)
    sketch = sub.add_parser("sketch", help="create a quick sketch")
    sketch.add_argument("--slug", required=True)
    sketch.add_argument("--audience", default="business", choices=list(SKETCH_AUDIENCES))
    for name in ("render", "check"):
        p = sub.add_parser(name)
        p.add_argument("--explain", action="store_true",
                       help="after the results, explain each failed or unverified check to the agent")
        p.add_argument("path")
        if name == "render":
            p.add_argument("--force", action="store_true",
                           help="overwrite a .drawio whose edits were never imported (they are lost)")
    for name in ("diff", "import"):
        p = sub.add_parser(name, help="compare an edited .drawio/.mmd with the tables" if name == "diff"
                           else "write the changes of an edited .drawio/.mmd into the tables")
        p.add_argument("file")
        p.add_argument("--into", default=None, help="the diagram .md when the file is not named <stem>.<view>.<ext>")
        p.add_argument("--view", default=None, choices=("business", "tech"))
        if name == "import":
            p.add_argument("--apply", action="store_true", required=True, help="write the changes")
            p.add_argument("--by", default="user", help="role recorded in edits.md (default: user)")
            p.add_argument("--expect", type=int, default=None,
                           help="number of changes diff showed; nothing is written when the file now gives another")
    promote = sub.add_parser("promote", help="turn a sketch into a diagram")
    promote.add_argument("sketch")
    promote.add_argument("--type", required=True, choices=list(DIAGRAM_TYPES))
    promote.add_argument("--slug", required=True)
    sub.add_parser("renderers", help="list the picture renderers found on this computer")
    setup = sub.add_parser("setup", help="write diagrams.pictures and/or diagrams.sections into .zavisha/config.yml")
    setup.add_argument("--pictures", choices=list(PICTURES_VALUES))
    setup.add_argument("--sections", choices=list(SECTIONS_VALUES))
    for p in sub.choices.values():  # also accept --root after the subcommand
        p.add_argument("--root", dest="sub_root", default=None, help=argparse.SUPPRESS)
    args = parser.parse_args(argv)
    root = Path(args.sub_root or args.root or os.environ.get("CLAUDE_PROJECT_DIR") or Path.cwd())
    sys.stdout.reconfigure(encoding="utf-8")
    agent_note = ""
    try:
        if args.command == "new":
            path, results = create_diagram(root, args.type, args.slug, TEMPLATES, date.today())
            if any(r.status is CheckStatus.PASSED for r in results):
                print(path)
                agent_note = _type_rules(args.type)
        elif args.command == "sketch":
            path, results = create_sketch(root, args.slug, args.audience, TEMPLATES, date.today())
            if any(r.status is CheckStatus.PASSED for r in results):
                print(path)
        elif args.command == "render":
            pictures, results = _pictures_setting(root)
            results = results + render(Path(args.path), root, find_renderer(pictures), force=args.force)
            agent_note = _failure_help(results) if args.explain else ""
        elif args.command in ("diff", "import"):
            results = _import(args, root, args.command == "import")
        elif args.command == "promote":
            results = promote_sketch(root, _abs(args.sketch, root).resolve(), args.type, args.slug, TEMPLATES,
                                     date.today())
        elif args.command == "renderers":
            pictures, results = _pictures_setting(root)
            results = results + renderer_report(pictures)
        elif args.command == "setup":
            if args.pictures is None and args.sections is None:
                parser.error("setup needs --pictures and/or --sections")
            results = []
            if args.pictures is not None:
                results += set_pictures(root, args.pictures)
            if args.sections is not None and not any(r.status is CheckStatus.FAILED for r in results):
                results += set_sections(root, args.sections)
        else:
            results = _check(Path(args.path), root)
            agent_note = _failure_help(results) if args.explain else ""
    except OSError as exc:
        results = [CheckResult("diagram.io", CheckStatus.ERROR,
                               f"cannot read or write under {root}: {type(exc).__name__}: {exc}")]
    sys.stdout.write(format_results(results))
    sys.stdout.write(agent_note)
    return exit_code(results)


if __name__ == "__main__":
    sys.exit(main())
