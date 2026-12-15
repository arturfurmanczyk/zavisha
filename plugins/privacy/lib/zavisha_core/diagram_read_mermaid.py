"""Readers of Mermaid files: a flowchart, a state diagram and a class diagram into an `ImportedView` (ids are the
Mermaid ids, no boxes), and a sequence diagram read back only as `render`'s reference.

Each reader takes the subset the writers produce plus the basics of a hand-written sketch; any other line is a
ValueError `line N: ...`. Standard library only.
"""
from __future__ import annotations

import re
from collections.abc import Callable

from .diagram_mermaid import (CLASS_RESERVED_IDS, NOTE, RESERVED_IDS, SEQUENCE_RESERVED_IDS, STATE_RESERVED_IDS,
                              plain_hyphen_id)
from .diagram_view import HOST_MARKER, ImportedEdge, ImportedGroup, ImportedNode, ImportedView, numbered_keys

# --- Mermaid -----------------------------------------------------------------------------------------

_WORD = r"[\w\u0080-\uffff]"
_ID = rf"{_WORD}+(?:-{_WORD}+)*"  # a hyphen only between word characters, so `A-->B` still splits
_ID_RE = re.compile(_ID)
_ENTITY = re.compile(r"#(\w+);")
_ENTITIES = {"35": "#", "amp": "&", "quot": '"', "124": "|", "lt": "<", "gt": ">"}
# (opening, closing, kind_hint); the longer openings come first
_SHAPES = (("([", "])", "round"), ("[(", ")]", "cylinder"), ("[[", "]]", "external"), ("((", "))", "rect"),
           ("[", "]", "rect"), ("(", ")", "rect"), ("{", "}", "rect"), (">", "]", "rect"))
_PLAIN_LINK = re.compile(r"<?(?:-{2,}>|-{3,}|={2,}>|={3,}|-\.+->|-\.+-)")
_TEXT_LINKS = tuple(re.compile(p) for p in (r"--\s+(.+?)\s+(?:-->|---)", r"-\.\s+(.+?)\s+\.->",
                                            r"==\s+(.+?)\s+(?:==>|===)"))
_SKIPPED = ("classdef", "class", "linkstyle", "click", "direction", "accTitle", "accDescr")
_MERMAID_DIRS = ("LR", "RL", "TB", "TD", "BT")


def _unescape(text: str) -> str:
    return _ENTITY.sub(lambda m: _ENTITIES.get(m.group(1), m.group(0)), text)


def _plain_id(mid: str) -> str:
    """Table id of a Mermaid id: the `_` the writer adds to a reserved flowchart word is taken off again, and so is
    the escape of a hyphenated id."""
    plain = plain_hyphen_id(mid)
    if plain is not None:
        return plain
    return mid[:-1] if mid.endswith("_") and mid.rstrip("_").lower() in RESERVED_IDS else mid


def _label(raw: str) -> str:
    raw = raw.strip()
    if len(raw) >= 2 and raw[0] == raw[-1] == '"':
        raw = raw[1:-1]
    return _unescape(raw)


class _MermaidReader:
    def __init__(self) -> None:
        self.nodes: dict[str, list] = {}  # id -> [label, kind_hint, group]
        self.groups: dict[str, list] = {}  # id -> [label, dashed, parent]
        self.edges: list[tuple[str, str, str]] = []
        self.stack: list[str] = []

    def node(self, text: str, pos: int) -> tuple[str, int] | None:
        m = _ID_RE.match(text, pos)
        if m is None:
            return None
        nid, pos = _plain_id(m.group()), m.end()
        label, hint = None, "rect"
        for opening, closing, shape in _SHAPES:
            if not text.startswith(opening, pos):
                continue
            start = pos + len(opening)
            if text.startswith('"', start):
                end_quote = text.find('"', start + 1)
                if end_quote < 0 or not text.startswith(closing, end_quote + 1):
                    raise ValueError(f"unclosed label of {nid}")
                label, pos = text[start + 1:end_quote], end_quote + 1 + len(closing)
            else:
                end = text.find(closing, start)
                if end < 0:
                    raise ValueError(f"unclosed label of {nid}")
                label, pos = text[start:end], end + len(closing)
            hint = shape
            break
        cls = re.compile(r":::[\w-]+").match(text, pos)
        if cls:
            pos = cls.end()
        entry = self.nodes.get(nid)
        group = self.stack[-1] if self.stack else None
        if entry is None:
            self.nodes[nid] = [nid, "rect", group]
            entry = self.nodes[nid]
        elif entry[2] is None and group is not None:
            entry[2] = group
        if label is not None:
            entry[0], entry[1] = _unescape(label.strip()), hint
        return nid, pos

    def link(self, text: str, pos: int) -> tuple[str, int] | None:
        m = _PLAIN_LINK.match(text, pos)
        label = ""
        if m:
            pos = m.end()
            bar = re.compile(r'\s*\|\s*("[^"]*"|[^|]*)\|').match(text, pos)
            if bar:
                label, pos = _label(bar.group(1)), bar.end()
            return label, pos
        for rx in _TEXT_LINKS:
            m = rx.match(text, pos)
            if m:
                return _label(m.group(1)), m.end()
        return None

    def statement(self, line: str) -> None:
        pos = 0
        first = self.node(line, pos)
        if first is None:
            raise ValueError(f"cannot read {line!r}")
        prev, pos = first
        while True:
            while pos < len(line) and line[pos] == " ":
                pos += 1
            if pos >= len(line):
                return
            lk = self.link(line, pos)
            if lk is None:
                raise ValueError(f"cannot read {line[pos:]!r}")
            label, pos = lk
            while pos < len(line) and line[pos] == " ":
                pos += 1
            nxt = self.node(line, pos)
            if nxt is None:
                raise ValueError("an arrow needs a node after it")
            self.edges.append((prev, nxt[0], label))
            prev, pos = nxt

    def subgraph(self, rest: str) -> None:
        m = re.fullmatch(rf"({_ID})\s*\[(.*)\]", rest)
        if m:
            gid, label = _plain_id(m.group(1)), _label(m.group(2))
        else:
            gid = label = _label(rest)
            if not gid:
                raise ValueError("a subgraph needs a name")
            if not re.fullmatch(_ID, gid):
                gid = re.sub(r"\s+", "_", gid)
        self.groups.setdefault(gid, [label, False, self.stack[-1] if self.stack else None])
        self.stack.append(gid)


_GENERATED = NOTE[:len("%% generated by diagram.py")]  # the start of the writers' note: the file carries their ids


def _statements(text: str, is_header: Callable[[str], bool], name: str) -> list[tuple[int, str]]:
    """(line number, stripped line) of every statement after the header: blank lines and `%%` comments left out.
    ValueError `line N: only <name> is read` when the first statement is not the header, or there is none."""
    lines = [(number, raw.strip()) for number, raw in enumerate(text.replace("\r\n", "\n").split("\n"), 1)]
    found = [(number, line) for number, line in lines if line and not line.startswith("%%")]
    if not found:
        raise ValueError(f"line 1: only {name} is read")
    number, first = found[0]
    if not is_header(first):
        raise ValueError(f"line {number}: only {name} is read")
    return found[1:]


def _generated(text: str) -> bool:
    """Does the file carry the writers' note, or the host marker of a file the check script drew from a host (so its
    Mermaid ids are the table ids)?"""
    return any(raw.strip().startswith((_GENERATED, f"%% {HOST_MARKER}:"))
               for raw in text.replace("\r\n", "\n").split("\n"))


def _view(has_ids: bool, groups: list[ImportedGroup], nodes: list[ImportedNode],
          edges: list[tuple[str, str, str]]) -> ImportedView:
    """The view of a Mermaid file: its edges `(src, dst, label)` keyed `src->dst[#n]` in file order (no waypoints)."""
    keys = numbered_keys((src, dst) for src, dst, _ in edges)
    imported = [ImportedEdge(k, src, dst, label, ()) for k, (src, dst, label) in zip(keys, edges)]
    return ImportedView(nodes, groups, imported, has_ids, "mmd")


def _flowchart_header(line: str) -> bool:
    m = re.fullmatch(r"(?:flowchart|graph)(?:\s+(\w+))?", line.rstrip(";").strip())
    return m is not None and not (m.group(1) and m.group(1) not in _MERMAID_DIRS)


def read_mermaid(text: str) -> ImportedView:
    """Read a Mermaid `flowchart`/`graph` into a view (ids are the Mermaid ids, no boxes).

    ValueError `line N: ...` for a line it cannot read; only flowcharts are read."""
    reader = _MermaidReader()
    dashed: set[str] = set()
    for number, line in _statements(text, _flowchart_header, "flowchart"):
        line = line.rstrip(";").strip()
        if not line:  # a lone `;` is an empty statement
            continue
        word = line.split(None, 1)[0]
        try:
            if word == "end":
                if not reader.stack:
                    raise ValueError("'end' without a subgraph")
                reader.stack.pop()
            elif word == "subgraph":
                reader.subgraph(line[len(word):].strip())
            elif word == "style":
                parts = line.split(None, 2)
                if len(parts) == 3 and "stroke-dasharray" in parts[2]:
                    dashed.add(_plain_id(parts[1]))
            elif word.lower() in (w.lower() for w in _SKIPPED):
                continue
            else:
                reader.statement(line)
        except ValueError as exc:
            raise ValueError(f"line {number}: {exc}") from exc
    if reader.stack:
        raise ValueError(f"line {len(text.splitlines())}: subgraph '{reader.stack[-1]}' is not closed with 'end'")
    return _view(_generated(text),
                 [ImportedGroup(gid, label, gid in dashed, parent, None, gid)
                  for gid, (label, _, parent) in reader.groups.items()],
                 [ImportedNode(nid, label, hint, group, None, nid)
                  for nid, (label, hint, group) in reader.nodes.items()],
                 reader.edges)


# --- Mermaid sequence diagrams (render's reference only) ---------------------------------------------------

_SEQUENCE_PARTICIPANT = re.compile(r"(actor|participant)\s+(\S+)\s+as\s+(.*)")
_SEQUENCE_MESSAGE = re.compile(r"([^\s>-]+(?:-[^\s>-]+)*)->>([^\s:]+):\s?(.*)")
_SEQUENCE_ENTITIES = {**_ENTITIES, "59": ";"}


def _sequence_id(mid: str) -> str:
    plain = plain_hyphen_id(mid)
    if plain is not None:
        return plain
    return mid[:-1] if mid.endswith("_") and mid[:-1].rstrip("_").lower() in SEQUENCE_RESERVED_IDS else mid


def read_sequence_reference(text: str) -> ImportedView:
    """Read back a `sequenceDiagram` as `to_sequence_mermaid` writes it (participants with `as`, `a->>b: text`
    messages), so `render` can tell the last render of a sequence `.drawio` from hand edits. Not an import reader:
    ValueError `line N: ...` for any other line."""
    nodes: list[ImportedNode] = []
    edges: list[tuple[str, str, str]] = []

    def plain(raw: str) -> str:
        return _ENTITY.sub(lambda m: _SEQUENCE_ENTITIES.get(m.group(1), m.group(0)), raw.strip())

    for number, line in _statements(text, lambda line: line == "sequenceDiagram", "sequenceDiagram"):
        participant = _SEQUENCE_PARTICIPANT.fullmatch(line)
        message = _SEQUENCE_MESSAGE.fullmatch(line)
        if participant:
            pid = _sequence_id(participant.group(2))
            nodes.append(ImportedNode(pid, plain(participant.group(3)),
                                      "round" if participant.group(1) == "actor" else "rect", None, None, pid))
        elif message:
            edges.append((_sequence_id(message.group(1)), _sequence_id(message.group(2)), plain(message.group(3))))
        else:
            raise ValueError(f"line {number}: not a participant or a message")
    return _view(True, [], nodes, edges)


# --- Mermaid state diagrams ----------------------------------------------------------------------------

_STATE = r"(?:\[\*\]|\w+)"
_STATE_LINE = re.compile(r'state\s+(?:"([^"]*)"\s+as\s+)?(\w+)\s*(\{)?')
_STATE_LINK = re.compile(rf"({_STATE})\s*-->\s*({_STATE})(?:\s*:\s*(.*))?")
_STATE_NAME = re.compile(r"(\w+)\s*:\s*(.*)")


def _state_id(mid: str) -> str:
    """Table id of a state's Mermaid id: the `_` the writer adds to a reserved word is taken off again."""
    return mid[:-1] if mid.endswith("_") and mid.rstrip("_").lower() in STATE_RESERVED_IDS else mid


def read_state_mermaid(text: str) -> ImportedView:
    """Read a Mermaid `stateDiagram` / `stateDiagram-v2` into a view (ids are the Mermaid ids, no boxes).

    Reads `state "Name" as id`, `id : Name`, `[*] --> id` (kind hint `thick`: initial), `id --> [*]` (`double`:
    final), `a --> b` and `a --> b : text`. A `[*] --> id : text` (a transition from the implicit initial, which a
    host lifecycle writes) is a node `[*]` (hint `dot`, as the draw.io dot reads) and an edge `[*]` -> id. A
    `state X {` ... `}` block is reported as a group (`dashed` False) with its states as members; an id that opens a
    block is that group only, so a transition to or from it names the group (the import reports it as not ending at
    a state, as a box in a `.drawio` file is). ValueError `line N: ...` for any other line."""
    nodes: dict[str, list] = {}  # id -> [label, kind_hint, group]
    groups: dict[str, list] = {}  # id -> [label, parent]
    edges: list[tuple[str, str, str]] = []
    stack: list[str] = []

    def state(mid: str, label: str | None = None) -> str:
        sid = _state_id(mid)
        entry = nodes.setdefault(sid, [sid, "rect", stack[-1] if stack else None])
        if label is not None:
            entry[0] = _unescape(label.strip())
        return sid

    for number, line in _statements(text, lambda line: line in ("stateDiagram", "stateDiagram-v2"), "stateDiagram"):
        if line.split(None, 1)[0] in ("classDef", "class", "style"):  # colours (a state of such an id is escaped)
            continue
        if line == "}":
            if not stack:
                raise ValueError(f"line {number}: '}}' without a 'state ... {{' block")
            stack.pop()
            continue
        m = _STATE_LINE.fullmatch(line)
        if m:
            label, mid, block = m.groups()
            if block:
                gid = _state_id(mid)
                groups.setdefault(gid, [_unescape(label.strip()) if label is not None else gid,
                                        stack[-1] if stack else None])
                stack.append(gid)
            else:
                state(mid, label)
            continue
        m = _STATE_LINK.fullmatch(line)
        if m:
            src, dst, label = m.groups()
            if src == "[*]" and dst == "[*]":
                raise ValueError(f"line {number}: '[*] --> [*]' joins no state")
            if src == "[*]" and label is not None and label.strip():
                nodes.setdefault("[*]", ["", "dot", None])
                edges.append(("[*]", state(dst), _unescape(label.strip())))
            elif src == "[*]":
                nodes[state(dst)][1] = "thick"
            elif dst == "[*]":
                sid = state(src)
                if nodes[sid][1] != "thick":
                    nodes[sid][1] = "double"
            else:
                edges.append((state(src), state(dst), _unescape((label or "").strip())))
            continue
        m = _STATE_NAME.fullmatch(line)
        if m:
            state(m.group(1), m.group(2))
            continue
        raise ValueError(f"line {number}: cannot read {line!r}")
    if stack:
        raise ValueError(f"line {len(text.splitlines())}: state block '{stack[-1]}' is not closed with '}}'")
    for gid, entry in groups.items():  # a composite state is a group, not also a state of the same id
        named = nodes.pop(gid, None)
        if named is not None and entry[0] == gid:
            entry[0] = named[0]
    return _view(_generated(text),
                 [ImportedGroup(gid, label, False, parent, None, gid) for gid, (label, parent) in groups.items()],
                 [ImportedNode(sid, label, hint, group, None, sid) for sid, (label, hint, group) in nodes.items()],
                 edges)


# --- Mermaid class diagrams ----------------------------------------------------------------------------

_CLASS_LINE = re.compile(r'class\s+(\w+)(?:\s*\["([^"]*)"\])?')
_NAMESPACE_LINE = re.compile(r"namespace\s+(\w+)\s*\{")
_CLASS_LINK = re.compile(r'(\w+)\s*(?:"([^"]*)"\s*)?(?:-->|--)\s*(?:"([^"]*)"\s*)?(\w+)(?:\s*:\s*(.*))?')


def _class_id(mid: str) -> str:
    """Table id of a class's Mermaid id: the `_` the writer adds to a reserved word is taken off again."""
    return mid[:-1] if mid.endswith("_") and mid.rstrip("_").lower() in CLASS_RESERVED_IDS else mid


def read_class_mermaid(text: str) -> ImportedView:
    """Read a Mermaid `classDiagram` into a view (ids are the Mermaid ids, no boxes; every class has hint `rect`).

    Reads `class id["Name"]`, `class id`, and relations `a --> b`, `a -- b`, each with an optional `: verb` and
    optional quoted multiplicities on both sides (`a "1" --> "0..*" b : verb`), which come back in the label as the
    technical view writes it: `verb (1 : 0..*)`. A `namespace X {` ... `}` block is reported as a group (`dashed`
    False) with its classes as members. ValueError `line N: ...` for any other line."""
    nodes: dict[str, list] = {}  # id -> [label, group]
    groups: dict[str, list] = {}  # id -> [label, parent]
    edges: list[tuple[str, str, str]] = []
    stack: list[str] = []

    def concept(mid: str, label: str | None = None) -> str:
        cid = _class_id(mid)
        entry = nodes.setdefault(cid, [cid, stack[-1] if stack else None])
        if label is not None:
            entry[0] = _unescape(label.strip())
        return cid

    for number, line in _statements(text, lambda line: line == "classDiagram", "classDiagram"):
        if line == "}":
            if not stack:
                raise ValueError(f"line {number}: '}}' without a 'namespace ... {{' block")
            stack.pop()
            continue
        m = _NAMESPACE_LINE.fullmatch(line)
        if m:
            gid = _class_id(m.group(1))
            groups.setdefault(gid, [gid, stack[-1] if stack else None])
            stack.append(gid)
            continue
        m = _CLASS_LINE.fullmatch(line)
        if m:
            cid = concept(m.group(1), m.group(2))
            if stack:  # declared inside a namespace: a member, even when a relation named it first
                nodes[cid][1] = stack[-1]
            continue
        m = _CLASS_LINK.fullmatch(line)
        if m:
            src, left, right, dst, verb = m.groups()
            label = _unescape((verb or "").strip())
            if left is not None or right is not None:
                sides = f"{_unescape((left or '').strip())} : {_unescape((right or '').strip())}".strip()
                label = f"{label} ({sides})" if label else f"({sides})"
            edges.append((concept(src), concept(dst), label))
            continue
        raise ValueError(f"line {number}: cannot read {line!r}")
    if stack:
        raise ValueError(f"line {len(text.splitlines())}: namespace '{stack[-1]}' is not closed with '}}'")
    return _view(_generated(text),
                 [ImportedGroup(gid, label, False, parent, None, gid) for gid, (label, parent) in groups.items()],
                 [ImportedNode(cid, label, "rect", group, None, cid) for cid, (label, group) in nodes.items()],
                 edges)
