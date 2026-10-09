import csv
import os
from pathlib import Path
import subprocess
import sys
import xml.etree.ElementTree as ET

import pytest
import yaml

from src.balancers import function_fit as core
from src.config.config_manager import ConfigManager
from src.integrations import validate_metric_rows
from src.metrics.validation import read_measurements
from src.scriptengine.graph import render_graph
from src.scriptengine.state import create_state, workflow_lock, StateError

ROOT = Path(__file__).resolve().parents[1]


@pytest.mark.parametrize("profile", ["ecearth3-as3", "ecearth4-as4", "ecearth4-scriptengine"])
def test_environment_is_optional_and_keeps_site_modules(tmp_path, profile):
    data = yaml.safe_load((ROOT / "config" / f"{profile}.yml").read_text())
    assert "env" not in data
    path = tmp_path / "profile.yml"
    path.write_text(yaml.safe_dump(data))
    assert ConfigManager.load_config(path).env.modules == ""
    data["env"] = {"modules": "site-python/3.11 scientific-libraries"}
    path.write_text(yaml.safe_dump(data))
    assert ConfigManager.load_config(path).env.modules == data["env"]["modules"]


@pytest.mark.parametrize("environment", [{}, {"env": {"modules": ""}},
    {"env": {"modules": "python/3.11 scientific"}}, {"env": {"modules": "python/3.11\nscientific"}}])
def test_shell_environment_only_loads_explicit_modules(tmp_path, environment):
    profile = tmp_path / "profile.yml"
    profile.write_text(yaml.safe_dump(environment))
    script = 'set -euo pipefail; module() { printf "%s\\n" "$*"; }; source "$1" "$2"'
    result = subprocess.run(["bash", "-c", script, "bash", str(ROOT / "scripts/load_environment.sh"), str(profile)],
                            env={**os.environ, "PATH": f"{Path(sys.executable).parent}:{os.environ['PATH']}"},
                            capture_output=True, text=True, check=True)
    expected = "load python/3.11 scientific\n" if environment.get("env", {}).get("modules") else ""
    assert result.stdout == expected


def table_rows():
    return [{"component_name": name, "nproc": "2", "nthreads": "1", "ncores": "2",
             "sypd": "3", "chsy": "4", "cpl_cost": "0"}
            for name in ("OpenIFS", "oceanx", "Coupled")]


def test_shared_validation_preserves_aliases_and_resource_accounting(tmp_path):
    rows = table_rows()
    assert [row["component_name"] for row in validate_metric_rows(rows, ["oifs", "nemo"])] == ["oifs", "nemo", "coupled"]
    for row in rows:
        row.update(phase="scalability", iteration="1", member="1", chunk="1")
    path = tmp_path / "measurements.csv"
    with path.open("w", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=rows[0])
        writer.writeheader()
        writer.writerows(rows)
    normalized = read_measurements(path, ["oifs", "nemo"])
    assert normalized[0]["nproc"] == "2"  # Existing CSV helper API is string-valued.
    assert normalized[0]["component_name"] == "oifs"


@pytest.mark.parametrize("field,value", [("sypd", "inf"), ("chsy", "nan"), ("nproc", "2.5"), ("ncores", "3"), ("cpl_cost", "-1")])
def test_shared_validation_rejects_nonfinite_or_inconsistent_metrics(field, value):
    rows = table_rows()
    rows[0][field] = value
    with pytest.raises(ValueError):
        validate_metric_rows(rows, ["oifs", "nemo"])


def test_shared_validation_single_table_and_multichunk_policies():
    rows = table_rows()
    validate_metric_rows(rows * 2, ["oifs", "nemo"])
    with pytest.raises(ValueError, match="duplicate"):
        validate_metric_rows(rows * 2, ["oifs", "nemo"], unique_components=True)
    with pytest.raises(ValueError, match="incomplete"):
        validate_metric_rows(rows[:2], ["oifs", "nemo"])


def test_graph_is_deterministic_complete_and_safe_without_site_packages(tmp_path):
    name = 'SIM_<script>&"'
    state = create_state("graph-test", "digest", [
        {"id": "MODEL_BUILT", "kind": "preflight", "dependencies": []},
        {"id": name, "kind": "simulation", "dependencies": ["MODEL_BUILT"]},
    ])
    _, path = render_graph(state, tmp_path)
    before = path.read_bytes()
    root = ET.parse(path).getroot()
    ns = {"svg": "http://www.w3.org/2000/svg"}
    cards = root.findall("svg:g[@data-job]", ns)
    assert {card.attrib["data-job"] for card in cards} == set(state["jobs"])
    assert len(root.findall(".//svg:path[@data-source]", ns)) == 1
    assert not root.findall(".//svg:script", ns)
    render_graph(state, tmp_path)
    assert path.read_bytes() == before
    state["jobs"] = dict(reversed(list(state["jobs"].items())))
    render_graph(state, tmp_path)
    assert path.read_bytes() == before
    state["jobs"][name]["status"] = "running"
    render_graph(state, tmp_path)
    changed = ET.parse(path).getroot().findall("svg:g[@data-job]", ns)
    assert [(card.find("svg:circle[@data-node]", ns).attrib["cx"], card.find("svg:circle[@data-node]", ns).attrib["cy"]) for card in changed] == [(card.find("svg:circle[@data-node]", ns).attrib["cx"], card.find("svg:circle[@data-node]", ns).attrib["cy"]) for card in cards]
    subprocess.run([sys.executable, "-S", "-c", "from pathlib import Path; from src.scriptengine.graph import render_graph; render_graph({'jobs':{}}, Path(__import__('sys').argv[1]))", str(tmp_path / "stock")], cwd=ROOT, check=True)


def test_graph_refuses_unknown_or_cyclic_dependencies(tmp_path):
    with pytest.raises(ValueError, match="unknown graph"):
        render_graph({"jobs": {"A": {"id": "A", "dependencies": ["missing"]}}}, tmp_path)
    with pytest.raises(ValueError):
        render_graph({"jobs": {"A": {"id": "A", "dependencies": ["A"]}}}, tmp_path)


def test_packing_memoization_is_scoped_and_invalidates_on_config_change(monkeypatch):
    config = ConfigManager.load_config(ROOT / "config/ecearth4-as4.yml")
    original = core._build_packing
    calls = []
    def counted(*args):
        calls.append(args)
        return original(*args)
    monkeypatch.setattr(core, "_build_packing", counted)
    ranks = {"oifs": 50, "nemo": 30}
    expected = original(config, 4, ranks).as_dict()
    with core.search_cache():
        assert core.build_packing(config, 4, ranks).as_dict() == expected
        assert core.build_packing(config, 4, dict(ranks)).as_dict() == expected
        assert len(calls) == 1
        config.platform.cores_per_node = 120
        assert core.build_packing(config, 4, ranks).allocated_cores == 480
        assert len(calls) == 2
    core.build_packing(config, 4, ranks)
    assert len(calls) == 3
    with core.search_cache():
        for _ in range(2):
            with pytest.raises(core.PackingError):
                core.build_packing(config, 4, {"oifs": 2000, "nemo": 30})
    assert len(calls) == 4


def test_existing_cli_helper_imports_forward_to_the_shared_core():
    namespace = {}
    exec("from src.cli.run_load_balancer_autosubmit import *", namespace)
    for name in ("fit_models", "select_candidates", "measured_objective", "rank_distance"):
        assert namespace[name] is getattr(core, name)


def test_workflow_has_one_process_owner_and_releases_ownership(tmp_path):
    path = tmp_path / "state.json"
    with workflow_lock(path):
        with pytest.raises(StateError, match="another process"):
            with workflow_lock(path):
                pass
    with workflow_lock(path):
        pass
