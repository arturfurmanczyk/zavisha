"""Writing the tables of an estimate: only the rows or cells asked for change, every other byte stays."""
from __future__ import annotations

from pathlib import Path

from .chain import _atomic_write
from .diagram_table_write import _ending, _locate, _row_text, _set_cells, _Table
from .knowledge_checks import _SEPARATOR_CELL_RE, _split_row


def _table(lines: list[str], section: str) -> _Table:
    table = _locate(lines, (section,)).get(section)
    if table is None:
        raise ValueError(f"no table in section '{section}'")
    return table


def _one_line(table: _Table, section: str, values: dict[str, str]) -> dict[str, str]:
    """`values` with line breaks made spaces; raises when a name is not a column of the table."""
    missing = [name for name in values if name.lower() not in table.header]
    if missing:
        raise ValueError(f"table in section '{section}' has no column {', '.join(missing)}")
    return {name: " ".join(value.splitlines()) for name, value in values.items()}


def _is_separator(line: str) -> bool:
    cells = _split_row(_ending(line)[0])
    return any(cells) and all(_SEPARATOR_CELL_RE.match(c) for c in cells if c)


def replace_rows(text: str, section: str, rows: list[dict[str, str]]) -> str:
    """`text` with all body rows of the first table of `section` replaced by `rows` ({column: cell})."""
    lines = text.splitlines(keepends=True)
    table = _table(lines, section)
    new = [_row_text(table.header, _one_line(table, section, row)) for row in rows]
    start = table.first + 1
    if start < len(lines) and _is_separator(lines[start]):
        start += 1
    end = max(start, table.last + 1)
    newline = _ending(lines[table.first])[1] or "\n"
    head = lines[:start]
    block = newline.join(new)
    if new:
        if not _ending(head[-1])[1]:
            head[-1] += newline
        # The last new row ends as the last old line did, so a file without a final line break stays one.
        block += _ending(lines[end - 1])[1]
    return "".join(head) + block + "".join(lines[end:])


def edit_row(text: str, section: str, line: int, values: dict[str, str]) -> str:
    """`text` with the named cells of the row at the 1-based file line `line` changed."""
    lines = text.splitlines(keepends=True)
    table = _table(lines, section)
    index = line - 1
    if index not in table.body:
        raise ValueError(f"line {line} is not a row of the first table in section '{section}'")
    lines[index] = _set_cells(lines[index], table.header, _one_line(table, section, values))
    return "".join(lines)


def write_text(path: Path, text: str) -> None:
    """Atomic replace of `path`: UTF-8, line endings as given."""
    _atomic_write(Path(path), text)
