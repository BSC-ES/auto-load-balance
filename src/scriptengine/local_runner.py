"""Local ScriptEngine execution with durable, non-replayable submissions."""
import os
import shutil
import subprocess
from pathlib import Path

from .configs import task_runtime_dir
from .remote import RemoteError, RemoteResult
from .runner import PollResult, ScriptEngineRunner, SimulationError, Submission


class LocalExecutor:
    def run(self, command, timeout=None, check=True, input=None):
        process = subprocess.run(["bash", "-c", command], input=input, text=True,
                                 capture_output=True, timeout=timeout)
        result = RemoteResult(command, process.returncode, process.stdout, process.stderr)
        if check and not result.ok:
            raise RemoteError(result)
        return result

    def download(self, source, destination, timeout=None):
        shutil.copytree(Path(source), destination, dirs_exist_ok=True)


class LocalScriptEngineRunner(ScriptEngineRunner):
    def __init__(self, workflow_root, config, contract, options=None):
        super().__init__(workflow_root, config, contract, LocalExecutor(), options)
        self._processes = {}

    def prepare_task(self, workflow_id, task, input_dir):
        runtime = Path(task_runtime_dir(self.contract, self.project_root, workflow_id, task.name))
        outputs = {Path(self._root(self.contract.output_remote)).resolve(),
                   Path(self.experiment_layout().run_root).resolve()}

        def ignore_outputs(directory, names):
            return [name for name in names if (Path(directory) / name).resolve() in outputs]

        shutil.copytree(self._root(self.contract.runtime_dir), runtime,
                        dirs_exist_ok=True, ignore=ignore_outputs)
        for path, target in zip(self._input_paths(task, input_dir),
                                ("user", "reset", "allocation")):
            shutil.copyfile(path, runtime / f"autolb-{target}.yml")
        return str(runtime), task.run_dir

    def _local_command(self, task, runtime):
        return [str(Path(self.contract.conda_prefix) / "bin/se"), "--loglevel", "debug", "autolb-user.yml",
                self._root(self.contract.platform_file), self._root(self.contract.experiment_config),
                "autolb-reset.yml", "autolb-allocation.yml", "scriptlib/main.yml"]

    def submit_prepared(self, task, remote_runtime):
        runtime = Path(remote_runtime)
        # Reserve the launch before spawning it. An interruption in this window
        # is ambiguous, not permission to launch the same simulation twice.
        try:
            (runtime / ".autolb-local-started").touch(exist_ok=False)
        except FileExistsError as exc:
            raise SimulationError(f"local launch already reserved: {runtime}") from exc
        command = self._local_command(task, runtime)
        bindir = Path(command[0]).parent
        env = dict(os.environ, PATH=f"{bindir}:{os.environ.get('PATH', '')}")
        worker = '"$@"; rc=$?; printf "%s\\n" "$rc" > .autolb-local-exit.tmp && mv .autolb-local-exit.tmp .autolb-local-exit'
        with (runtime / self.log_name).open("w") as log:
            process = subprocess.Popen(["bash", "-c", worker, "autolb", *command], cwd=runtime,
                                       env=env, stdin=subprocess.DEVNULL, stdout=log,
                                       stderr=subprocess.STDOUT, start_new_session=True)
        self._processes[remote_runtime] = process
        return Submission(str(runtime), remote_runtime, task.run_dir, task.name)

    def recover(self, task, remote_runtime, known_job_id=None):
        if (Path(remote_runtime) / ".autolb-local-started").is_file():
            return Submission(remote_runtime, remote_runtime, task.run_dir, task.name)
        return None

    def poll(self, submissions):
        results = {}
        for submission in submissions:
            runtime = submission.remote_runtime
            process = self._processes.get(runtime)
            if process is not None and process.poll() is not None:
                self._processes.pop(runtime)
            receipt = Path(runtime) / ".autolb-local-exit"
            if not receipt.is_file():
                results[submission.job_id] = PollResult("RUNNING")
                continue
            code = receipt.read_text(encoding="utf8").strip()
            if code != "0":
                results[submission.job_id] = PollResult("FAILED", error=f"local {self.execution_name} exit {code}; see {runtime}/{self.log_name}")
                continue
            try:
                self._check_artifacts(submission)
            except SimulationError as exc:
                results[submission.job_id] = PollResult("FAILED", error=str(exc))
            else:
                results[submission.job_id] = PollResult("COMPLETED", result={"job_id": submission.job_id})
        return results
