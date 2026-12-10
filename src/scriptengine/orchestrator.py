from __future__ import annotations

import argparse
import hashlib
import json
import subprocess
import sys
import os
import time
from concurrent.futures import FIRST_COMPLETED, Future, ThreadPoolExecutor, wait
from pathlib import Path
from typing import Any

import yaml

from ..config.cases import resolve_case
from ..config.config_manager import ConfigManager
from ..config.models import WorkflowConfig
from ..packing import Packing, build_packing, scalability_node_counts, write_packing
from ..metrics.validation import read_measurements
from ..balancers.pipeline import analyze_scriptengine_round, candidate_record
from ..plotters.function_fit import write_diagnostics
from ..balancers.function_fit import prediction_metadata, random_candidate_space
from .configs import ExperimentLayout, ScriptEngineTask, safe_task_name, task_run_dir, task_runtime_dir, workflow_digest
from .graph import render_graph
from .options import ScriptEngineOptions
from .local_runner import LocalScriptEngineRunner
from .post import LuciaProcessor
from .runner import ScriptEngineRunner, SimulationError
from .remote import RemoteError
from .state import (
    assert_compatible,
    create_state,
    ready_jobs,
    read_state,
    save_state,
    transition,
    workflow_lock,
)


class OrchestrationError(RuntimeError):
    pass


def _task_job(name: str, phase: str, iteration: int, member: int, dependencies: list[str], packing: Path | None, layout: ExperimentLayout, workflow_id: str, nodes: int | None = None) -> dict[str, Any]:
    task = {
        "id": name,
        "kind": "simulation",
        "phase": phase,
        "iteration": iteration,
        "member": member,
        "dependencies": dependencies,
        "packing": str(packing) if packing else None,
    }
    if packing:
        task["nodes"] = nodes
        task["run_dir"] = task_run_dir(layout, name, workflow_id)
        task["remote_runtime"] = None
    return task


def build_initial_jobs(config: WorkflowConfig, layout: ExperimentLayout, state_dir: Path, workflow_id: str) -> list[dict[str, Any]]:
    jobs: list[dict[str, Any]] = [{"id": "MODEL_BUILT", "kind": "preflight", "dependencies": []}]
    packing_dir = state_dir / "packings"
    nodes = scalability_node_counts(config.scalability.min_nodes, config.scalability.max_nodes, config.scalability.members)
    previous_posts: list[str] = []
    for member, node_count in enumerate(nodes, start=1):
        name = f"SIM_SCALABILITY_{member}"
        packing = build_packing(config, node_count)
        packing_path = packing_dir / f"{name}.yml"
        write_packing(packing_path, packing)
        jobs.append(_task_job(name, "scalability", 1, member, ["MODEL_BUILT"], packing_path, layout, workflow_id, nodes=node_count))
        post = f"POST_LUCIA_SCALABILITY_{member}"
        jobs.append({
            "id": post,
            "kind": "post_lucia",
            "phase": "scalability",
            "iteration": 1,
            "member": member,
            "dependencies": [name],
            "simulation": name,
        })
        previous_posts.append(post)

    for iteration in range(1, config.balancing.iterations + 1):
        load_balance = f"LOAD_BALANCE_{iteration}"
        dependencies = previous_posts if iteration == 1 else [
            f"POST_LUCIA_BALANCING_{iteration - 1}_{member}"
            for member in range(1, config.balancing.members + 1)
        ]
        jobs.append({
            "id": load_balance,
            "kind": "load_balance",
            "iteration": iteration,
            "member": 0,
            "dependencies": dependencies,
        })
        posts: list[str] = []
        for member in range(1, config.balancing.members + 1):
            simulation = f"SIM_BALANCING_{iteration}_{member}"
            jobs.append(_task_job(simulation, "balancing", iteration, member, [load_balance], None, layout, workflow_id))
            post = f"POST_LUCIA_BALANCING_{iteration}_{member}"
            jobs.append({
                "id": post,
                "kind": "post_lucia",
                "phase": "balancing",
                "iteration": iteration,
                "member": member,
                "dependencies": [simulation],
                "simulation": simulation,
            })
            posts.append(post)
        previous_posts = posts
    jobs.append({
        "id": "FINAL_REPORT",
        "kind": "final_report",
        "dependencies": previous_posts,
    })
    return jobs


def _load_packing(path: Path) -> Packing:
    data = yaml.safe_load(path.read_text(encoding="utf8"))
    return Packing(
        nodes=int(data["nodes"]),
        groups=list(data["groups"]),
        ranks={name: int(value) for name, value in data["ranks"].items()},
        cores={name: int(value) for name, value in data["cores"].items()},
        idle_cores=int(data["idle_cores"]),
    )


def _task_from_job(job: dict[str, Any]) -> ScriptEngineTask:
    packing_path = job.get("packing")
    if not packing_path:
        raise OrchestrationError(f"simulation has no packing: {job['id']}")
    packing = _load_packing(Path(packing_path))
    return ScriptEngineTask(
        name=job["id"],
        phase=job["phase"],
        iteration=int(job["iteration"]),
        member=int(job["member"]),
        nodes=packing.nodes,
        packing=packing,
        run_dir=job["run_dir"],
        remote_runtime=job.get("remote_runtime") or "",
    )


def _write_candidates(root: Path, iteration: int, config: WorkflowConfig, models, rows, excluded, candidates: list[dict[str, Any]], state_dir: Path) -> None:
    result: list[dict[str, Any]] = []
    for member, candidate in enumerate(candidates, start=1):
        ranks = {name: int(candidate[name]) for name in config.components.balanced}
        packing = build_packing(config, int(candidate["nodes"]), ranks)
        packing_path = state_dir / "packings" / f"SIM_BALANCING_{iteration}_{member}.yml"
        write_packing(packing_path, packing)
        result.append({**candidate_record(config, models, candidate, member, packing_path), "iteration": iteration})
    output = state_dir / f"candidates_{iteration}.yml"
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(yaml.safe_dump({"case": config._case or "ece4-scriptengine", "iteration": iteration, "candidates": result}, sort_keys=False), encoding="utf8")
    audit = {
        "case": config._case or "ece4-scriptengine",
        "iteration": iteration,
        "samples": len(rows),
        "excluded": sorted(str(item) for item in excluded),
        "candidate_count": len(result),
        "prediction_model": prediction_metadata(config, models) if models else None,
        "fit_parameters": {name: {"sypd_amdahl": [float(value) for value in values[0]],
                                  "chsy_exponential": [float(value) for value in values[1]]}
                           for name, values in models.items()},
    }
    (state_dir / f"lb_audit_{iteration}.yml").write_text(yaml.safe_dump(audit, sort_keys=False), encoding="utf8")


def _generate_candidates(
    root: Path,
    config: WorkflowConfig,
    iteration: int,
    state_dir: Path,
    dataset: Path,
) -> list[dict[str, Any]]:
    rows = read_measurements(dataset, config.components.balanced)
    analysis_args = {}
    if config.balancing.method == "min_max":
        from ..balancers.min_max import previous_steps
        analysis_args["min_max_steps"] = previous_steps(state_dir, iteration)
    analysis = analyze_scriptengine_round(config, rows, iteration, **analysis_args)
    models, excluded, candidates = analysis.models, analysis.excluded, analysis.candidates
    _write_candidates(root, iteration, config, models, rows, excluded, candidates, state_dir)
    write_diagnostics(
        root,
        rows,
        candidates,
        models,
        random_candidate_space(config, models, config.balancing.optimizer_samples, config._case or "ece4-scriptengine", rows),
        excluded,
        iteration,
        config,
        case=config._case or "ece4-scriptengine",
        output_dir=state_dir,
        candidate_dir=state_dir,
    )
    return candidates


def _update_balancing_jobs(state: dict[str, Any], iteration: int, state_dir: Path, layout: ExperimentLayout) -> None:
    candidates_path = state_dir / f"candidates_{iteration}.yml"
    data = yaml.safe_load(candidates_path.read_text(encoding="utf8"))
    by_member = {int(item["member"]): item for item in data["candidates"]}
    for member, candidate in by_member.items():
        name = f"SIM_BALANCING_{iteration}_{member}"
        job = state["jobs"][name]
        job["packing"] = candidate["packing"]
        job["nodes"] = candidate["nodes"]
        job["ranks"] = candidate["ranks"]
        job["run_dir"] = task_run_dir(layout, name, state["workflow_id"])
        job["remote_runtime"] = None


def _run_final_report(root: Path, config_path: Path, dataset: Path, output: Path, case="ece4-scriptengine") -> None:
    command = [
        sys.executable,
        "-m",
        f"{__package__.split('.')[0]}.cli.final_report_autosubmit",
        "--case",
        case,
        "--config",
        str(config_path),
        "--dataset",
        str(dataset),
        "--output",
        str(output),
    ]
    environment = os.environ.copy()
    if __package__.startswith("src."):
        source = str(Path(__file__).resolve().parents[2])
        environment["PYTHONPATH"] = source + os.pathsep + environment.get("PYTHONPATH", "")
    result = subprocess.run(command, cwd=root, env=environment, text=True, capture_output=True, check=False)
    if result.returncode:
        raise OrchestrationError(f"final report failed: {result.stderr.strip() or result.stdout.strip()}")


class ScriptEngineOrchestrator:
    def __init__(self, root: Path, config_path: Path, state_path: Path, options: ScriptEngineOptions | None = None, *, case="ece4-scriptengine"):
        self.root = root.resolve()
        self.config_path = config_path.resolve()
        self.state_path = state_path.resolve()
        self.state_dir = self.state_path.parent / self.state_path.stem
        self.spec, self.config, _ = resolve_case(self.root, case, self.config_path)
        self.options = options or ScriptEngineOptions()
        self._experiment_layout: ExperimentLayout | None = None
        if case == "toy-model":
            from .toy_runner import LocalToyModelRunner, ToyModelRunner

            self.contract = self.config.toy_model
            runner_type = ToyModelRunner if self.contract.remote_host else LocalToyModelRunner
        else:
            self.contract = self.config.scriptengine
            runner_type = ScriptEngineRunner if self.contract.remote_host else LocalScriptEngineRunner
        self.runner = runner_type(self.root, self.config, self.contract, options=self.options)
        self.dataset = self.state_dir / "measurements.csv"
        self.resolved_path = self.state_dir / "config.resolved.yml"
        self.processor = LuciaProcessor(
            self.root,
            self.config,
            self.runner.remote,
            self.resolved_path,
            options=self.options,
            artifact_root=self.state_dir / "artifacts",
        )

    def _layout(self) -> ExperimentLayout:
        if self._experiment_layout is None:
            self._experiment_layout = self.runner.experiment_layout()
        return self._experiment_layout

    def _input_digest(self, layout: ExperimentLayout) -> str:
        digest = hashlib.sha256()
        digest.update(workflow_digest(self.config_path, self.config).encode())
        digest.update(layout.source_digest.encode())
        return digest.hexdigest()

    def initialize(self) -> dict[str, Any]:
        self.state_dir.mkdir(parents=True, exist_ok=True)
        if self.config._source_text != self.config_path.read_text(encoding="utf8"):
            raise OrchestrationError("configuration changed after loading; rerun to resolve it")
        layout = self._layout()
        input_digest = self._input_digest(layout)
        if self.state_path.exists():
            state = read_state(self.state_path)
            assert_compatible(state, input_digest)
            if self.resolved_path.exists():
                frozen = ConfigManager.load_config(self.resolved_path, case=self.spec.name)
                if frozen.model_dump(mode="json") != self.config.model_dump(mode="json"):
                    raise OrchestrationError("resolved configuration differs from study inputs")
            else:
                ConfigManager.write_snapshot(self.config, self.state_dir)
            return state
        ConfigManager.write_snapshot(self.config, self.state_dir)
        state_key = hashlib.sha256(str(self.state_path).encode("utf8")).hexdigest()[:8]
        adapter = "toy-model" if self.spec.name == "toy-model" else "scriptengine"
        workflow_id = f"{adapter}-{state_key}-{input_digest[:8]}"
        jobs = build_initial_jobs(self.config, layout, self.state_dir, workflow_id)
        state = create_state(workflow_id, input_digest, jobs)
        state["experiment_layout"] = {
            "run_root": layout.run_root,
            "start_date": layout.start_date,
            "source_digest": layout.source_digest,
        }
        save_state(self.state_path, state)
        render_graph(state, self.state_dir)
        return state

    def preflight(self) -> dict[str, Any]:
        result = self.runner.preflight()
        self._experiment_layout = ExperimentLayout(result.run_root, result.start_date, result.experiment_digest)
        return {
            "project_root": result.project_root,
            "run_root": result.run_root,
            "start_date": result.start_date,
            "experiment_digest": result.experiment_digest,
            "warnings": list(result.warnings),
        }

    def status(self) -> dict[str, Any]:
        return read_state(self.state_path)

    def _save_graph(self, state: dict[str, Any]) -> None:
        save_state(self.state_path, state)
        render_graph(state, self.state_dir)

    def _transition(self, state: dict[str, Any], job_id: str, status: str, **fields: Any) -> dict[str, Any]:
        return transition(state, job_id, status, **fields)

    def _ready_jobs(self, state: dict[str, Any]) -> list[dict[str, Any]]:
        return ready_jobs(state)

    def _run_post_lucia(self, state: dict[str, Any], job: dict[str, Any]) -> dict[str, Any]:
        simulation = state["jobs"][job["simulation"]]
        task = _task_from_job(simulation)
        return self.processor.process(
            task,
            Path(simulation["packing"]),
            self.dataset,
            simulation.get("slurm_accounting"),
        )

    def _schedule_post_lucia(self, state, job, executor) -> Future[Any]:
        self._transition(state, job["id"], "ready")
        self._transition(state, job["id"], "running")
        self._save_graph(state)
        return executor.submit(self._run_post_lucia, state, job)


    def _start_simulation(self, state: dict[str, Any], job: dict[str, Any]):
        task = _task_from_job(job)
        runtime_key = job.get("runtime_id") or state["workflow_id"]
        remote_runtime = job.get("remote_runtime") or task_runtime_dir(self.contract, self.contract.project_root, runtime_key, task.name)
        if job["status"] in {"submitting", "queued", "running"}:
            submission = self.runner.recover(task, remote_runtime, job.get("job_id"))
            if submission is None:
                raise SimulationError(f"submission for {task.name} is ambiguous; inspect the execution receipt and job state before retrying")
        else:
            self.runner.prepare_task(runtime_key, task, self.state_dir / "inputs" / task.name)
            self._transition(state, task.name, "submitting", remote_runtime=remote_runtime, run_dir=task.run_dir)
            self._save_graph(state)
            submission = self.runner.submit_prepared(task, remote_runtime)
        if job["status"] == "submitting":
            self._transition(state, task.name, "queued", remote_runtime=submission.remote_runtime, run_dir=submission.remote_run_dir)
        job["job_id"] = submission.job_id
        job.pop("error", None)
        self._save_graph(state)
        return submission

    def _prepare_simulation_retry(self, state: dict[str, Any], job: dict[str, Any]) -> None:
        attempt = int(job.get("attempts", 0)) + 1
        runtime_id = f"{state['workflow_id']}-{safe_task_name(job['id'])}-retry{attempt}"
        job["runtime_id"] = runtime_id
        job["remote_runtime"] = None
        job.pop("job_id", None)
        job["run_dir"] = task_run_dir(self._layout(), job["id"], runtime_id)

    def _run_job(self, state: dict[str, Any], job: dict[str, Any]) -> None:
        if job["kind"] == "preflight":
            result = self.preflight()
            self._transition(state, job["id"], "completed", preflight=result)
        elif job["kind"] == "load_balance":
            iteration = int(job["iteration"])
            candidates = _generate_candidates(self.root, self.config, iteration, self.state_dir, self.dataset)
            _update_balancing_jobs(state, iteration, self.state_dir, self._layout())
            policy = self.config.balancing
            if policy.method == "min_max" or (iteration > 1 and policy.refinement == "measured_transfer"):
                for pending in state["jobs"].values():
                    if pending["status"] != "waiting":
                        continue
                    round_number = pending.get("iteration", 0)
                    balancing = pending.get("phase") == "balancing" or pending["kind"] == "load_balance"
                    if balancing and ((round_number == iteration and pending["member"] > len(candidates))
                                      or (round_number > iteration and not candidates)):
                        self._transition(state, pending["id"], "cancelled", skip_reason="no feasible novel transfer")
            self._transition(state, job["id"], "completed")
        elif job["kind"] == "final_report":
            report = self.state_dir / "final_report.yml"
            report_args = {"case": self.spec.name} if self.spec.name == "toy-model" else {}
            _run_final_report(self.root, self.resolved_path, self.dataset, report, **report_args)
            self._transition(state, job["id"], "completed", report=str(report))
        else:
            raise OrchestrationError(f"unknown workflow job kind: {job['kind']}")
        self._save_graph(state)

    def run(self, retry_failed: bool = False, stop_after: str | None = None) -> dict[str, Any]:
        with workflow_lock(self.state_path):
            return self._run(retry_failed, stop_after)

    def _run(self, retry_failed: bool, stop_after: str | None) -> dict[str, Any]:
        state = self.initialize()
        limit = max(self.config.scalability.members, self.config.balancing.members)
        post_executor = ThreadPoolExecutor(max_workers=max(2, limit), thread_name_prefix="autolb-post-lucia")
        active = {}
        post_futures = {}
        next_poll = 0.0

        def consume_posts():
            for name, future in list(post_futures.items()):
                if not future.done():
                    continue
                try:
                    result = future.result()
                except Exception as exc:
                    self._transition(state, name, "failed", error=str(exc))
                else:
                    self._transition(state, name, "completed", **result)
                del post_futures[name]
                self._save_graph(state)

        try:
            for job in state["jobs"].values():
                if job["status"] in {"submitting", "queued", "running"}:
                    if job["kind"] == "simulation":
                        active[job["id"]] = (self._start_simulation(state, job), time.monotonic())
                    else:
                        # Local output/dataset writes are idempotent; replay after interruption.
                        self._transition(state, job["id"], "failed", error="interrupted local task; replaying")
                        self._transition(state, job["id"], "ready")
                elif retry_failed and job["status"] == "failed":
                    if job["kind"] == "simulation":
                        self._prepare_simulation_retry(state, job)
                    self._transition(state, job["id"], "ready")
            self._save_graph(state)
            while True:
                consume_posts()
                failed = [job["id"] for job in state["jobs"].values() if job["status"] == "failed"]
                if failed:
                    raise OrchestrationError(f"workflow has failed jobs: {', '.join(failed)}")
                if stop_after and state["jobs"].get(stop_after, {}).get("status") == "completed":
                    return state
                for job in self._ready_jobs(state):
                    if job["kind"] == "post_lucia" and job["id"] not in post_futures:
                        post_futures[job["id"]] = self._schedule_post_lucia(state, job, post_executor)
                if stop_after not in active:
                    for job in self._ready_jobs(state):
                        if job["kind"] != "simulation" or job["id"] in active or len(active) >= limit:
                            continue
                        self._transition(state, job["id"], "ready")
                        try:
                            active[job["id"]] = (self._start_simulation(state, job), time.monotonic())
                        except Exception as exc:
                            # A lost reply after submission must stay recoverable, not retryable.
                            if job["status"] == "ready":
                                self._transition(state, job["id"], "failed", error=str(exc))
                            self._save_graph(state)
                            raise
                        if stop_after == job["id"]:
                            break
                local = [job for job in self._ready_jobs(state) if job["kind"] not in {"simulation", "post_lucia"}]
                if local:
                    job = local[0]
                    self._transition(state, job["id"], "ready")
                    self._save_graph(state)
                    try:
                        self._run_job(state, job)
                    except Exception as exc:
                        self._transition(state, job["id"], "failed", error=str(exc))
                        self._save_graph(state)
                        raise
                    continue
                now = time.monotonic()
                expired = [name for name, (_, started) in active.items() if now-started >= self.options.run_timeout_seconds]
                if expired:
                    self._save_graph(state)
                    raise OrchestrationError(f"monitoring timeout for {', '.join(expired)}; allocations were not cancelled; rerun to resume")
                if active and now >= next_poll:
                    try:
                        updates = self.runner.poll([submission for submission, _ in active.values()])
                    except (RemoteError, OSError, subprocess.TimeoutExpired) as exc:
                        state["monitoring_error"] = str(exc)
                        self._save_graph(state)
                    else:
                        state.pop("monitoring_error", None)
                        for name, (submission, _) in list(active.items()):
                            update = updates.get(submission.job_id)
                            if update is None:
                                continue
                            if update.error:
                                self._transition(state, name, "failed", error=update.error)
                                del active[name]
                            elif update.result is not None:
                                self._transition(state, name, "completed", **{key: value for key, value in update.result.items() if key != "job_id"})
                                del active[name]
                            elif update.state == "RUNNING" and state["jobs"][name]["status"] == "queued":
                                self._transition(state, name, "running")
                            self._save_graph(state)
                    next_poll = time.monotonic() + self.options.poll_interval_seconds
                    continue
                if post_futures:
                    wait(list(post_futures.values()), timeout=max(0, next_poll-time.monotonic()) if active else None, return_when=FIRST_COMPLETED)
                elif active:
                    time.sleep(max(0, next_poll-time.monotonic()))
                else:
                    unresolved = [job["id"] for job in state["jobs"].values() if job["status"] not in {"completed", "cancelled"}]
                    if unresolved:
                        raise OrchestrationError(f"workflow is waiting on unresolved jobs: {', '.join(unresolved)}")
                    return state
        finally:
            post_executor.shutdown(wait=True)
            consume_posts()


def _positive_float(value: str) -> float:
    parsed = float(value)
    if parsed <= 0:
        raise argparse.ArgumentTypeError("must be positive")
    return parsed


def _nonnegative_int(value: str) -> int:
    parsed = int(value)
    if parsed < 0:
        raise argparse.ArgumentTypeError("must be non-negative")
    return parsed


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Run AutoLB directly through EC-Earth 4 ScriptEngine.")
    parser.add_argument("--case", required=True, choices=("ece4-scriptengine", "toy-model"))
    parser.add_argument("--rootdir", type=Path, default=Path(__file__).resolve().parents[2] if __package__.startswith("src.") else Path.cwd())
    parser.add_argument("--config", type=Path, default=None)
    parser.add_argument("--state", type=Path, default=None)
    parser.add_argument("--preflight", action="store_true")
    parser.add_argument("--initialize", action="store_true", help="Create the local workflow state and graph without remote execution")
    parser.add_argument("--status", action="store_true")
    parser.add_argument("--graph", action="store_true")
    parser.add_argument("--retry-failed", action="store_true")
    parser.add_argument("--stop-after", help="Stop after completing this job, useful for a first integration run")
    parser.add_argument("--poll-interval-seconds", type=_positive_float, default=30.0)
    parser.add_argument("--submission-timeout-seconds", type=_positive_float, default=300.0)
    parser.add_argument("--run-timeout-seconds", type=_positive_float, default=86400.0)
    parser.add_argument("--lucia-script", type=Path, default=None)
    parser.add_argument("--lucia-average", type=_nonnegative_int, nargs=3, metavar=("A", "B", "C"), default=(30, 30, 128))
    return parser.parse_args()


def _default_state_path(root: Path, config_path: Path, case="ece4-scriptengine") -> Path:
    _, config, _ = resolve_case(root, case, config_path)
    contract = config.toy_model if case == "toy-model" else config.scriptengine
    output_local = Path(contract.output_local)
    if not output_local.is_absolute():
        output_local = root / output_local
    return output_local / ("toy-model" if case == "toy-model" else "scriptengine") / "state.json"


def main() -> None:
    args = parse_args()
    root = args.rootdir.resolve()
    _, _, config_path = resolve_case(root, args.case, args.config)
    state_path = args.state.resolve() if args.state else _default_state_path(root, config_path, args.case)
    options = ScriptEngineOptions(
        poll_interval_seconds=args.poll_interval_seconds,
        submission_timeout_seconds=args.submission_timeout_seconds,
        run_timeout_seconds=args.run_timeout_seconds,
        lucia_script=args.lucia_script,
        lucia_average=tuple(args.lucia_average),
    )
    orchestrator = ScriptEngineOrchestrator(root, config_path, state_path, options, case=args.case)
    if args.preflight:
        print(json.dumps(orchestrator.preflight(), indent=2))
        return
    if args.initialize:
        with workflow_lock(state_path):
            state = orchestrator.initialize()
        print(json.dumps({"state": str(state_path), "workflow_id": state["workflow_id"], "jobs": len(state["jobs"]),
                          "configuration": str(orchestrator.resolved_path),
                          "study": ConfigManager.summary(orchestrator.config)}, indent=2))
        return
    if args.status:
        state = orchestrator.status()
        print(json.dumps({job_id: job["status"] for job_id, job in state["jobs"].items()}, indent=2, sort_keys=True))
        return
    if args.graph:
        state = orchestrator.status()
        dot, svg = render_graph(state, orchestrator.state_dir)
        print(json.dumps({"dot": str(dot), "svg": str(svg) if svg else None}, indent=2))
        return
    print(json.dumps(ConfigManager.summary(orchestrator.config)), file=sys.stderr)
    orchestrator.run(retry_failed=args.retry_failed, stop_after=args.stop_after)
    outcome = f"stopped after {args.stop_after}" if args.stop_after else "completed"
    print(f"AutoLB {args.case} workflow {outcome}: {state_path}")


if __name__ == "__main__":
    main()
