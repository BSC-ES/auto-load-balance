import xml.etree.ElementTree as ET

from src.scriptengine.graph import STYLES, render_graph
from src.scriptengine.state import STATUSES, create_state

NS = {"svg": "http://www.w3.org/2000/svg"}


def test_circular_jobs_have_explicit_types_and_accessible_status_legend(tmp_path):
    jobs = [
        {"id": "MODEL_BUILT", "kind": "preflight", "dependencies": [], "status": "completed"},
        {"id": "SIM_SCALABILITY_1", "kind": "simulation", "phase": "scalability",
         "member": 1, "nodes": 4, "dependencies": ["MODEL_BUILT"], "status": "running"},
        {"id": "POST_LUCIA_SCALABILITY_1", "kind": "post_lucia", "phase": "scalability",
         "member": 1, "dependencies": ["SIM_SCALABILITY_1"], "status": "waiting"},
        {"id": "LOAD_BALANCE_1", "kind": "load_balance", "iteration": 1,
         "dependencies": ["POST_LUCIA_SCALABILITY_1"], "status": "ready"},
        {"id": "FINAL_REPORT", "kind": "final_report",
         "dependencies": ["LOAD_BALANCE_1"], "status": "failed", "error": '<error>&"'},
    ]
    state = create_state("preview", "digest", jobs)
    dot, path = render_graph(state, tmp_path)
    root = ET.parse(path).getroot()
    assert root.attrib["text-anchor"] == "middle"
    groups = root.findall("svg:g[@data-job]", NS)
    assert len(groups) == len(jobs)
    by_id = {group.attrib["data-job"]: group for group in groups}
    for group in groups:
        assert group.find("svg:circle[@data-node]", NS) is not None
        assert len(group.findall("svg:circle", NS)) == 1
        assert not {item.text for item in group.findall("svg:text", NS)} & {style[2] for style in STYLES.values()}
        assert group.find("svg:rect", NS) is None
        assert group.attrib["tabindex"] == "0"
        assert group.find("svg:title", NS).text.startswith(group.attrib["data-job"])
    assert [item.text for item in by_id["LOAD_BALANCE_1"].findall("svg:text", NS)][:2] == ["LOAD", "BALANCE"]
    assert [item.text for item in by_id["POST_LUCIA_SCALABILITY_1"].findall("svg:text", NS)][:2] == ["POST", "LUCIA"]
    assert "MODEL" in [item.text for item in by_id["MODEL_BUILT"].findall("svg:text", NS)]
    assert '<error>&"' in by_id["FINAL_REPORT"].find("svg:title", NS).text
    legend = root.find("svg:g[@id='status-legend']", NS)
    assert legend.attrib["text-anchor"] == "start"
    assert legend.find("svg:rect", NS) is None
    assert {item.attrib["data-legend-status"] for item in legend.findall("svg:g", NS)} == STATUSES == set(STYLES)
    assert all(float(item.attrib["font-size"]) >= 14 for item in legend.findall("svg:g/svg:text", NS)
               if "(" in (item.text or ""))
    assert any(item.text == "Succeeded (1)" for item in legend.findall(".//svg:text", NS))
    assert "shape=circle" in dot.read_text()
    assert "PRE-FLIGHT" in [item.text for item in root.findall("svg:text", NS)]
    assert not any((item.text or "").startswith("Top to bottom") for item in root.findall(".//svg:text", NS))
    # Only the white canvas and invisible text masks remain; no background panels.
    assert all(item.attrib.get("fill") == "#ffffff" and "stroke" not in item.attrib
               for item in root.findall(".//svg:rect", NS))
    edges = root.find("svg:g[@id='dependency-edges']", NS)
    assert edges.attrib["stroke"] == "#475569"
    assert float(edges.attrib["stroke-width"]) == 2.2
    assert len(edges.findall("svg:path", NS)) == 4
    marker = root.find("svg:defs/svg:marker", NS)
    assert float(marker.attrib["markerWidth"]) == 6
    assert marker.find("svg:path", NS).attrib["fill"] == edges.attrib["stroke"]


def test_all_statuses_use_distinct_symbols_and_empty_graph_is_valid(tmp_path):
    assert len({style[2] for style in STYLES.values()}) == len(STYLES)
    _, path = render_graph({"jobs": {}}, tmp_path)
    root = ET.parse(path).getroot()
    assert "No jobs in this workflow" in [item.text for item in root.findall("svg:text", NS)]
    assert not root.findall("svg:g[@data-job]", NS)
