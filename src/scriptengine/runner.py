from __future__ import annotations

import shlex
import time
from dataclasses import dataclass
from pathlib import Path
from subprocess import TimeoutExpired
from typing import Any, Callable

import yaml

from ..config.models import ScriptEngineConfig, WorkflowConfig
from ..metrics.edp import parse_slurm_energy, slurm_accounting_command
from .configs import (
    ExperimentLayout,
    ScriptEngineTask,
    load_experiment_layout,
    render_overlay,
    render_reset_overlay,
    render_user_overlay,
    resolve_remote_path,
    safe_task_name,
    task_runtime_dir,
)
from .options import ScriptEngineOptions
from .remote import RemoteExecutor, RemoteError, parse_submission_id, terminal_slurm_state


class PreflightError(RuntimeError):
    pass


class SimulationError(RuntimeError):
    pass


@dataclass(frozen=True)
class PreflightResult:
    project_root: str
    run_root: str
    start_date: str
    experiment_digest: str
    warnings: tuple[str, ...]


@dataclass(frozen=True)
class Submission:
    job_id: str
    remote_runtime: str
    remote_run_dir: str
    task_name: str


@dataclass(frozen=True)
class PollResult:
    state: str
    result: dict[str, Any] | None = None
    error: str | None = None


class ScriptEngineRunner:
    execution_name = "ScriptEngine"
    log_name = "autolb-se.log"

    def __init__(
        self,
        workflow_root: Path,
        config: WorkflowConfig,
        contract: ScriptEngineConfig,
        remote: RemoteExecutor | None = None,
        options: ScriptEngineOptions | None = None,
    ):
        self.workflow_root = workflow_root
        self.config = config
        self.contract = contract
        self.options = options or ScriptEngineOptions()
        self.remote = remote or RemoteExecutor(
            contract.remote_host,
            contract.remote_user,
            known_hosts_file=contract.ssh_known_hosts_file,
        )
        self.project_root = contract.project_root
        self._experiment_layout: ExperimentLayout | None = None

    def _root(self, value: str) -> str:
        return resolve_remote_path(self.project_root, value)

    def experiment_layout(self) -> ExperimentLayout:
        """Read the checked-out experiment config as the single run-root authority."""
        if self._experiment_layout is not None:
            return self._experiment_layout
        experiment_path = self._root(self.contract.experiment_config)
        result = self.remote.run(f"cat {shlex.quote(experiment_path)}", check=False)
        if not result.ok:
            detail = result.stderr.strip() or result.stdout.strip() or "cannot read experiment config"
            raise PreflightError(detail)
        try:
            self._experiment_layout = load_experiment_layout(
                result.stdout,
                self._root(self.contract.runtime_dir),
            )
        except (TypeError, ValueError, yaml.YAMLError) as exc:
            raise PreflightError(f"cannot resolve ScriptEngine experiment layout: {exc}") from exc
        return self._experiment_layout

    def preflight(self) -> PreflightResult:
        contract = self.contract
        checks = [
            ("project root", contract.project_root, "-d"),
            ("runtime directory", self._root(contract.runtime_dir), "-d"),
            ("platform file", self._root(contract.platform_file), "-f"),
            ("experiment config", self._root(contract.experiment_config), "-f"),
            ("ScriptEngine", f"{contract.conda_prefix}/bin/se", "-x"),
        ]
        expressions = [f"test {operator} {shlex.quote(path)}" for _, path, operator in checks]
        output_remote = self._root(contract.output_remote)
        expressions.extend([
            f"mkdir -p {shlex.quote(output_remote)}",
            f"test -w {shlex.quote(output_remote)}",
        ])
        result = self.remote.run(" && ".join(expressions), check=False)
        if not result.ok:
            failed = result.stderr.strip() or result.stdout.strip() or "remote preflight failed"
            raise PreflightError(failed)
        layout = self.experiment_layout()

        warnings: list[str] = []
        status = self.remote.run(
            f"git -C {shlex.quote(self.project_root)} status --porcelain --untracked-files=no --ignore-submodules=all 2>/dev/null || true",
            check=False,
        )
        if status.stdout.strip():
            warnings.append("remote EC-Earth checkout has local changes; AutoLB will not modify them")
        return PreflightResult(
            self.project_root,
            layout.run_root,
            layout.start_date,
            layout.source_digest,
            tuple(warnings),
        )

    def _input_paths(self, task: ScriptEngineTask, input_dir: Path) -> tuple[Path, Path, Path]:
        input_dir.mkdir(parents=True, exist_ok=True)
        user_path = input_dir / "user.yml"
        reset_path = input_dir / "reset.yml"
        overlay_path = input_dir / "allocation.yml"
        user_path.write_text(render_user_overlay(task, self.project_root), encoding="utf8")
        reset_path.write_text(render_reset_overlay(), encoding="utf8")
        overlay_path.write_text(render_overlay(self.config, self.contract, task, self.project_root), encoding="utf8")
        return user_path, reset_path, overlay_path

    def prepare_task(self, workflow_id: str, task: ScriptEngineTask, input_dir: Path) -> tuple[str, str]:
        remote_runtime = task_runtime_dir(self.contract, self.project_root, workflow_id, task.name)
        source_runtime = self._root(self.contract.runtime_dir)
        command = " ".join([
            "set -eu;",
            f"source_runtime={shlex.quote(source_runtime)};",
            f"runtime={shlex.quote(remote_runtime)};",
            "if [ ! -e \"$runtime\" ]; then mkdir -p \"$(dirname \"$runtime\")\"; cp -a \"$source_runtime/.\" \"$runtime/\"; fi;",
            "test -f \"$runtime/scriptlib/main.yml\";",
        ])
        self.remote.run(command)
        user_path, reset_path, overlay_path = self._input_paths(task, input_dir)
        self.remote.upload(user_path, f"{remote_runtime}/autolb-user.yml")
        self.remote.upload(reset_path, f"{remote_runtime}/autolb-reset.yml")
        self.remote.upload(overlay_path, f"{remote_runtime}/autolb-allocation.yml")
        marker = f"{remote_runtime}/.autolb-runtime"
        marker_check = self.remote.run(
            f"test \"$(cat {shlex.quote(marker)} 2>/dev/null)\" = ready-v3",
            check=False,
        )
        if not marker_check.ok:
            # Preserve the compatibility aliases in the isolated runtime only.
            aliases = """\n- base.link:\n    target: \"ICMGG{{ experiment.id }}INIT\"\n    link: \"ICMGG{{ experiment.id[:3] }}_INIT\"\n- base.link:\n    target: \"ICMGG{{ experiment.id }}INIUA\"\n    link: \"ICMGG{{ experiment.id[:3] }}_INIUA\"\n- base.link:\n    target: \"ICMSH{{ experiment.id }}INIT\"\n    link: \"ICMSH{{ experiment.id[:3] }}_INIT\"\n- base.link:\n    target: \"ICMCL{{ experiment.id }}INIT\"\n    link: \"ICMCL{{ experiment.id[:3] }}_INIT\"\n"""
            # Use ScriptEngine's Python, not a platform-specific binary decoder.
            patch = (
                "from pathlib import Path; import sys; "
                "path=Path(sys.argv[1]); marker=Path(sys.argv[2]); root=Path(sys.argv[3]).resolve(); "
                "assert path.parent.resolve().is_relative_to(root), 'scriptlib must be an isolated runtime copy'; "
                "aliases=sys.stdin.read(); source=path.read_text(); "
                "temporary=path.with_suffix('.autolb.tmp'); "
                "temporary.write_text(source if aliases in source else source+aliases); "
                "temporary.replace(path); marker.write_text('ready-v3\\n')"
            )
            command = " ".join([
                shlex.quote(f"{self.contract.conda_prefix}/bin/python"), "-c", shlex.quote(patch),
                shlex.quote(f"{remote_runtime}/scriptlib/setup-oifs.yml"), shlex.quote(marker), shlex.quote(remote_runtime),
            ])
            self.remote.run(command, input=aliases)
        return remote_runtime, task.run_dir

    def _submission_command(self, task: ScriptEngineTask, remote_runtime: str) -> str:
        platform = self._root(self.contract.platform_file)
        experiment = self._root(self.contract.experiment_config)
        user = f"{remote_runtime}/autolb-user.yml"
        reset = f"{remote_runtime}/autolb-reset.yml"
        overlay = f"{remote_runtime}/autolb-allocation.yml"
        receipt = f"{remote_runtime}/.autolb-submission"
        log = f"{remote_runtime}/{self.log_name}"
        token = safe_task_name(f"ALB_{task.name}")[:120]
        parts = [
            "set +e",
            f"cd {shlex.quote(remote_runtime)}",
            f"if command -v conda >/dev/null 2>&1; then eval \"$(conda shell.bash hook)\" && conda activate {shlex.quote(self.contract.conda_prefix)}; "
            f"elif command -v micromamba >/dev/null 2>&1; then eval \"$(micromamba shell hook --shell bash)\" && micromamba activate {shlex.quote(self.contract.conda_prefix)}; "
            "else echo 'neither conda nor micromamba is available' >&2; exit 127; fi",
            'activation_rc=$?; if [ "$activation_rc" -ne 0 ]; then exit "$activation_rc"; fi',
            f"se --loglevel debug {shlex.quote(user)} {shlex.quote(platform)} {shlex.quote(experiment)} {shlex.quote(reset)} {shlex.quote(overlay)} scriptlib/main.yml > {shlex.quote(log)} 2>&1",
            "rc=$?",
            f"job_id=$(grep -oE 'JOBID is[[:space:]]+[0-9]+' {shlex.quote(log)} | tail -1 | grep -oE '[0-9]+$')",
            f"if [ -n \"${{job_id}}\" ]; then printf 'JOB_ID=%s\\n' \"${{job_id}}\" > {shlex.quote(receipt)}.tmp && mv {shlex.quote(receipt)}.tmp {shlex.quote(receipt)}; fi",
            f"printf 'TASK=%s\\nJOB_ID=%s\\nEXIT=%s\\n' {shlex.quote(token)} \"${{job_id:-}}\" \"$rc\"",
            "cat " + shlex.quote(log),
            "exit $rc",
        ]
        return "; ".join(parts)

    def _receipt(self, remote_runtime: str) -> str | None:
        result = self.remote.run(f"cat {shlex.quote(remote_runtime + '/.autolb-submission')}", check=False)
        if not result.ok:
            return None
        for line in result.stdout.splitlines():
            value = line.partition("=")[2].strip() if line.startswith("JOB_ID=") else line.strip()
            if value.isdigit():
                return value
        return None

    def _job_token(self, task, runtime):
        return safe_task_name(f"ALB_{task.name}")[:120]

    def _reconcile(self, task: ScriptEngineTask, runtime: str) -> str | None:
        token = self._job_token(task, runtime)
        result = self.remote.run(
            f"squeue -h -n {shlex.quote(token)} -o %A",
            check=False,
        )
        candidates = [line.strip() for line in result.stdout.splitlines() if line.strip().isdigit()]
        if len(candidates) == 1:
            return candidates[0]
        history = self.remote.run(
            "sacct -X -n -P --name=%s --starttime=now-2days --format=JobIDRaw,JobName" % shlex.quote(token),
            check=False,
        )
        historical = []
        for line in history.stdout.splitlines():
            fields = [field.strip() for field in line.split("|")]
            if len(fields) >= 2 and fields[1] == token and fields[0].split(".", 1)[0].isdigit():
                historical.append(fields[0].split(".", 1)[0])
        return historical[-1] if len(set(historical)) == 1 else None

    def submit_prepared(self, task: ScriptEngineTask, remote_runtime: str) -> Submission:
        result = self.remote.run(
            self._submission_command(task, remote_runtime),
            timeout=self.options.submission_timeout_seconds,
            check=False,
        )
        job_id = self._receipt(remote_runtime) or parse_submission_id(result.stdout + "\n" + result.stderr) or self._reconcile(task, remote_runtime)
        if not job_id:
            raise SimulationError(
                f"{self.execution_name} submission returned no Slurm job ID and could not be reconciled "
                f"(exit {result.returncode}); inspect {remote_runtime}/{self.log_name}"
            )
        return Submission(job_id, remote_runtime, task.run_dir, task.name)

    def recover(self, task: ScriptEngineTask, remote_runtime: str, known_job_id: str | None = None) -> Submission | None:
        job_id = known_job_id or self._receipt(remote_runtime) or self._reconcile(task, remote_runtime)
        if not job_id:
            return None
        return Submission(job_id, remote_runtime, task.run_dir, task.name)

    def submit(self, workflow_id: str, task: ScriptEngineTask, input_dir: Path) -> Submission:
        remote_runtime, _ = self.prepare_task(workflow_id, task, input_dir)
        return self.submit_prepared(task, remote_runtime)

    def poll(self, submissions: list[Submission]) -> dict[str, PollResult]:
        """One scheduler query per batch; absence is not proof of completion."""
        if not submissions:
            return {}
        by_id = {item.job_id: item for item in submissions}
        ids = shlex.quote(",".join(by_id))
        queue = self.remote.run(f"squeue -h -j {ids} -o '%i|%T'", timeout=self.options.submission_timeout_seconds, check=False)
        if not queue.ok and "invalid job id specified" not in queue.stderr.lower():
            raise RemoteError(queue)
        updates = {}
        for line in queue.stdout.splitlines():
            job_id, _, status = line.strip().partition("|")
            if job_id in by_id and status:
                updates[job_id] = PollResult(status.strip().upper())
        missing = set(by_id) - set(updates)
        if not missing:
            return updates
        account = self.remote.run(
            f"sacct -X -n -P -j {shlex.quote(','.join(sorted(missing)))} --format=JobIDRaw,State,ExitCode",
            timeout=self.options.submission_timeout_seconds, check=False,
        )
        if not account.ok:
            raise RemoteError(account)
        rows: dict[str, list[tuple[str, str]]] = {}
        for line in account.stdout.splitlines():
            fields = [field.strip() for field in line.split("|")]
            if len(fields) >= 3 and fields[0] in missing:
                rows.setdefault(fields[0], []).append((fields[1].upper(), fields[2]))
        for job_id, observations in rows.items():
            terminal = terminal_slurm_state(observations)
            if terminal is None:
                continue
            status, exit_code = terminal
            if not status.startswith("COMPLETED") or not exit_code.startswith("0:"):
                # Accounting can temporarily report a nonterminal queue state.
                if status.startswith(("PENDING", "RUNNING", "COMPLETING", "CONFIGURING", "REQUEUED", "SUSPENDED")):
                    updates[job_id] = PollResult(status)
                    continue
                updates[job_id] = PollResult(status, error=f"Slurm job {job_id} ended as {status} ({exit_code})")
                continue
            try:
                self._check_artifacts(by_id[job_id])
            except SimulationError as exc:
                updates[job_id] = PollResult(status, error=str(exc))
                continue
            result = {"job_id": job_id, "slurm_state": status, "exit_code": exit_code,
                      "slurm_accounting": {**self._slurm_accounting(job_id),
                                           "simulated_years": self.experiment_layout().simulated_years}}
            updates[job_id] = PollResult(status, result=result)
        return updates

    def wait(self, submission: Submission, on_state: Callable[[str], None] | None = None) -> dict[str, Any]:
        """Compatibility wrapper; the orchestrator uses nonblocking batch polling."""
        deadline = time.monotonic() + self.options.run_timeout_seconds
        last_state = None
        while time.monotonic() < deadline:
            update = self.poll([submission]).get(submission.job_id)
            if update:
                if on_state and update.state != last_state:
                    on_state(update.state)
                last_state = update.state
                if update.error:
                    raise SimulationError(update.error)
                if update.result is not None:
                    return update.result
            time.sleep(self.options.poll_interval_seconds)
        raise SimulationError(f"Slurm job {submission.job_id} exceeded the configured runtime timeout; allocation was not cancelled")

    def _slurm_accounting(self, job_id: str) -> dict[str, object]:
        try:
            result = self.remote.run(
                slurm_accounting_command(job_id),
                timeout=self.options.submission_timeout_seconds,
                check=False,
            )
        except (OSError, ValueError, TimeoutExpired, RemoteError):
            return {"status": "N/A: Slurm accounting query failed"}
        if not result.ok:
            return {"status": "N/A: Slurm accounting query failed"}
        energy = parse_slurm_energy(result.stdout, job_id)
        if energy is None:
            return {"status": "N/A: Slurm allocation energy unavailable or incomplete", "raw_output": result.stdout}
        return {
            "status": "available",
            "job_id": energy.job_id,
            "elapsed_seconds": energy.elapsed_seconds,
            "energy_joules": energy.energy_joules,
            "source": energy.source,
            "scope": energy.scope,
            "nodes": energy.nodes,
            "raw_output": result.stdout,
        }

    def _check_artifacts(self, submission: Submission) -> None:
        log_root = f"{submission.remote_run_dir}/log/001"
        command = " && ".join([
            f"test -d {shlex.quote(log_root)}",
            f"test -f {shlex.quote(log_root + '/timing.log')}",
            f"test -f {shlex.quote(log_root + '/load_balancing_info.txt')}",
            f"compgen -G {shlex.quote(log_root + '/timeline_*.nc')} >/dev/null",
        ])
        result = self.remote.run(command, timeout=self.options.submission_timeout_seconds, check=False)
        if result.returncode == 255:
            raise RemoteError(result)
        if not result.ok:
            raise SimulationError(f"completed Slurm job {submission.job_id} has incomplete Lucia artifacts")

    def cancel(self, job_id: str) -> None:
        self.remote.run(f"scancel {shlex.quote(job_id)}")
