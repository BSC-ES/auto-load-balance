from __future__ import annotations

import argparse
import csv
import hashlib
import json
import subprocess
import sys
from concurrent.futures import FIRST_COMPLETED, Future, ThreadPoolExecutor, wait
from pathlib import Path
from threading import RLock
from typing import Any

import yaml

from ..config.cases import resolve_case
from ..config.models import ScriptEngineConfig, WorkflowConfig
from ..packing import Packing, build_packing, scalability_node_counts, write_packing
from ..cli.run_load_balancer_autosubmit import (
    amdahl,
    exponential,
    fit_models,
    outlier_members,
    random_candidate_space,
    residual_outliers,
    select_candidates,
    write_diagnostics,
)
from .configs import ExperimentLayout, ScriptEngineTask, safe_task_name, task_run_dir, task_runtime_dir, workflow_digest
from .graph import render_graph
from .options import ScriptEngineOptions
from .post import LuciaProcessor
from .runner import ScriptEngineRunner, SimulationError
from .state import (
    StateError,
    assert_compatible,
    create_state,
    ready_jobs,
    read_state,
    save_state,
    transition,
)


class OrchestrationError(RuntimeError):
    pass


def _task_job(name: str, phase: str, iteration: int, member: int, dependencies: list[str], packing: Path | None, layout: ExperimentLayout, workflow_id: str) -> dict[str, Any]:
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
        jobs.append(_task_job(name, "scalability", 1, member, ["MODEL_BUILT"], packing_path, layout, workflow_id))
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


def _load_rows(path: Path) -> list[dict[str, str]]:
    if not path.exists():
        return []
    with path.open(newline="", encoding="utf8") as stream:
        return list(csv.DictReader(stream))


def _write_candidates(root: Path, iteration: int, config: WorkflowConfig, models, rows, excluded, candidates: list[dict[str, Any]], state_dir: Path) -> None:
    result: list[dict[str, Any]] = []
    for member, candidate in enumerate(candidates, start=1):
        ranks = {name: int(candidate[name]) for name in config.components.balanced}
        packing = build_packing(config, int(candidate["nodes"]), ranks)
        packing_path = state_dir / "packings" / f"SIM_BALANCING_{iteration}_{member}.yml"
        write_packing(packing_path, packing)
        predictions = {
            name: {
                "sypd": float(amdahl(ranks[name], *models[name][0])),
                "chsy": float(exponential(ranks[name], *models[name][1])),
                "cpl_cost": None,
            }
            for name in ranks
        }
        predictions["coupled"] = {
            "sypd": min(value["sypd"] for value in predictions.values()),
            "chsy": sum(value["chsy"] for value in predictions.values()),
            "cpl_cost": None,
        }
        result.append({
            "member": member,
            "strategy": candidate.get("strategy", "global_search"),
            "refinement_source": candidate.get("refinement_source"),
            "balance_step": candidate.get("balance_step"),
            "predicted_score": candidate["predicted_score"],
            "predicted_balance_ratio": candidate["predicted_balance_ratio"],
            "balance_target_met": candidate["balance_target_met"],
            "iteration": iteration,
            "nodes": int(candidate["nodes"]),
            "ranks": ranks,
            "packing": str(packing_path),
            "predictions": predictions,
            "predicted_coupled_sypd": predictions["coupled"]["sypd"],
            "predicted_coupled_chsy": predictions["coupled"]["chsy"],
            "predicted_cpl_cost": None,
        })
    output = state_dir / f"candidates_{iteration}.yml"
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(yaml.safe_dump({"case": "ece4-scriptengine", "iteration": iteration, "candidates": result}, sort_keys=False), encoding="utf8")
    audit = {
        "case": "ece4-scriptengine",
        "iteration": iteration,
        "samples": len(rows),
        "excluded": sorted(str(item) for item in excluded),
        "candidate_count": len(result),
    }
    (state_dir / f"lb_audit_{iteration}.yml").write_text(yaml.safe_dump(audit, sort_keys=False), encoding="utf8")


def _generate_candidates(
    root: Path,
    config: WorkflowConfig,
    iteration: int,
    state_dir: Path,
    dataset: Path,
) -> list[dict[str, Any]]:
    rows = _load_rows(dataset)
    if not rows:
        raise OrchestrationError("cannot balance without measurements.csv")
    preliminary = fit_models(rows, config.components.balanced)
    excluded = residual_outliers(rows, config.components.balanced, preliminary)
    models = fit_models(rows, config.components.balanced, excluded)
    candidates = select_candidates(config, models, rows, excluded, case="ece4-scriptengine")
    _write_candidates(root, iteration, config, models, rows, excluded, candidates, state_dir)
    write_diagnostics(
        root,
        rows,
        candidates,
        models,
        random_candidate_space(config, models, config.balancing.optimizer_samples, "ece4-scriptengine", rows),
        excluded,
        iteration,
        config,
        case="ece4-scriptengine",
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


def _run_final_report(root: Path, config_path: Path, dataset: Path, output: Path) -> None:
    command = [
        sys.executable,
        "-m",
        "src.cli.final_report_autosubmit",
        "--case",
        "ece4-scriptengine",
        "--config",
        str(config_path),
        "--dataset",
        str(dataset),
        "--output",
        str(output),
    ]
    result = subprocess.run(command, cwd=root, text=True, capture_output=True, check=False)
    if result.returncode:
        raise OrchestrationError(f"final report failed: {result.stderr.strip() or result.stdout.strip()}")


class ScriptEngineOrchestrator:
    def __init__(self, root: Path, config_path: Path, state_path: Path, options: ScriptEngineOptions | None = None):
        self.root = root.resolve()
        self.config_path = config_path.resolve()
        self.state_path = state_path.resolve()
        self.state_dir = self.state_path.parent / self.state_path.stem
        self.spec, self.config, _ = resolve_case(self.root, "ece4-scriptengine", self.config_path)
        if not self.config.scriptengine:
            raise OrchestrationError("ece4-scriptengine requires the scriptengine configuration section")
        self.contract = self.config.scriptengine
        self.options = options or ScriptEngineOptions()
        self._experiment_layout: ExperimentLayout | None = None
        self._state_lock = RLock()
        self._dataset_lock = RLock()
        self.runner = ScriptEngineRunner(self.root, self.config, self.contract, options=self.options)
        self.dataset = self.state_dir / "measurements.csv"
        self.processor = LuciaProcessor(
            self.root,
            self.config,
            self.runner.remote,
            self.config_path,
            options=self.options,
            dataset_lock=self._dataset_lock,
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
        layout = self._layout()
        input_digest = self._input_digest(layout)
        if self.state_path.exists():
            state = read_state(self.state_path)
            assert_compatible(state, input_digest)
            return state
        state_key = hashlib.sha256(str(self.state_path).encode("utf8")).hexdigest()[:8]
        workflow_id = f"scriptengine-{state_key}-{input_digest[:8]}"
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
        state = read_state(self.state_path)
        assert_compatible(state, self._input_digest(self._layout()))
        return state

    def _save_graph(self, state: dict[str, Any]) -> None:
        with self._state_lock:
            save_state(self.state_path, state)
            render_graph(state, self.state_dir)

    def _transition(self, state: dict[str, Any], job_id: str, status: str, **fields: Any) -> dict[str, Any]:
        with self._state_lock:
            return transition(state, job_id, status, **fields)

    def _ready_jobs(self, state: dict[str, Any]) -> list[dict[str, Any]]:
        with self._state_lock:
            return list(ready_jobs(state))

    def _run_post_lucia(self, state: dict[str, Any], job: dict[str, Any]) -> dict[str, Any]:
        simulation = state["jobs"][job["simulation"]]
        task = _task_from_job(simulation)
        return self.processor.process(
            task,
            Path(simulation["packing"]),
            self.dataset,
            simulation.get("slurm_accounting"),
        )

    def _schedule_post_lucia(
        self,
        state: dict[str, Any],
        job: dict[str, Any],
        executor: ThreadPoolExecutor,
    ) -> Future[Any]:
        self._transition(state, job["id"], "running")
        self._save_graph(state)
        future = executor.submit(self._run_post_lucia, state, job)

        def finalize(done: Future[Any]) -> None:
            try:
                result = done.result()
            except Exception as exc:
                self._transition(state, job["id"], "failed", error=str(exc))
            else:
                self._transition(state, job["id"], "completed", **result)
            self._save_graph(state)

        future.add_done_callback(finalize)
        return future

    def _schedule_simulation(
        self,
        state: dict[str, Any],
        job: dict[str, Any],
        executor: ThreadPoolExecutor,
    ) -> Future[Any]:
        if job["status"] in {"waiting", "ready"}:
            self._transition(state, job["id"], "ready")
            self._save_graph(state)
        future = executor.submit(self._run_simulation, state, job)

        def finalize(done: Future[Any]) -> None:
            try:
                done.result()
            except Exception as exc:
                if state["jobs"][job["id"]]["status"] not in {"completed", "failed", "cancelled"}:
                    self._transition(state, job["id"], "failed", error=str(exc))
                self._save_graph(state)

        future.add_done_callback(finalize)
        return future

    def _run_simulation(self, state: dict[str, Any], job: dict[str, Any]) -> None:
        task = _task_from_job(job)
        runtime_key = job.get("runtime_id") or state["workflow_id"]
        remote_runtime = job.get("remote_runtime") or task_runtime_dir(self.contract, self.contract.project_root, runtime_key, task.name)
        input_dir = self.state_dir / "inputs" / task.name
        if job["status"] in {"submitting", "queued", "running"}:
            submission = self.runner.recover(task, remote_runtime, job.get("job_id"))
            if submission is None:
                raise SimulationError(f"submission for {task.name} is ambiguous; inspect remote Slurm state before retrying")
        else:
            self.runner.prepare_task(state["workflow_id"], task, input_dir)
            self._transition(state, task.name, "submitting", remote_runtime=remote_runtime, run_dir=task.run_dir)
            self._save_graph(state)
            submission = self.runner.submit_prepared(task, remote_runtime)
        if state["jobs"][task.name]["status"] == "submitting":
            self._transition(state, task.name, "queued", remote_runtime=submission.remote_runtime, run_dir=submission.remote_run_dir)
            with self._state_lock:
                state["jobs"][task.name]["job_id"] = submission.job_id
                state["jobs"][task.name].pop("error", None)
            self._save_graph(state)
        elif not state["jobs"][task.name].get("job_id"):
            with self._state_lock:
                state["jobs"][task.name]["job_id"] = submission.job_id
            self._save_graph(state)
        def on_slurm_state(slurm_state: str) -> None:
            if slurm_state == "RUNNING" and state["jobs"][task.name]["status"] == "queued":
                self._transition(state, task.name, "running")
                self._save_graph(state)

        result = self.runner.wait(submission, on_state=on_slurm_state)
        self._transition(state, task.name, "completed", **{key: value for key, value in result.items() if key != "job_id"})
        self._save_graph(state)

    def _prepare_simulation_retry(self, state: dict[str, Any], job: dict[str, Any]) -> None:
        attempt = int(job.get("attempts", 0)) + 1
        runtime_id = f"{state['workflow_id']}-{safe_task_name(job['id'])}-retry{attempt}"
        with self._state_lock:
            job["runtime_id"] = runtime_id
            job["remote_runtime"] = None
            job.pop("job_id", None)
            job["run_dir"] = task_run_dir(self._layout(), job["id"], runtime_id)

    def _run_job(self, state: dict[str, Any], job: dict[str, Any]) -> None:
        if job["kind"] == "preflight":
            result = self.preflight()
            self._transition(state, job["id"], "completed", preflight=result)
        elif job["kind"] == "simulation":
            self._run_simulation(state, job)
            return
        elif job["kind"] == "post_lucia":
            simulation = state["jobs"][job["simulation"]]
            task = _task_from_job(simulation)
            result = self.processor.process(task, Path(simulation["packing"]), self.dataset)
            self._transition(state, job["id"], "completed", **result)
        elif job["kind"] == "load_balance":
            _generate_candidates(self.root, self.config, int(job["iteration"]), self.state_dir, self.dataset)
            _update_balancing_jobs(state, int(job["iteration"]), self.state_dir, self._layout())
            self._transition(state, job["id"], "completed")
        elif job["kind"] == "final_report":
            report = self.state_dir / "final_report.yml"
            _run_final_report(self.root, self.config_path, self.dataset, report)
            self._transition(state, job["id"], "completed", report=str(report))
        else:
            raise OrchestrationError(f"unknown workflow job kind: {job['kind']}")
        self._save_graph(state)

    def run(self, retry_failed: bool = False, stop_after: str | None = None) -> dict[str, Any]:
        state = self.initialize()
        simulation_workers = max(self.config.scalability.members, self.config.balancing.members)
        simulation_executor = ThreadPoolExecutor(
            max_workers=simulation_workers,
            thread_name_prefix="autolb-simulation",
        )
        post_executor = ThreadPoolExecutor(
            max_workers=max(2, self.config.scalability.members, self.config.balancing.members),
            thread_name_prefix="autolb-post-lucia",
        )
        simulation_futures: dict[str, Future[Any]] = {}
        post_futures: dict[str, Future[Any]] = {}

        def consume_done(futures: dict[str, Future[Any]]) -> None:
            for job_id, future in list(futures.items()):
                if not future.done():
                    continue
                try:
                    future.result()
                except Exception:
                    pass
                del futures[job_id]

        try:
            active = [job for job in state["jobs"].values() if job["status"] in {"submitting", "queued", "running"}]
            for job in active:
                if job["kind"] != "simulation":
                    raise OrchestrationError(f"non-simulation job is active after restart: {job['id']}")
                simulation_futures[job["id"]] = self._schedule_simulation(state, job, simulation_executor)
            if retry_failed:
                for job in state["jobs"].values():
                    if job["status"] == "failed":
                        if job["kind"] == "simulation":
                            self._prepare_simulation_retry(state, job)
                        self._transition(state, job["id"], "ready")
                        self._save_graph(state)
            while True:
                consume_done(simulation_futures)
                consume_done(post_futures)
                failed = [job["id"] for job in state["jobs"].values() if job["status"] == "failed"]
                if failed:
                    raise OrchestrationError(f"workflow has failed jobs: {', '.join(failed)}")

                ready = self._ready_jobs(state)
                for job in [item for item in ready if item["kind"] == "post_lucia" and item["id"] not in post_futures]:
                    self._transition(state, job["id"], "ready")
                    self._save_graph(state)
                    post_futures[job["id"]] = self._schedule_post_lucia(state, job, post_executor)
                    if stop_after == job["id"]:
                        post_futures[job["id"]].result()
                        return state

                ready = self._ready_jobs(state)
                for job in [item for item in ready if item["kind"] == "simulation" and item["id"] not in simulation_futures]:
                    simulation_futures[job["id"]] = self._schedule_simulation(state, job, simulation_executor)
                    if stop_after == job["id"]:
                        simulation_futures[job["id"]].result()
                        return state

                local_ready = [
                    job for job in self._ready_jobs(state)
                    if job["kind"] not in {"simulation", "post_lucia"}
                ]
                if local_ready:
                    job = local_ready[0]
                    self._transition(state, job["id"], "ready")
                    self._save_graph(state)
                    try:
                        self._run_job(state, job)
                    except Exception as exc:
                        if state["jobs"][job["id"]]["status"] in {"ready", "submitting", "queued", "running"}:
                            self._transition(state, job["id"], "failed", error=str(exc))
                            self._save_graph(state)
                        raise
                    if stop_after == job["id"]:
                        return state
                    continue

                pending = [
                    future for future in [*simulation_futures.values(), *post_futures.values()]
                    if not future.done()
                ]
                if pending:
                    wait(pending, return_when=FIRST_COMPLETED)
                    continue
                active = [job["id"] for job in state["jobs"].values() if job["status"] not in {"completed", "cancelled"}]
                if active:
                    raise OrchestrationError(f"workflow is waiting on unresolved jobs: {', '.join(active)}")
                return state
        finally:
            simulation_executor.shutdown(wait=True)
            post_executor.shutdown(wait=True)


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
    parser.add_argument("--case", required=True, choices=("ece4-scriptengine",))
    parser.add_argument("--rootdir", type=Path, default=Path(__file__).resolve().parents[2])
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
    parser.add_argument("--lucia-script", type=Path, default=Path("deps/lucia-lite/lucia_lite_v2.py"))
    parser.add_argument("--lucia-average", type=_nonnegative_int, nargs=3, metavar=("A", "B", "C"), default=(30, 30, 128))
    return parser.parse_args()


def _default_state_path(root: Path, config_path: Path) -> Path:
    _, config, _ = resolve_case(root, "ece4-scriptengine", config_path)
    if not config.scriptengine:
        raise OrchestrationError("ece4-scriptengine requires the scriptengine configuration section")
    output_local = Path(config.scriptengine.output_local)
    if not output_local.is_absolute():
        output_local = root / output_local
    return output_local / "scriptengine" / "state.json"


def main() -> None:
    args = parse_args()
    root = args.rootdir.resolve()
    config_path = (args.config or root / "config" / "ecearth4-scriptengine.yml").resolve()
    state_path = args.state.resolve() if args.state else _default_state_path(root, config_path)
    options = ScriptEngineOptions(
        poll_interval_seconds=args.poll_interval_seconds,
        submission_timeout_seconds=args.submission_timeout_seconds,
        run_timeout_seconds=args.run_timeout_seconds,
        lucia_script=args.lucia_script,
        lucia_average=tuple(args.lucia_average),
    )
    orchestrator = ScriptEngineOrchestrator(root, config_path, state_path, options)
    if args.preflight:
        print(json.dumps(orchestrator.preflight(), indent=2))
        return
    if args.initialize:
        state = orchestrator.initialize()
        print(json.dumps({"state": str(state_path), "workflow_id": state["workflow_id"], "jobs": len(state["jobs"])}, indent=2))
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
    orchestrator.run(retry_failed=args.retry_failed, stop_after=args.stop_after)
    print(f"AutoLB ScriptEngine workflow completed: {state_path}")


if __name__ == "__main__":
    main()
