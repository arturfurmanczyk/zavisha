"""Hand-edited diagram files -> changes to the tables (`/diagram:import`): the public face of the import modules.

The work is split by responsibility; this module only gathers the public names, so scripts and callers keep one
import:

- `diagram_view`: what an imported file shows (`ImportedView` and its parts), how labels are cleaned, and the
  `zavisha-host` marker of a file the check script drew from a host;
- `diagram_read_drawio`: `read_drawio`, an mxfile (plain or compressed) into a view, and `drawio_marker`;
- `diagram_read_mermaid`: `read_mermaid` (flowchart), `read_state_mermaid`, `read_class_mermaid`, and
  `read_sequence_reference` (render's reference only; sequence diagrams are not imported);
- `diagram_rows`: between views and table rows (ids, kinds, edge labels, edge keys, `tables_from_view`,
  `initial_as_edges` for a host lifecycle);
- `diagram_diff`: `diff_view` compares a view with the tables, `describe` puts the changes in words;
- `diagram_table_write`: `write_tables` and the in-place edit of the rows a difference is about;
- `diagram_apply`: `apply_difference`, the only writer of diagram artifacts, with the `edits.md` register that
  host imports (`diagram_host_import`) share;
- `diagram_import_record`: the sha256 of each file import applied, for `render`.

Standard library only; reading is deterministic. None of these modules imports `diagram_drawio`.
"""
from __future__ import annotations

from .diagram_apply import (EDITS_FILE, apply_difference, edits_register, next_edit, reopen_note,
                            write_with_register)
from .diagram_diff import (ACTIONS, ONE_SIDED, Change, Difference, describe, diff_view, drop_groups,
                           groups_left_out)
from .diagram_import_record import IMPORTED_FILE, imported_digest, record_import
from .diagram_read_drawio import MAX_DIAGRAM_BYTES, PAGE_MARKER, drawio_marker, read_drawio
from .diagram_read_mermaid import read_class_mermaid, read_mermaid, read_sequence_reference, read_state_mermaid
from .diagram_rows import (edge_keys, initial_as_edges, kind_for_shape, parse_edge_label, tables_from_view,
                           view_edge_rows)
from .diagram_table_write import write_tables
from .diagram_view import (EMPTIED, HOST_MARKER, MARKERS_REMOVED, ImportedEdge, ImportedGroup, ImportedNode,
                           ImportedView, clean_label, edges_in_order, key, same_content)

__all__ = [
    "ACTIONS", "EDITS_FILE", "EMPTIED", "HOST_MARKER", "IMPORTED_FILE", "MARKERS_REMOVED", "MAX_DIAGRAM_BYTES",
    "ONE_SIDED", "PAGE_MARKER", "Change", "Difference", "ImportedEdge", "ImportedGroup", "ImportedNode",
    "ImportedView", "apply_difference", "clean_label", "describe", "diff_view", "drawio_marker", "drop_groups",
    "edge_keys", "edges_in_order", "edits_register", "groups_left_out", "imported_digest", "initial_as_edges", "key",
    "kind_for_shape", "next_edit", "parse_edge_label", "read_class_mermaid", "read_drawio", "read_mermaid",
    "read_sequence_reference", "read_state_mermaid", "record_import", "reopen_note", "same_content",
    "tables_from_view", "view_edge_rows", "write_tables", "write_with_register",
]
