"""Group detection in a large `.drawio` looks only at nearby boxes (`diagram_read_drawio._Grid`) and gives the same
answer as comparing every box with every other."""
import random
import time

import pytest

from zavisha_core import diagram_read_drawio
from zavisha_core.diagram_read_drawio import _Grid, read_drawio


def _page(n_frames: int, n_nodes: int, seed: int, spread: int = 6000, edge_cases: bool = False) -> str:
    r = random.Random(seed)
    cells = ['<mxCell id="0"/>', '<mxCell id="1" parent="0"/>']
    for i in range(n_frames):
        x, y = r.randint(-spread // 10, spread), r.randint(-spread // 10, spread)
        w, h = r.randint(20, 400), r.randint(20, 300)
        if edge_cases and i % 7 == 0:
            w = -w  # a box drawn with a negative width holds nothing
        if edge_cases and i % 11 == 0:
            w, h = spread * 3, spread * 3  # wider than the grid keeps per square
        cells.append(f'<mxCell id="f{i}" value="frame {i}" style="rounded=1;dashed=1;fillColor=none;" vertex="1" '
                     f'parent="1"><mxGeometry x="{x}" y="{y}" width="{w}" height="{h}" as="geometry"/></mxCell>')
    for i in range(n_nodes):
        x, y = r.randint(0, spread), r.randint(0, spread)
        if edge_cases and i % 5 == 0 and n_frames:  # a centre exactly on the corner of a frame
            x, y = (i * 37) % spread, (i * 53) % spread
        cells.append(f'<mxCell id="n{i}" value="node {i}" style="rounded=1;" vertex="1" parent="1">'
                     f'<mxGeometry x="{x}" y="{y}" width="160" height="60" as="geometry"/></mxCell>')
    return '<mxfile><diagram name="p"><mxGraphModel><root>' + "".join(cells) + "</root></mxGraphModel></diagram></mxfile>"


def _full_scan(text: str, monkeypatch: pytest.MonkeyPatch):
    with monkeypatch.context() as m:
        m.setattr(_Grid, "_MAX_SQUARES", 0)  # every item kept aside: every look-up sees every item, as before 1.9.5
        return read_drawio(text)


@pytest.mark.parametrize("seed", range(6))
def test_grid_gives_the_same_groups_and_parents_as_a_full_scan(seed, monkeypatch):
    text = _page(150, 80, seed, spread=1200, edge_cases=seed % 2 == 1)
    assert repr(read_drawio(text)) == repr(_full_scan(text, monkeypatch))


def test_grid_handles_points_on_square_edges_and_frames_without_size(monkeypatch):
    cells = ['<mxCell id="0"/>', '<mxCell id="1" parent="0"/>']
    for i, (x, y, w, h) in enumerate([(0, 0, 100, 100), (100, 100, 0, 0), (50, 50, 100, 100), (-100, -100, 200, 200)]):
        cells.append(f'<mxCell id="f{i}" style="dashed=1;fillColor=none;" vertex="1" parent="1">'
                     f'<mxGeometry x="{x}" y="{y}" width="{w}" height="{h}" as="geometry"/></mxCell>')
    cells.append('<mxCell id="n" value="x" style="rounded=1;" vertex="1" parent="1">'
                 '<mxGeometry x="70" y="70" width="60" height="60" as="geometry"/></mxCell>')
    text = '<mxfile><diagram><mxGraphModel><root>' + "".join(cells) + "</root></mxGraphModel></diagram></mxfile>"
    assert repr(read_drawio(text)) == repr(_full_scan(text, monkeypatch))


def test_reading_3000_dashed_frames_looks_at_nearby_boxes_only(monkeypatch):
    """Counted, not timed, so a slower machine cannot fail it: the candidates the grid hands out grow with the
    number of boxes, not with its square (a full scan hands out about 3000 x 4000 = 12 million)."""
    handed_out = 0
    near = _Grid.near

    def counting(self, box):
        nonlocal handed_out
        found = near(self, box)
        handed_out += len(found)
        return found

    monkeypatch.setattr(_Grid, "near", counting)
    view = read_drawio(_page(3000, 1000, seed=1))
    assert len(view.groups) > 2000
    assert handed_out < 100 * 4000


def test_reading_3000_dashed_frames_is_quick():
    """A loose bound (before 1.9.5 this took 4-6 s; now about 0.1 s): only a return to comparing every pair fails."""
    text = _page(3000, 1000, seed=1)
    start = time.perf_counter()
    read_drawio(text)
    assert time.perf_counter() - start < 3.0


def test_grid_without_a_usable_size_falls_back_to_a_default():
    assert _Grid(0).size == _Grid(float("nan")).size == 100.0
    grid = _Grid(10)
    grid.add("inf", (float("inf"), 0.0, 1.0, 1.0))
    grid.add("a", (5.0, 5.0, 0.0, 0.0))
    assert grid.near((0.0, 0.0, 9.0, 9.0)) == ["a", "inf"]
    assert grid.near((float("nan"), 0.0, 0.0, 0.0)) == ["inf", "a"]
    assert diagram_read_drawio._Grid is _Grid
