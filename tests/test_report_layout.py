import json
from pathlib import Path
from types import SimpleNamespace

import matplotlib
matplotlib.use("Agg")
from matplotlib.figure import Figure
from matplotlib.patches import FancyBboxPatch
import pytest
import yaml

from src.balancers.function_fit import sample_key
from src.plotters.function_fit import write_diagnostics
from src.plotters import report_layout


@pytest.fixture
def rendered(monkeypatch):
    pages, workflow_axes = [], {}
    draw = report_layout._draw_workflow

    def workflow(axis, page, columns):
        draw(axis, page, columns)
        workflow_axes[axis] = page

    def save(figure, path, **kwargs):
        if not isinstance(path, Path) or path.suffix != ".png":
            return
        figure.canvas.draw()
        renderer = figure.canvas.get_renderer()
        bounds = figure.bbox
        texts = list(figure.texts)
        for axis in figure.axes:
            texts.extend([axis.title, axis._left_title, *axis.texts])
            if axis.axison:
                texts.extend([axis.xaxis.label, axis.yaxis.label])
                for direction, limits in ((axis.xaxis, axis.get_xlim()), (axis.yaxis, axis.get_ylim())):
                    for tick in direction.get_major_ticks():
                        if min(limits) <= tick.get_loc() <= max(limits):
                            texts.append(tick.label1)
        for text in texts:
            if not text.get_visible() or not text.get_text():
                continue
            box = text.get_window_extent(renderer)
            assert box.x0 >= bounds.x0 - 2 and box.x1 <= bounds.x1 + 2, text.get_text()
            assert box.y0 >= bounds.y0 - 2 and box.y1 <= bounds.y1 + 2, text.get_text()
        titles = []
        for axis in figure.axes:
            if axis not in workflow_axes:
                continue
            texts = iter(axis.texts)
            patches = iter(patch for patch in axis.patches if isinstance(patch, FancyBboxPatch))
            for _, cards, _ in workflow_axes[axis]:
                next(texts)  # Stage heading.
                for card in cards:
                    titles.append(card["title"])
                    box = next(patches).get_window_extent(renderer)
                    previous = None
                    for section in card["sections"]:
                        text = next(texts)
                        assert text.get_text() == section[0]
                        extent = text.get_window_extent(renderer)
                        assert extent.x0 >= box.x0 and extent.x1 <= box.x1, text.get_text()
                        assert extent.y0 >= box.y0 and extent.y1 <= box.y1, text.get_text()
                        if previous is not None:
                            assert extent.y1 < previous.y0, text.get_text()
                        previous = extent
        pages.append({"titles": titles, "size": figure.get_size_inches(),
                      "plots": [axis.get_title() for axis in figure.axes]})

    monkeypatch.setattr(report_layout, "_draw_workflow", workflow)
    monkeypatch.setattr(Figure, "savefig", save)
    return pages


def config(components, iterations, members):
    return SimpleNamespace(
        components=SimpleNamespace(balanced=components), platform=SimpleNamespace(cores_per_node=128),
        balancing=SimpleNamespace(iterations=iterations, members=members, tts=.75, balance_weight=0),
        ets=.25, fixed_processes={}, threads_for=lambda _: 1)


def measurements(tmp_path, components, scaling, balancing):
    packing = tmp_path / "packing.yml"
    packing.write_text(yaml.safe_dump({"nodes": 4}))
    rows = []
    for phase, iteration, members in [("scalability", 1, scaling), *[("balancing", index, members) for index, members in balancing]]:
        for member in members:
            for name in [*components, "coupled"]:
                rows.append({"phase": phase, "iteration": str(iteration), "member": str(member),
                             "chunk": "1", "component_name": name, "nproc": str(20 + member),
                             "sypd": str(5 + member / 10), "chsy": str(100 + member),
                             "cpl_cost": "25", "packing": str(packing)})
    return rows


@pytest.mark.parametrize("components,scaling,rounds", [
    (["oifs", "nemo"], list(range(1, 6)), [(i, [1, 2, 3]) for i in range(1, 5)]),
    (["atmosphere"], [1], []),
    (["oifs", "nemo", "third", "fourth"], [1, 3, 19], [(0, [7]), (4, [2, 11])]),
    (["very_long_component_identifier_" * 3, "ocean"], [1, 2], [(1, [1])]),
    (["oifs", "nemo"], [], []),
])
def test_final_layout_contains_all_text_and_members(tmp_path, rendered, components, scaling, rounds):
    rows = measurements(tmp_path, components, scaling, rounds)
    write_diagnostics(tmp_path, rows, [], {}, [], {sample_key(row) for row in rows},
                      4, config(components, 4, 3), selected=sample_key(rows[-1]) if rows else None,
                      show_candidates=False, output_dir=tmp_path, output_stem="final_report",
                      footnote="MAPE: measured prediction quality. " * 45)
    titles = [title for page in rendered for title in page["titles"]]
    expected = [f"SIM_SCALABILITY_{member}" for member in scaling]
    expected += [f"SIM_BALANCING_{index}_{member}" for index, members in rounds for member in members]
    assert sorted(titles) == sorted(expected)
    assert sum("throughput" in title for page in rendered for title in page["plots"]) == len(components)
    assert sum("core-hours" in title for page in rendered for title in page["plots"]) == len(components)


def test_large_workflow_wraps_and_paginates_without_losing_jobs(tmp_path, rendered):
    components = ["oifs", "nemo"]
    rounds = [(index, list(range(1, 9))) for index in range(1, 13)]
    rows = measurements(tmp_path, components, list(range(1, 15)), rounds)
    write_diagnostics(tmp_path, rows, [], {}, [], set(), 12, config(components, 12, 8),
                      show_candidates=False, output_dir=tmp_path, output_stem="final_report")
    titles = [title for page in rendered for title in page["titles"]]
    assert len(titles) == 110 and len(set(titles)) == 110
    assert len(rendered) > 1
    assert all(width <= 21 and height <= 25 for width, height in (page["size"] for page in rendered))
    manifest = json.loads((tmp_path / "final_report_pages.json").read_text())
    assert len(manifest["pages"]) == len(rendered)
    assert manifest["pages"][0]["png"] == "final_report.png"
    assert manifest["pages"][1]["svg"] == "final_report_page_2.svg"


def test_candidate_and_future_stages_use_configured_members(tmp_path, rendered):
    components = ["oifs", "nemo"]
    rows = measurements(tmp_path, components, [1], [])
    candidates = [{"oifs": 20, "nemo": 24, "nodes": 1}]
    write_diagnostics(tmp_path, rows, candidates, {}, [], set(), 1, config(components, 3, 7),
                      case="ece3-as3", output_dir=tmp_path)
    titles = [title for page in rendered for title in page["titles"]]
    assert len(titles) == 22
    assert "SIM_BALANCING_1_1" in titles and "SIM_BALANCING_3_7" in titles
    assert any("MIN MAX" in title for page in rendered for title in page["plots"])


def test_many_candidates_get_readable_allocation_panels(tmp_path, rendered):
    components = ["oifs", "nemo", "third"]
    rows = measurements(tmp_path, components, [1], [])
    candidates = [{**{name: 20 + member for name in components}, "nodes": 1}
                  for member in range(13)]
    write_diagnostics(tmp_path, rows, candidates, {}, [], set(), 1, config(components, 1, 13),
                      case="ece3-as3", output_dir=tmp_path)
    assert sum(title == "Candidate allocations" for page in rendered for title in page["plots"]) == 3
    assert len([title for page in rendered for title in page["titles"]]) == 14


def test_extremely_long_notes_are_paginated_not_clipped(tmp_path, rendered):
    note = " ".join(f"Iteration{index}: error{index}%" for index in range(400))
    report_layout.write_dashboard(tmp_path, "report", "Dashboard", [], [], note)
    assert len(rendered) > 1
    assert all(page["size"][1] < 5 for page in rendered)


def test_lineage_and_long_provenance_stay_inside_cards(tmp_path, rendered):
    source = ("balancing", "1", "1")
    base = {"title": "SIM_BALANCING_1_1", "geometry": "OIFS 280 · NEMO 900",
            "state": "Measured", "metrics": "SYPD 22.48 · CHSY 2149.8",
            "footer": "global search", "color": "#cceebb"}
    stages = [("Balancing 1", [{**base, "key": source}]),
              ("Balancing 2", [{**base, "key": ("balancing", "2", "1"),
                                "title": "SIM_BALANCING_2_1", "source": source,
                                "footer": "resource-conserving balance transfer of 1_1\nscore 0.999\nWINNER"}])]
    report_layout.write_dashboard(tmp_path, "report", "Dashboard", [], stages)
    assert rendered[0]["titles"] == ["SIM_BALANCING_1_1", "SIM_BALANCING_2_1"]


def test_actual_png_svg_and_pdf_are_written(tmp_path):
    components = ["oifs", "nemo"]
    rows = measurements(tmp_path, components, [1, 2, 3], [])
    write_diagnostics(tmp_path, rows, [], {}, [], set(), 0, config(components, 1, 1),
                      show_candidates=False, output_dir=tmp_path, output_stem="report")
    assert (tmp_path / "report.png").read_bytes().startswith(b"\x89PNG")
    assert b"<svg" in (tmp_path / "report.svg").read_bytes()
    assert (tmp_path / "report.pdf").read_bytes().startswith(b"%PDF")
