from pathlib import Path
from threading import Barrier
from types import SimpleNamespace
import time

import pytest
import yaml

from src.cli.final_report_autosubmit import aggregate_simulation_rows
from src.config.cases import resolve_case
from src.config.config_manager import ConfigManager
from src.packing import build_packing, scalability_node_counts
from src.scriptengine.configs import (
    ExperimentLayout,
    ScriptEngineTask,
    load_experiment_layout,
    render_overlay,
    render_reset_overlay,
    render_user_overlay,
    remote_join,
    task_run_dir,
)
from src.scriptengine.graph import render_graph
from src.scriptengine.options import ScriptEngineOptions
from src.scriptengine.orchestrator import ScriptEngineOrchestrator, _default_state_path, build_initial_jobs
from src.scriptengine.runner import ScriptEngineRunner
from src.scriptengine.post import LuciaProcessor
from src.scriptengine.remote import RemoteExecutor, parse_sacct, parse_submission_id, parse_squeue_state
from src.scriptengine.state import create_state, ready_jobs, transition

ROOT = Path(__file__).resolve().parents[1]
CONFIG_PATH = ROOT / "config" / "ecearth4-scriptengine.yml"
LAYOUT = ExperimentLayout(
    run_root="/gpfs/scratch/bsc32/bsc335617/ece4-mpi-omp/.out/19900101/fc00/runtime",
    start_date="19900101",
)


def test_scriptengine_profile_loads_and_uses_target_paths():
    spec, config, path = resolve_case(ROOT, "ece4-scriptengine")
    assert spec.implemented and spec.scriptengine
    assert path == CONFIG_PATH
    assert config.scriptengine.remote_host == "glogin1"
    assert config.scriptengine.project_root.endswith("/ece4-mpi-omp")
    assert config.scriptengine.output_local == ".out"
    assert config.scriptengine.output_remote == ".out"
    assert config.scriptengine.slurm.wallclock_min == "120"
    assert not (ROOT / "config" / "ecearth4-scriptengine-performance.yml").exists()


def test_experiment_layout_uses_scriptengine_run_root_and_start_date():
    content = """\
- base.context:
    scratch: "{{se.cli.cwd}}/../.."
    experiment:
      base_dir: "{{se.cli.cwd}}/../.."
      run_dir: !noparse_jinja "{{scratch}}/.out/19900101/fc00/runtime"
      schedule:
        all: !rrule >
          DTSTART:19900101
          RRULE:FREQ=MONTHLY;UNTIL=19900201
"""
    layout = load_experiment_layout(content, "/gpfs/scratch/bsc32/bsc335617/ece4-mpi-omp/scripts/runtime")
    assert (layout.run_root, layout.start_date) == (LAYOUT.run_root, LAYOUT.start_date)
    assert layout.source_digest
    assert task_run_dir(layout, "SIM_SCALABILITY_1", "workflow") == (
        f"{LAYOUT.run_root}/autolb/workflow/SIM_SCALABILITY_1"
    )


def test_remote_executor_uses_strict_configured_known_hosts(tmp_path):
    calls = []

    def fake_runner(arguments, **_kwargs):
        calls.append(arguments)
        return SimpleNamespace(returncode=0, stdout="", stderr="")

    host_keys = tmp_path / "known_hosts"
    remote = RemoteExecutor("hpc-batch", "esp0401", fake_runner, host_keys)
    remote.run("true")
    source = tmp_path / "input.yml"
    source.write_text("test: true\n")
    remote.upload(source, "/remote/input.yml")

    for arguments in (calls[0], calls[-1]):
        assert "UserKnownHostsFile=" + str(host_keys) in arguments
        assert "StrictHostKeyChecking=yes" in arguments
        assert "BatchMode=yes" in arguments
    assert calls[0][0] == "ssh" and calls[-1][0] == "scp"


def test_remote_paths_keep_absolute_project_root():
    assert remote_join("/gpfs/scratch/model", "sources") == "/gpfs/scratch/model/sources"
    assert remote_join("relative", "runtime") == "relative/runtime"


def test_overlay_contains_independent_run_and_operational_contract(tmp_path):
    config = ConfigManager.load_config(CONFIG_PATH)
    contract = config.scriptengine
    contract.slurm.partition = "par"
    contract.slurm.export = "ALL,EC_force_cluster=ac"
    contract.slurm.exclusive = True
    packing = build_packing(config, 4)
    task = ScriptEngineTask(
        name="SIM_SCALABILITY_1",
        phase="scalability",
        iteration=1,
        member=1,
        nodes=4,
        packing=packing,
        run_dir=task_run_dir(LAYOUT, "SIM_SCALABILITY_1", "workflow"),
        remote_runtime="",
    )
    overlay = yaml.safe_load(render_overlay(config, contract, task, contract.project_root))
    context = overlay[0]["base.context"]
    assert context["experiment"]["run_dir"].endswith("/runtime/autolb/workflow/SIM_SCALABILITY_1")
    assert context["scratch"] == contract.project_root
    assert context["job"]["slurm"]["sbatch"]["opts"]["time"] == "120"
    assert context["job"]["slurm"]["sbatch"]["opts"]["partition"] == "par"
    assert context["job"]["slurm"]["sbatch"]["opts"]["export"] == "ALL,EC_force_cluster=ac"
    assert context["job"]["slurm"]["sbatch"]["opts"]["exclusive"] is True
    assert context["job"]["launch"]["method"] == "slurm-wrapper-taskset"
    assert context["job"]["resubmit"] is False
    assert context["job"]["groups"] == packing.groups
    assert context["model_config"]["oasis"] == {"debug_mode": 0, "load_balancing": 1}
    assert "components" not in context["model_config"]
    reset = yaml.safe_load(render_reset_overlay())
    assert reset[0]["base.context"]["job"]["groups"] == {}
    user = yaml.safe_load(render_user_overlay(task, contract.project_root))
    assert user[0]["base.context"]["experiment"]["base_dir"] == contract.project_root
    assert user[0]["base.context"]["scratch"] == contract.project_root


def test_submission_command_supports_conda_and_micromamba(tmp_path):
    import subprocess

    config = ConfigManager.load_config(CONFIG_PATH)
    runner = ScriptEngineRunner(ROOT, config, config.scriptengine, remote=SimpleNamespace())
    task = ScriptEngineTask(
        name="SIM_SCALABILITY_1",
        phase="scalability",
        iteration=1,
        member=1,
        nodes=4,
        packing=build_packing(config, 4),
        run_dir=task_run_dir(LAYOUT, "SIM_SCALABILITY_1", "workflow"),
        remote_runtime="",
    )

    command = runner._submission_command(task, "/remote/runtime")

    assert "command -v conda" in command and "conda activate" in command
    assert "command -v micromamba" in command and "micromamba activate" in command
    assert 'eval "$(micromamba shell hook --shell bash)"' in command
    assert 'activation_rc=$?; if [ "$activation_rc" -ne 0 ]' in command

    command = runner._submission_command(task, str(tmp_path))
    result = subprocess.run([
        "bash", "--noprofile", "--norc", "-c",
        'conda() { if [ "$1" = activate ]; then return 7; fi; }; '
        'se() { echo unexpected-launch; }; ' + command,
    ], capture_output=True, text=True)
    assert result.returncode == 7
    assert "unexpected-launch" not in result.stdout
    assert not (tmp_path / "autolb-se.log").exists()


def test_scriptengine_calibration_uses_the_operational_4_to_8_node_envelope():
    config = ConfigManager.load_config(CONFIG_PATH)
    assert scalability_node_counts(
        config.scalability.min_nodes,
        config.scalability.max_nodes,
        config.scalability.members,
    ) == list(range(4, 9))
    maximum = build_packing(config, config.scalability.max_nodes)
    assert maximum.ranks == {"xios": 8, "rnfm": 1, "oifs": 109, "nemo": 443}


def test_default_state_uses_output_local_root():
    assert _default_state_path(ROOT, CONFIG_PATH) == ROOT / ".out" / "scriptengine" / "state.json"


def test_scriptengine_measurements_are_scoped_to_workflow_state(tmp_path):
    orchestrator = ScriptEngineOrchestrator(ROOT, CONFIG_PATH, tmp_path / "state.json")
    assert orchestrator.dataset == tmp_path / "state" / "measurements.csv"
    assert orchestrator.processor.artifact_root == tmp_path / "state" / "artifacts"


def test_workflow_graph_topology_has_all_phases(tmp_path):
    config = ConfigManager.load_config(CONFIG_PATH)
    jobs = build_initial_jobs(config, LAYOUT, tmp_path, "workflow")
    by_id = {job["id"]: job for job in jobs}
    assert len([job for job in jobs if job["kind"] == "simulation" and job["phase"] == "scalability"]) == 5
    assert by_id["SIM_SCALABILITY_1"]["run_dir"].endswith("/autolb/workflow/SIM_SCALABILITY_1")
    assert by_id["LOAD_BALANCE_1"]["dependencies"] == [
        f"POST_LUCIA_SCALABILITY_{index}" for index in range(1, 6)
    ]
    assert by_id["POST_LUCIA_SCALABILITY_1"]["dependencies"] == ["SIM_SCALABILITY_1"]
    assert by_id["POST_LUCIA_BALANCING_1_1"]["dependencies"] == ["SIM_BALANCING_1_1"]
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
    assert [job["id"] for job in ready_jobs(state)] == ["MODEL_BUILT"]
    transition(state, "MODEL_BUILT", "completed")
    assert [job["id"] for job in ready_jobs(state)] == ["SIM_1"]
    transition(state, "SIM_1", "ready")
    transition(state, "SIM_1", "failed", error="transient")
    transition(state, "SIM_1", "ready")
    transition(state, "SIM_1", "completed")
    assert "error" not in state["jobs"]["SIM_1"]
    dot, svg = render_graph(state, tmp_path)
    assert dot.is_file()
    assert '"MODEL_BUILT"' in dot.read_text()
    assert svg.is_file()


def test_post_lucia_jobs_are_scheduled_concurrently(tmp_path):
    jobs = [
        {"id": "MODEL_BUILT", "kind": "preflight", "dependencies": []},
        {"id": "SIM_1", "kind": "simulation", "dependencies": ["MODEL_BUILT"]},
        {"id": "POST_1", "kind": "post_lucia", "dependencies": ["SIM_1"], "simulation": "SIM_1"},
        {"id": "SIM_2", "kind": "simulation", "dependencies": ["MODEL_BUILT"]},
        {"id": "POST_2", "kind": "post_lucia", "dependencies": ["SIM_2"], "simulation": "SIM_2"},
    ]
    state = create_state("test-concurrency", "digest", jobs)
    for name in ("MODEL_BUILT", "SIM_1", "SIM_2"):
        state["jobs"][name]["status"] = "completed"
    orchestrator = ScriptEngineOrchestrator(ROOT, CONFIG_PATH, tmp_path / "state.json")
    orchestrator.config = SimpleNamespace(
        scalability=SimpleNamespace(members=2),
        balancing=SimpleNamespace(members=1),
    )
    snapshots = []
    orchestrator.initialize = lambda: state
    orchestrator._save_graph = lambda current: snapshots.append({name: job["status"] for name, job in current["jobs"].items()})
    started = Barrier(2)
    events = []

    def fake_post(current, job):
        events.append(("start", job["id"]))
        started.wait(timeout=5)
        time.sleep(0.02)
        events.append(("finish", job["id"]))
        return {"rows": 1}

    orchestrator._run_post_lucia = fake_post
    orchestrator.run(stop_after="POST_2")
    first_finish = min(index for index, event in enumerate(events) if event[0] == "finish")
    assert all(index < first_finish for index, event in enumerate(events) if event[0] == "start")
    assert state["jobs"]["POST_1"]["status"] == "completed"
    assert state["jobs"]["POST_2"]["status"] == "completed"
    assert any(snapshot["POST_1"] == "running" and snapshot["POST_2"] == "running" for snapshot in snapshots)


def test_simulations_overlap_with_one_batch_monitor(tmp_path):
    jobs = [
        {"id": "MODEL_BUILT", "kind": "preflight", "dependencies": []},
        {"id": "SIM_1", "kind": "simulation", "dependencies": ["MODEL_BUILT"]},
        {"id": "SIM_2", "kind": "simulation", "dependencies": ["MODEL_BUILT"]},
    ]
    state = create_state("test-sim-concurrency", "digest", jobs)
    state["jobs"]["MODEL_BUILT"]["status"] = "completed"
    from src.scriptengine.runner import PollResult
    orchestrator = ScriptEngineOrchestrator(ROOT, CONFIG_PATH, tmp_path / "state.json")
    orchestrator.config = SimpleNamespace(
        scalability=SimpleNamespace(members=2),
        balancing=SimpleNamespace(members=1),
    )
    orchestrator.initialize = lambda: state
    orchestrator._save_graph = lambda current: None
    events = []

    def fake_start(current, job):
        events.append(("start", job["id"]))
        orchestrator._transition(current, job["id"], "submitting")
        orchestrator._transition(current, job["id"], "queued")
        return SimpleNamespace(job_id=job["id"])

    def fake_poll(submissions):
        assert len(submissions) == 2
        events.append(("poll", 2))
        return {item.job_id: PollResult("COMPLETED", result={"job_id": item.job_id}) for item in submissions}

    orchestrator._start_simulation = fake_start
    orchestrator.runner = SimpleNamespace(poll=fake_poll)
    orchestrator.run()
    assert events == [("start", "SIM_1"), ("start", "SIM_2"), ("poll", 2)]
    assert state["jobs"]["SIM_1"]["status"] == "completed"
    assert state["jobs"]["SIM_2"]["status"] == "completed"


def test_lucia_command_maps_component_threads_for_lucia():
    config = ConfigManager.load_config(CONFIG_PATH)
    processor = LuciaProcessor(ROOT, config, SimpleNamespace(), CONFIG_PATH)

    command = processor._lucia_command(Path("/tmp/lucia-log"))

    option = command.index("--component-nthreads")
    assert command[option + 1:] == ["OpenIFS=4"]


def test_lucia_discovers_all_completed_chunks():
    class FakeRemote:
        def run(self, _command, check=False):
            return SimpleNamespace(ok=True, stdout="003\n001\nnot-a-chunk\n", stderr="")

    config = ConfigManager.load_config(CONFIG_PATH)
    task = ScriptEngineTask(
        name="SIM_SCALABILITY_1",
        phase="scalability",
        iteration=1,
        member=1,
        nodes=4,
        packing=build_packing(config, 4),
        run_dir="/remote/run",
        remote_runtime="",
    )
    processor = LuciaProcessor(ROOT, config, FakeRemote(), CONFIG_PATH)
    assert processor._chunks(task) == [1, 3]


def test_ear_energy_accounting_is_optional():
    output = "JOB-STEP;NODES;TIME(s);ENERGY(J)\n123-sb;4;3600;3600\n"
    class FakeRemote:
        def run(self, command, **_kwargs):
            assert "eacct -j 123 -m -c no_file" in command
            return SimpleNamespace(ok=True, stdout=output, stderr="")

    config = ConfigManager.load_config(CONFIG_PATH)
    runner = ScriptEngineRunner(ROOT, config, config.scriptengine, remote=FakeRemote())
    assert runner._slurm_accounting("123") == {
        "status": "available", "job_id": "123", "elapsed_seconds": 3600.0,
        "energy_joules": 3600.0, "source": "ear_eacct", "scope": "ear_sbatch_node_total",
        "nodes": 4, "raw_output": output,
    }

    class UnavailableRemote:
        def run(self, command, **_kwargs):
            return SimpleNamespace(ok=False, stdout="", stderr="database unavailable")
    runner.remote = UnavailableRemote()
    assert runner._slurm_accounting("123")["status"] == "N/A: EAR accounting query failed"


def test_operational_overrides_have_safe_defaults_and_validation():
    assert ScriptEngineOptions().lucia_average == (30, 30, 128)
    with pytest.raises(ValueError, match="positive"):
        ScriptEngineOptions(poll_interval_seconds=0)
    with pytest.raises(ValueError, match="three"):
        ScriptEngineOptions(lucia_average=(30, 30))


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
    assert parse_submission_id("JOBID is 12346\n") == "12346"
    assert parse_squeue_state("\nRUNNING\n") == "RUNNING"
    assert parse_sacct("COMPLETED|0:0\n") == [("COMPLETED", "0:0")]
