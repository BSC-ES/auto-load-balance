from __future__ import annotations

import base64
import hashlib
import json
import shlex
from dataclasses import dataclass
from pathlib import Path, PurePosixPath
from typing import Any

import yaml

from ..config.models import ScriptEngineConfig, WorkflowConfig
from ..packing import Packing


@dataclass(frozen=True)
class ScriptEngineTask:
    name: str
    phase: str
    iteration: int
    member: int
    nodes: int
    packing: Packing
    run_dir: str
    remote_runtime: str


def remote_join(*parts: str) -> str:
    values = [part for part in parts if part]
    if not values:
        return "."
    absolute = values[0].startswith("/")
    path = PurePosixPath(*values)
    rendered = str(path)
    return rendered if absolute else rendered.lstrip("/")


def resolve_remote_path(project_root: str, value: str) -> str:
    path = PurePosixPath(value)
    return str(path) if path.is_absolute() else remote_join(project_root, value)


def safe_task_name(name: str) -> str:
    return "".join(char if char.isalnum() or char in "-_" else "_" for char in name)


def task_run_dir(contract: ScriptEngineConfig, project_root: str, task_name: str, workflow_id: str | None = None) -> str:
    parts = [resolve_remote_path(project_root, contract.run_root)]
    if workflow_id:
        parts.append(safe_task_name(workflow_id))
    parts.append(safe_task_name(task_name))
    return remote_join(*parts)


def task_runtime_dir(contract: ScriptEngineConfig, project_root: str, workflow_id: str, task_name: str) -> str:
    return remote_join(resolve_remote_path(project_root, contract.remote_work_root), workflow_id, safe_task_name(task_name), "runtime")


def _overlay_payload(
    config: WorkflowConfig,
    contract: ScriptEngineConfig,
    task: ScriptEngineTask,
    project_root: str,
) -> list[dict[str, Any]]:
    task_id = safe_task_name(f"ALB_{task.name}")
    slurm_name = task_id[:120]
    return [{
        "base.context": {
            "experiment": {
                "id": task_id,
                "base_dir": project_root,
                "src_dir": remote_join(project_root, "sources"),
                "run_dir": task.run_dir,
                "schedule": {"nlegs": 1},
            },
            "model_config": {
                "oasis": {"debug_mode": 0, "load_balancing": 1},
            },
            "job": {
                "launch": {"method": "slurm-wrapper-taskset"},
                "resubmit": False,
                "groups": task.packing.groups,
                "oifs": {
                    "omp_num_threads": config.configuration.oifs.omp_num_threads,
                    "omp_stacksize": "64M",
                },
                "slurm": {
                    "sbatch": {
                        "opts": {
                            "account": contract.slurm.account,
                            "qos": contract.slurm.qos,
                            "time": contract.slurm.wallclock,
                            "job-name": slurm_name,
                            "output": f"{slurm_name}.log",
                        }
                    }
                },
            },
        }
    }]


def render_overlay(config: WorkflowConfig, contract: ScriptEngineConfig, task: ScriptEngineTask, project_root: str) -> str:
    return yaml.safe_dump(_overlay_payload(config, contract, task, project_root), sort_keys=False)


def render_reset_overlay() -> str:
    """Reset list-valued defaults before applying AutoLB's packing.

    ScriptEngine uses deepmerge's list-append strategy. The authoritative
    experiment config contains example groups, so a mapping type change clears
    that list before the allocation overlay supplies the candidate groups.
    """
    return yaml.safe_dump([{"base.context": {"job": {"groups": {}}}}], sort_keys=False)


def render_user_overlay(task: ScriptEngineTask, project_root: str) -> str:
    payload = [{
        "base.context": {
            "experiment": {
                "base_dir": project_root,
                "src_dir": remote_join(project_root, "sources"),
                "run_dir": task.run_dir,
            }
        }
    }]
    return yaml.safe_dump(payload, sort_keys=False)


def executable_override(config: WorkflowConfig, contract: ScriptEngineConfig) -> str:
    blocks: list[str] = []
    for component, path in contract.executables.items():
        blocks.append(yaml.safe_dump([{
            "base.context": {"job": {component: {"exe": resolve_remote_path(contract.project_root, path)}}}
        }], sort_keys=False).strip())
    return "\n\n".join(blocks) + "\n"


def encoded_text(text: str) -> str:
    return base64.b64encode(text.encode()).decode()


def workflow_digest(config_path: Path, config: WorkflowConfig) -> str:
    digest = hashlib.sha256()
    digest.update(config_path.read_bytes())
    digest.update(json.dumps(config.model_dump(mode="json"), sort_keys=True).encode())
    return digest.hexdigest()


def shell_write_command(content: str, remote_path: str, append: bool = False) -> str:
    mode = ">>" if append else ">"
    encoded = encoded_text(content)
    return f"printf %s {shlex.quote(encoded)} | base64 -d {mode} {shlex.quote(remote_path)}"
