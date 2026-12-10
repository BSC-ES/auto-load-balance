"""Standalone synthetic model on the shared direct workflow."""
import hashlib
import json
import shlex

from .configs import ExperimentLayout, task_runtime_dir
from .local_runner import LocalScriptEngineRunner
from .runner import PreflightError, PreflightResult, ScriptEngineRunner


class ToyModelRunner(ScriptEngineRunner):
    execution_name = "Toy Model"
    log_name = "autolb-toy-model.log"

    def experiment_layout(self):
        if self._experiment_layout is None:
            files = [self._root(f"autolb_toy_model/{name}") for name in ("run.py", "timeline.py")]
            files.extend(self._root(path) for path in self.contract.curves.values())
            result = self.remote.run(shlex.join(["sha256sum", "--", *files]), check=False)
            if not result.ok:
                raise PreflightError(result.stderr.strip() or "missing Toy Model inputs")
            digest = hashlib.sha256(result.stdout.encode()).hexdigest()
            self._experiment_layout = ExperimentLayout(self._root(self.contract.output_remote), "20000101", digest)
        return self._experiment_layout

    def preflight(self):
        layout = self.experiment_layout()
        result = self.remote.run(" && ".join([
            shlex.join([self.contract.python, "-c", "import numpy, scipy, xarray"]),
            shlex.join(["mkdir", "-p", "--", layout.run_root]),
            shlex.join(["test", "-w", layout.run_root]),
            *(["command -v sbatch && command -v sacct"] if self.contract.remote_host else []),
        ]), check=False)
        if not result.ok:
            raise PreflightError(result.stderr.strip() or "Toy Model preflight failed")
        return PreflightResult(self.project_root, layout.run_root, layout.start_date, layout.source_digest, ())

    def prepare_task(self, workflow_id, task, input_dir):
        runtime = task_runtime_dir(self.contract, self.project_root, workflow_id, task.name)
        distribution = {
            "nodes": task.nodes,
            "ranks": task.packing.ranks,
            "groups": task.packing.groups,
            "threads": {name: self.config.threads_for(name) for name in self.config.components.balanced},
        }
        input_dir.mkdir(parents=True, exist_ok=True)
        payload = json.dumps(distribution, indent=2) + "\n"
        (input_dir / "distribution.json").write_text(payload, encoding="utf8")
        self.remote.run(f"mkdir -p {shlex.quote(runtime)} && "
                        f"cat > {shlex.quote(runtime + '/distribution.json')}", input=payload)
        return runtime, task.run_dir

    def _local_command(self, task, runtime):
        return [self.contract.python, self._root("autolb_toy_model/run.py"),
                f"{runtime}/distribution.json", task.run_dir,
                *(f"{name}={self._root(path)}" for name, path in self.contract.curves.items())]

    def _job_token(self, task, runtime):
        return "ALB_TOY_" + hashlib.sha256(runtime.encode()).hexdigest()[:20]

    def _submission_command(self, task, remote_runtime):
        slurm = self.contract.slurm
        token = self._job_token(task, remote_runtime)
        receipt = shlex.quote(f"{remote_runtime}/.autolb-submission")
        submit = ["sbatch", "--parsable", "--nodes=1", "--ntasks=1", "--cpus-per-task=1",
                  f"--job-name={token}", f"--account={slurm.account}", f"--qos={slurm.qos}",
                  f"--time={slurm.wallclock_min}", f"--output={remote_runtime}/{self.log_name}"]
        if slurm.partition:
            submit.append(f"--partition={slurm.partition}")
        if slurm.export:
            submit.append(f"--export={slurm.export}")
        if slurm.exclusive:
            submit.append("--exclusive")
        submit.extend(["--wrap", "exec " + shlex.join(self._local_command(task, remote_runtime))])
        return (f"set -eu; result=$({shlex.join(submit)}); job_id=${{result%%;*}}; "
                f"printf 'JOB_ID=%s\\n' \"$job_id\" > {receipt}.tmp; mv {receipt}.tmp {receipt}; "
                "printf 'JOB_ID=%s\\n' \"$job_id\"")

    def _slurm_accounting(self, job_id):
        return {"status": "N/A: synthetic measurements"}


class LocalToyModelRunner(ToyModelRunner, LocalScriptEngineRunner):
    pass
