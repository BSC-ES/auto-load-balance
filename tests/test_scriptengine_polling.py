from pathlib import Path
from threading import get_ident
from types import SimpleNamespace

import pytest

from src.config.config_manager import ConfigManager
from src.scriptengine.configs import ExperimentLayout
from src.scriptengine.options import ScriptEngineOptions
from src.scriptengine.orchestrator import ScriptEngineOrchestrator, OrchestrationError
from src.scriptengine.remote import RemoteResult, RemoteError, terminal_slurm_state
from src.scriptengine.runner import ScriptEngineRunner, PollResult, Submission
from src.scriptengine.state import create_state, save_state, transition

ROOT = Path(__file__).resolve().parents[1]
CONFIG = ROOT / "config/ecearth4-scriptengine.yml"


class FakeRemote:
    def __init__(self, responses):
        self.responses = list(responses)
        self.commands = []

    def run(self, command, **kwargs):
        self.commands.append(command)
        code, output, error = self.responses.pop(0)
        return RemoteResult(command, code, output, error)


def runner_for(remote):
    config = ConfigManager.load_config(CONFIG)
    runner = ScriptEngineRunner(ROOT, config, config.scriptengine, remote=remote)
    runner._check_artifacts = lambda submission: None
    runner._slurm_accounting = lambda job_id: {"status": "N/A: test has no energy"}
    runner.experiment_layout = lambda: ExperimentLayout("/remote/run", "19900101", simulated_years=.1)
    return runner


def submission(job_id):
    return Submission(job_id, "/remote/runtime", "/remote/run", f"SIM_{job_id}")


def test_poll_batches_queue_and_exact_allocation_accounting():
    remote = FakeRemote([(0, "123|RUNNING\n", ""),
                         (0, "456.batch|FAILED|1:0\n456|COMPLETED|0:0\n", "")])
    updates = runner_for(remote).poll([submission("123"), submission("456")])
    assert len(remote.commands) == 2
    assert "123,456" in remote.commands[0]
    assert "-j 456" in remote.commands[1]
    assert updates["123"].state == "RUNNING" and updates["123"].result is None
    assert updates["456"].result["slurm_accounting"]["simulated_years"] == .1
    assert updates["456"].result["slurm_accounting"]["status"].startswith("N/A")


@pytest.mark.parametrize("output", ["", "123|PENDING|0:0\n", "123.batch|COMPLETED|0:0\n"])
def test_missing_queue_or_nonterminal_accounting_is_not_success(output):
    remote = FakeRemote([(0, "", ""), (0, output, "")])
    updates = runner_for(remote).poll([submission("123")])
    assert all(item.result is None and item.error is None for item in updates.values())
    assert terminal_slurm_state([("PENDING", "0:0")]) is None


def test_expired_queue_id_still_uses_accounting():
    remote = FakeRemote([(1, "", "slurm_load_jobs error: Invalid job id specified"),
                         (0, "123|COMPLETED|0:0\n", "")])
    assert runner_for(remote).poll([submission("123")])["123"].result is not None


def test_query_failure_is_not_a_completed_or_failed_simulation():
    remote = FakeRemote([(255, "", "SSH disconnected")])
    with pytest.raises(RemoteError):
        runner_for(remote).poll([submission("123")])


def test_failed_slurm_allocation_is_reported_without_cancellation():
    remote = FakeRemote([(0, "", ""), (0, "123|FAILED|1:0\n", "")])
    update = runner_for(remote).poll([submission("123")])["123"]
    assert "FAILED" in update.error
    assert not any("scancel" in command for command in remote.commands)


def orchestrator_for(tmp_path, state):
    orchestrator = ScriptEngineOrchestrator(ROOT, CONFIG, tmp_path / "state.json",
        ScriptEngineOptions(poll_interval_seconds=.001, run_timeout_seconds=1))
    orchestrator.initialize = lambda: state
    orchestrator.owners = []
    orchestrator._save_graph = lambda current: orchestrator.owners.append(get_ident())
    return orchestrator


def simple_state():
    state = create_state("test", "digest", [
        {"id": "MODEL_BUILT", "kind": "preflight", "dependencies": []},
        {"id": "SIM_1", "kind": "simulation", "dependencies": ["MODEL_BUILT"]},
        {"id": "SIM_2", "kind": "simulation", "dependencies": ["MODEL_BUILT"]},
    ])
    state["jobs"]["MODEL_BUILT"]["status"] = "completed"
    return state


def fake_start(state, job):
    if job["status"] not in {"queued", "running", "submitting"}:
        transition(state, job["id"], "submitting")
    if job["status"] == "submitting":
        transition(state, job["id"], "queued")
    job["job_id"] = job["id"]
    return submission(job["id"])


def test_poll_retries_transient_errors_and_has_one_state_writer(tmp_path):
    state = simple_state()
    orchestrator = orchestrator_for(tmp_path, state)
    orchestrator._start_simulation = fake_start
    calls = []
    def poll(submissions):
        calls.append(len(submissions))
        if len(calls) == 1:
            raise RemoteError(RemoteResult("squeue", 255, "", "SSH disconnected"))
        return {item.job_id: PollResult("COMPLETED", result={"job_id": item.job_id}) for item in submissions}
    orchestrator.runner = SimpleNamespace(poll=poll)
    orchestrator.run()
    assert calls == [2, 2]
    assert "monitoring_error" not in state
    assert set(orchestrator.owners) == {get_ident()}
    assert all(job["status"] == "completed" for job in state["jobs"].values())


def test_stop_after_first_simulation_does_not_submit_the_rest(tmp_path):
    state = simple_state()
    orchestrator = orchestrator_for(tmp_path, state)
    starts = []
    def start(current, job):
        starts.append(job["id"])
        return fake_start(current, job)
    orchestrator._start_simulation = start
    orchestrator.runner = SimpleNamespace(poll=lambda items: {
        item.job_id: PollResult("COMPLETED", result={}) for item in items})
    orchestrator.run(stop_after="SIM_1")
    assert starts == ["SIM_1"]
    assert state["jobs"]["SIM_2"]["status"] == "waiting"


def test_monitoring_timeout_keeps_allocation_recoverable(tmp_path):
    state = simple_state()
    orchestrator = orchestrator_for(tmp_path, state)
    orchestrator.options = ScriptEngineOptions(poll_interval_seconds=.001, run_timeout_seconds=.003)
    orchestrator._start_simulation = fake_start
    orchestrator.runner = SimpleNamespace(poll=lambda items: {})
    with pytest.raises(OrchestrationError, match="not cancelled"):
        orchestrator.run()
    assert all(state["jobs"][name]["status"] == "queued" for name in ("SIM_1", "SIM_2"))
    assert all(state["jobs"][name]["job_id"] for name in ("SIM_1", "SIM_2"))


def test_interrupted_post_is_replayed_idempotently(tmp_path):
    state = create_state("post-recovery", "digest", [
        {"id": "SIM_1", "kind": "simulation", "dependencies": []},
        {"id": "POST_1", "kind": "post_lucia", "dependencies": ["SIM_1"], "simulation": "SIM_1"},
    ])
    state["jobs"]["SIM_1"]["status"] = "completed"
    state["jobs"]["POST_1"]["status"] = "running"
    orchestrator = orchestrator_for(tmp_path, state)
    calls = []
    orchestrator._run_post_lucia = lambda current, job: calls.append(job["id"]) or {"rows": 3}
    orchestrator.run()
    assert calls == ["POST_1"]
    assert state["jobs"]["POST_1"]["status"] == "completed"
    assert "error" not in state["jobs"]["POST_1"]
    assert set(orchestrator.owners) == {get_ident()}


def test_status_reads_local_snapshot_without_ssh(tmp_path):
    state = simple_state()
    orchestrator = ScriptEngineOrchestrator(ROOT, CONFIG, tmp_path / "state.json")
    save_state(orchestrator.state_path, state)
    orchestrator.runner = SimpleNamespace(experiment_layout=lambda: pytest.fail("status must not query the remote host"))
    assert orchestrator.status()["workflow_id"] == "test"


def test_lost_submission_reply_is_recovered_without_resubmission(tmp_path):
    from src.scriptengine.orchestrator import build_initial_jobs
    layout = ExperimentLayout("/remote/run", "19900101")
    orchestrator = ScriptEngineOrchestrator(ROOT, CONFIG, tmp_path / "state.json")
    state = create_state("test", "digest", build_initial_jobs(orchestrator.config, layout, tmp_path / "state", "test"))
    state["jobs"]["MODEL_BUILT"]["status"] = "completed"
    orchestrator.initialize = lambda: state
    calls = []
    def submit(task, runtime):
        calls.append("submit")
        raise RemoteError(RemoteResult("submit", 255, "", "lost submission reply"))
    orchestrator.runner = SimpleNamespace(prepare_task=lambda *args: None, submit_prepared=submit)
    with pytest.raises(RemoteError):
        orchestrator.run(stop_after="SIM_SCALABILITY_1")
    job = state["jobs"]["SIM_SCALABILITY_1"]
    assert job["status"] == "submitting"
    orchestrator.runner = SimpleNamespace(
        recover=lambda task, runtime, job_id: Submission("123", runtime, task.run_dir, task.name),
        poll=lambda items: {"123": PollResult("COMPLETED", result={"job_id": "123"})})
    orchestrator.run(stop_after="SIM_SCALABILITY_1")
    assert calls == ["submit"]
    assert job["job_id"] == "123" and job["status"] == "completed"


def test_retry_prepares_the_fresh_runtime_used_for_submission(tmp_path):
    from src.scriptengine.configs import task_runtime_dir
    from src.scriptengine.orchestrator import build_initial_jobs

    layout = ExperimentLayout("/remote/run", "19900101")
    orchestrator = ScriptEngineOrchestrator(ROOT, CONFIG, tmp_path / "state.json")
    state = create_state("test", "digest", build_initial_jobs(orchestrator.config, layout, tmp_path / "state", "test"))
    state["jobs"]["MODEL_BUILT"]["status"] = "completed"
    transition(state, "SIM_SCALABILITY_1", "failed", error="first submission failed before Slurm")
    orchestrator.initialize = lambda: state
    prepared = []
    submitted = []

    def prepare(runtime_id, task, input_dir):
        prepared.append(runtime_id)

    def submit(task, remote_runtime):
        submitted.append(remote_runtime)
        return Submission("123", remote_runtime, task.run_dir, task.name)

    orchestrator.runner = SimpleNamespace(
        experiment_layout=lambda: layout,
        prepare_task=prepare,
        submit_prepared=submit,
        poll=lambda items: {"123": PollResult("COMPLETED", result={"job_id": "123"})},
    )
    result = orchestrator.run(retry_failed=True, stop_after="SIM_SCALABILITY_1")
    job = result["jobs"]["SIM_SCALABILITY_1"]
    expected_runtime = task_runtime_dir(
        orchestrator.contract,
        orchestrator.contract.project_root,
        job["runtime_id"],
        "SIM_SCALABILITY_1",
    )
    assert prepared == [job["runtime_id"]]
    assert submitted == [expected_runtime]
    assert job["remote_runtime"] == expected_runtime
    assert job["status"] == "completed"


def test_runtime_compatibility_patch_uses_python_stdin_and_is_idempotent(tmp_path):
    import subprocess
    import sys
    from src.packing import build_packing
    from src.scriptengine.configs import ScriptEngineTask, task_runtime_dir
    config = ConfigManager.load_config(CONFIG)
    config.scriptengine.conda_prefix = str(Path(sys.executable).parent.parent)
    config.scriptengine.output_remote = str(tmp_path / "remote output")
    runtime = task_runtime_dir(config.scriptengine, config.scriptengine.project_root, "test", "SIM_1")
    script = Path(runtime) / "scriptlib/setup-oifs.yml"
    script.parent.mkdir(parents=True)
    script.write_text("- base.context: {}\n")
    inputs = []
    class PatchRemote:
        def upload(self, *args):
            pass
        def run(self, command, **kwargs):
            if kwargs.get("input") is not None:
                inputs.append(kwargs["input"])
                assert "xxd" not in command
                completed = subprocess.run(["bash", "-c", command], input=kwargs["input"], text=True, capture_output=True, check=True)
                return RemoteResult(command, 0, completed.stdout, completed.stderr)
            return RemoteResult(command, 1 if "ready-v3" in command else 0, "", "")
    runner = ScriptEngineRunner(ROOT, config, config.scriptengine, remote=PatchRemote())
    packing = build_packing(config, 4)
    task = ScriptEngineTask("SIM_1", "scalability", 1, 1, 4, packing, "/remote/run", "")
    runner.prepare_task("test", task, tmp_path / "inputs")
    first = script.read_bytes()
    runner.prepare_task("test", task, tmp_path / "inputs")
    assert script.read_bytes() == first
    assert inputs and "experiment.id[:3]" in inputs[0]
    assert script.read_text().count("- base.link:") == 4
    assert (Path(runtime) / ".autolb-runtime").read_text() == "ready-v3\n"


@pytest.mark.parametrize(("method", "transfer_limit"), [
    ("function_fit", 3), ("function_fit", 1), ("function_fit", 0),
    ("min_max", 3), ("min_max", 1), ("min_max", 0),
])
def test_fake_complete_workflow_runs_all_phases_and_selects_measurements(tmp_path, monkeypatch, method, transfer_limit):
    import csv
    import math
    import yaml
    from src.metrics.dataset import append_table
    from src.scriptengine.orchestrator import _task_from_job
    data = yaml.safe_load(CONFIG.read_text())
    data.setdefault("balancing", {})["optimizer_samples"] = 100
    data["balancing"]["method"] = method
    if transfer_limit < 3:
        from src.balancers import measured_transfer, min_max
        if method == "min_max":
            original = min_max.select_candidates

            def limited(config, rows, *args, **kwargs):
                candidates = original(config, rows, *args, **kwargs)
                return candidates[:transfer_limit] if any(row['phase'] == 'balancing' for row in rows) else candidates

            monkeypatch.setattr(min_max, 'select_candidates', limited)
        else:
            original = measured_transfer.select_candidates
            monkeypatch.setattr(measured_transfer, 'select_candidates',
                                lambda config, rows: original(config, rows)[:transfer_limit])
        if not transfer_limit:
            data["balancing"]["iterations"] = 3
    profile = tmp_path / "config.yml"
    profile.write_text(yaml.safe_dump(data))
    orchestrator = ScriptEngineOrchestrator(ROOT, profile, tmp_path / "state.json",
        ScriptEngineOptions(poll_interval_seconds=.001))
    layout = ExperimentLayout("/fake/run", "19900101", "fake-input-digest", .1)
    submissions = []
    def submit(task, runtime):
        item = Submission(str(100 + len(submissions)), runtime, task.run_dir, task.name)
        submissions.append(item)
        return item
    orchestrator.runner = SimpleNamespace(
        experiment_layout=lambda: layout,
        preflight=lambda: SimpleNamespace(project_root="/fake/model", run_root=layout.run_root,
            start_date=layout.start_date, experiment_digest=layout.source_digest, warnings=()),
        prepare_task=lambda *args: None,
        submit_prepared=submit,
        poll=lambda items: {item.job_id: PollResult("COMPLETED", result={"job_id": item.job_id}) for item in items})
    def post(state, job):
        simulation = state["jobs"][job["simulation"]]
        task = _task_from_job(simulation)
        rows = []
        for name in ("oifs", "nemo"):
            ranks = task.packing.ranks[name]
            threads = orchestrator.config.component_nthreads.get(name, 1)
            rate = (3 if name == "oifs" else 2) / (.08 + .92/ranks + .00001*(ranks-1))
            rows.append({"component_name": name, "nproc": ranks, "nthreads": threads,
                         "ncores": ranks*threads, "sypd": rate, "chsy": 24*ranks*threads/rate, "exec_time": 1000/rate,
                         "cpl_cost": .4 if method == "min_max" and name == "oifs" else .1})
        rate = .8 * min(row["sypd"] for row in rows)
        cores = sum(task.packing.cores.values())
        rows.append({"component_name": "coupled", "nproc": sum(task.packing.ranks.values()), "nthreads": 1,
                     "ncores": cores, "sypd": rate, "chsy": 24*cores/rate, "cpl_cost": .1, "exec_time": 1000/rate})
        table = tmp_path / f"{job['id']}.csv"
        with table.open("w", newline="") as stream:
            writer = csv.DictWriter(stream, fieldnames=rows[0])
            writer.writeheader()
            writer.writerows(rows)
        count = append_table(table, orchestrator.dataset, {"phase": task.phase, "iteration": task.iteration,
            "member": task.member, "chunk": 1, "packing": simulation["packing"]})
        return {"rows": count}
    orchestrator._run_post_lucia = post
    state = orchestrator.run()
    assert len(submissions) == 8 + transfer_limit
    cancelled = [job for job in state["jobs"].values() if job["status"] == "cancelled"]
    assert len(cancelled) == 2 * (3 - transfer_limit) + (7 if not transfer_limit else 0)
    assert all(job["skip_reason"] == "no feasible novel transfer" and not job["attempts"] for job in cancelled)
    assert all(job["status"] in {"completed", "cancelled"} for job in state["jobs"].values())
    assert state["jobs"]["FINAL_REPORT"]["status"] == "completed"
    with orchestrator.dataset.open() as stream:
        rows = list(csv.DictReader(stream))
    assert len(rows) == 3 * len(submissions)
    report = yaml.safe_load((orchestrator.state_dir / "final_report.yml").read_text())
    winner = report["best_measured"]
    assert any(row["component_name"] == "coupled" and all(row[key] == winner[key]
        for key in ("phase", "iteration", "member")) for row in rows)
    assert math.isfinite(winner["objective"])
    if method == "function_fit":
        assert [item["iteration"] for item in report["prediction_quality"]] == [1]
        second = yaml.safe_load((orchestrator.state_dir / "candidates_2.yml").read_text())
        assert [candidate["strategy"] for candidate in second["candidates"]] == ["balance_transfer"] * transfer_limit
    assert orchestrator.run()["jobs"]["FINAL_REPORT"]["status"] == "completed"
    assert len(submissions) == 8 + transfer_limit
    assert (orchestrator.state_dir / "workflow.svg").is_file()
    final_svg = (orchestrator.state_dir / "final_report.svg").read_text()
    assert "#1d4ed8" not in final_svg
    if method == "function_fit":
        assert final_svg.count("<!-- fit -->") + final_svg.count(">fit<") == 4
