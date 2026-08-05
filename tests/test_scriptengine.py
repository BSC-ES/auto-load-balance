from pathlib import Path

import yaml

from src.config.cases import resolve_case
from src.config.config_manager import ConfigManager
from src.packing import build_packing
from src.scriptengine.configs import (
    ScriptEngineTask,
    render_overlay,
    render_user_overlay,
    remote_join,
    task_run_dir,
)
from src.scriptengine.graph import render_graph
from src.scriptengine.orchestrator import build_initial_jobs
from src.cli.final_report_autosubmit import aggregate_simulation_rows
from src.scriptengine.remote import parse_sacct, parse_submission_id, parse_squeue_state
from src.scriptengine.state import create_state, ready_jobs, transition

ROOT = Path(__file__).resolve().parents[1]
CONFIG_PATH = ROOT / "config" / "ecearth4-scriptengine.yml"


def test_scriptengine_profile_loads_and_uses_target_paths():
    spec, config, path = resolve_case(ROOT, "ece4-scriptengine")
    assert spec.implemented and spec.scriptengine
    assert path == CONFIG_PATH
    assert config.scriptengine.remote_host == "glogin1"
    assert config.scriptengine.project_root.endswith("/ece4-mpi-omp")
    assert config.scriptengine.executables["oifs"].endswith("build/bin/ifsMASTER.DP")


def test_remote_paths_keep_absolute_project_root():
    assert remote_join("/gpfs/scratch/model", "sources") == "/gpfs/scratch/model/sources"
    assert remote_join("relative", "runtime") == "relative/runtime"


def test_overlay_contains_independent_run_and_operational_contract(tmp_path):
    config = ConfigManager.load_config(CONFIG_PATH)
    contract = config.scriptengine
    packing = build_packing(config, 4)
    task = ScriptEngineTask(
        name="SIM_SCALABILITY_1",
        phase="scalability",
        iteration=1,
        member=1,
        nodes=4,
        packing=packing,
        run_dir=task_run_dir(contract, contract.project_root, "SIM_SCALABILITY_1"),
        remote_runtime="",
    )
    overlay = yaml.safe_load(render_overlay(config, contract, task, contract.project_root))
    context = overlay[0]["base.context"]
    assert context["experiment"]["run_dir"].endswith("/runtime/SIM_SCALABILITY_1")
    assert context["job"]["launch"]["method"] == "slurm-wrapper-taskset"
    assert context["job"]["resubmit"] is False
    assert context["job"]["groups"] == packing.groups
    user = yaml.safe_load(render_user_overlay(task, contract.project_root))
    assert user[0]["base.context"]["experiment"]["base_dir"] == contract.project_root


def test_workflow_graph_topology_has_all_phases(tmp_path):
    config = ConfigManager.load_config(CONFIG_PATH)
    jobs = build_initial_jobs(config, config.scriptengine, tmp_path)
    by_id = {job["id"]: job for job in jobs}
    assert len([job for job in jobs if job["kind"] == "simulation" and job["phase"] == "scalability"]) == 5
    assert by_id["LOAD_BALANCE_1"]["dependencies"] == [
        f"POST_LUCIA_SCALABILITY_{index}" for index in range(1, 6)
    ]
    assert by_id["LOAD_BALANCE_2"]["dependencies"] == [
        f"POST_LUCIA_BALANCING_1_{index}" for index in range(1, 4)
    ]
    assert by_id["FINAL_REPORT"]["dependencies"] == [
        f"POST_LUCIA_BALANCING_2_{index}" for index in range(1, 4)
    ]


def test_state_transitions_and_graph_rendering(tmp_path):
    jobs = [
        {"id": "MODEL_BUILT", "kind": "preflight", "dependencies": []},
        {"id": "SIM_1", "kind": "simulation", "dependencies": ["MODEL_BUILT"]},
    ]
    state = create_state("test", "digest", jobs)
    assert [job["id"] for job in ready_jobs(state)] == ["MODEL_BUILT"]
    transition(state, "MODEL_BUILT", "ready")
    transition(state, "MODEL_BUILT", "completed")
    assert [job["id"] for job in ready_jobs(state)] == ["SIM_1"]
    dot, svg = render_graph(state, tmp_path)
    assert dot.is_file()
    assert '"MODEL_BUILT"' in dot.read_text()
    assert svg is None or svg.is_file()


def test_final_report_aggregates_chunks_by_simulation():
    rows = []
    for chunk, sypd in (("1", 10.0), ("2", 14.0)):
        for component in ("oifs", "nemo", "coupled"):
            rows.append({
                "phase": "balancing",
                "iteration": "1",
                "member": "1",
                "chunk": chunk,
                "component_name": component,
                "nproc": "10",
                "nthreads": "1",
                "ncores": "10",
                "sypd": str(sypd),
                "chsy": "20",
                "cpl_cost": "1",
                "packing": "packing.yml",
            })
    aggregated = aggregate_simulation_rows(rows)
    assert len(aggregated) == 3
    coupled = next(row for row in aggregated if row["component_name"] == "coupled")
    assert float(coupled["sypd"]) == 12.0
    assert coupled["chunk"] == "1"


def test_slurm_output_parsers():
    assert parse_submission_id("debug\nSubmitted batch job 12345\n") == "12345"
    assert parse_squeue_state("\nRUNNING\n") == "RUNNING"
    assert parse_sacct("COMPLETED|0:0\n") == [("COMPLETED", "0:0")]
