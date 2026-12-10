from __future__ import annotations

import csv
import hashlib
import json
import shlex
import subprocess
from contextlib import nullcontext
from pathlib import Path
from typing import Any

from ..cli.collect_metrics_autosubmit import validate_table
from ..metrics.dataset import append_table, canonical_component, lucia_component_name
from ..metrics.validation import validate_metric_rows
from ..metrics.edp import edp_metadata, slurm_energy_from_mapping
from ..config.models import WorkflowConfig
from ..resources import lucia_command
from .configs import ScriptEngineTask
from .options import ScriptEngineOptions
from .remote import RemoteExecutor


class PostProcessingError(RuntimeError):
    pass


class LuciaProcessor:
    def __init__(
        self,
        workflow_root: Path,
        config: WorkflowConfig,
        remote: RemoteExecutor,
        config_path: Path,
        options: ScriptEngineOptions | None = None,
        dataset_lock: Any = None,
        artifact_root: Path | None = None,
    ):
        self.workflow_root = workflow_root
        self.config = config
        self.remote = remote
        self.config_path = config_path
        self.options = options or ScriptEngineOptions()
        self.dataset_lock = dataset_lock
        self.artifact_root = artifact_root or workflow_root / "out" / "scriptengine" / "artifacts"
        try:
            self.lucia = lucia_command(self.options.lucia_script, workflow_root)
        except FileNotFoundError as exc:
            raise PostProcessingError(str(exc)) from exc

    def _chunks(self, task: ScriptEngineTask) -> list[int]:
        remote_root = f"{task.run_dir}/log"
        result = self.remote.run(
            f"find {shlex.quote(remote_root)} -mindepth 1 -maxdepth 1 -type d -printf '%f\\n'",
            check=False,
        )
        if not result.ok:
            raise PostProcessingError(f"cannot list ScriptEngine logs: {remote_root}")
        chunks = sorted({int(name) for name in result.stdout.splitlines() if name.isdigit()})
        if not chunks:
            raise PostProcessingError(f"Lucia timeline directories are missing: {remote_root}")
        return chunks

    def _lucia_command(self, log_dir: Path) -> list[str]:
        command = [
            *self.lucia,
            "--data_path",
            str(log_dir),
            "average",
            *(str(value) for value in self.options.lucia_average),
            "--components_to_ignore",
            "RNFMAP",
            "--toy_model",
            "false",
        ]
        if self.config.component_nthreads:
            command.extend([
                "--component-nthreads",
                *(f"{lucia_component_name(component)}={threads}"
                  for component, threads in self.config.component_nthreads.items()),
            ])
        return command

    def process(
        self,
        task: ScriptEngineTask,
        packing_path: Path,
        dataset_path: Path,
        slurm_accounting: dict[str, object] | None = None,
    ) -> dict[str, Any]:
        task_root = self.artifact_root / task.name
        task_root.mkdir(parents=True, exist_ok=True)
        tables: list[Path] = []
        rows_count = 0
        chunks = self._chunks(task)
        for chunk in chunks:
            log_dir = task_root / f"log_{chunk:03d}"
            log_dir.mkdir(parents=True, exist_ok=True)
            remote_log = f"{task.run_dir}/log/{chunk:03d}"
            if not any(log_dir.glob("timeline_*.nc")):
                self.remote.download(remote_log + "/.", log_dir)
            if not any(log_dir.glob("timeline_*.nc")):
                raise PostProcessingError(f"Lucia timeline files are missing: {remote_log}")
            command = self._lucia_command(log_dir)
            result = subprocess.run(command, cwd=log_dir, text=True, capture_output=True, check=False)
            (log_dir / "lucia_logs.out").write_text(result.stdout + result.stderr, encoding="utf8")
            if result.returncode:
                raise PostProcessingError(f"Lucia failed for {task.name} chunk {chunk}: {result.stderr.strip()}")
            table = log_dir / "lucia_lite_results" / "table.csv"
            self._validate_complete(table, packing_path)
            validate_table(table, packing_path, self.config_path, self.config._case or "ece4-scriptengine")
            with table.open(newline="", encoding="utf8") as stream:
                coupled = next(
                    (row for row in csv.DictReader(stream)
                     if canonical_component(row.get("component_name", "")) == "coupled"),
                    None,
                )
            provenance_path = log_dir / "autolb-provenance.json"
            provenance_metadata = {}
            if provenance_path.is_file():
                payload = provenance_path.read_bytes()
                try:
                    provenance = json.loads(payload)
                except (ValueError, UnicodeError) as exc:
                    raise PostProcessingError(f"invalid provenance: {provenance_path}") from exc
                if (not isinstance(provenance, dict) or provenance.get("source") != "synthetic"
                        or not isinstance(provenance.get("scenario_sha256"), str)
                        or not provenance["scenario_sha256"].strip()):
                    raise PostProcessingError(f"invalid synthetic provenance: {provenance_path}")
                provenance_metadata = {
                    "measurement_source": "synthetic",
                    "measurement_model": provenance.get("model", ""),
                    "measurement_scenario": provenance["scenario_sha256"],
                    "provenance_path": str(provenance_path),
                    "provenance_sha256": hashlib.sha256(payload).hexdigest(),
                }
                coupled_metadata = edp_metadata(None, None, "synthetic measurements")
            elif self.config._case == "toy-model":
                raise PostProcessingError(f"missing synthetic provenance: {provenance_path}")
            elif len(chunks) != 1:
                coupled_metadata = edp_metadata(None, None, "one Slurm job spans multiple Lucia chunks")
            elif (slurm_accounting or {}).get("nodes") not in (None, task.nodes):
                coupled_metadata = edp_metadata(None, None, "EAR node coverage does not match allocation")
            else:
                status = str((slurm_accounting or {}).get("status", "energy unavailable"))
                reason = status.removeprefix("N/A: ")
                coupled_metadata = edp_metadata(
                    coupled.get("sypd") if coupled else None,
                    slurm_energy_from_mapping(slurm_accounting),
                    reason,
                    simulated_years=(slurm_accounting or {}).get("simulated_years"),
                )
            with self.dataset_lock or nullcontext():
                rows_count += append_table(table, dataset_path, {
                    "phase": task.phase,
                    "iteration": task.iteration,
                    "member": task.member,
                    "chunk": chunk,
                    "packing": str(packing_path),
                    **provenance_metadata,
                }, coupled_metadata=coupled_metadata)
            tables.append(table)
        return {"tables": [str(path) for path in tables], "rows": rows_count}

    def _validate_complete(self, table: Path, packing_path: Path) -> None:
        if not table.is_file():
            raise PostProcessingError(f"Lucia table does not exist: {table}")
        with table.open(newline="", encoding="utf8") as stream:
            rows = list(csv.DictReader(stream))
        try:
            validate_metric_rows(rows, self.config.components.balanced, unique_components=True)
        except ValueError as exc:
            raise PostProcessingError(f"invalid Lucia table {table}: {exc}") from exc
