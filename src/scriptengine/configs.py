from __future__ import annotations

import hashlib
import json
import posixpath
import re
from dataclasses import dataclass
from pathlib import Path, PurePosixPath
from typing import Any

import yaml

from ..config.models import ScriptEngineConfig, WorkflowConfig
from ..packing import Packing
from ..metrics.ear import scheduled_simulated_years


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


@dataclass(frozen=True)
class ExperimentLayout:
    """Resolved run root, start date, and content digest from experiment YAML."""

    run_root: str
    start_date: str
    source_digest: str = ""
    simulated_years: float | None = None


class _ExperimentConfigLoader(yaml.SafeLoader):
    pass


def _construct_tagged(loader, _suffix, node):
    if isinstance(node, yaml.ScalarNode):
        return loader.construct_scalar(node)
    if isinstance(node, yaml.SequenceNode):
        return loader.construct_sequence(node)
    return loader.construct_mapping(node)


_ExperimentConfigLoader.add_multi_constructor("!", _construct_tagged)


def _merge_mapping(target: dict[str, Any], source: dict[str, Any]) -> None:
    for key, value in source.items():
        if isinstance(value, dict) and isinstance(target.get(key), dict):
            _merge_mapping(target[key], value)
        else:
            target[key] = value


def _resolve_static_path(value: Any, source_runtime: str, replacements: dict[str, str]) -> str:
    rendered = str(value)
    for name, replacement in replacements.items():
        rendered = re.sub(r"{{\s*" + re.escape(name) + r"\s*}}", replacement, rendered)
    if "{{" in rendered or "{%" in rendered:
        raise ValueError(f"experiment path cannot be resolved statically: {value}")
    if not rendered.startswith("/"):
        rendered = posixpath.join(source_runtime, rendered)
    return posixpath.normpath(rendered)


def load_experiment_layout(content: str, source_runtime: str) -> ExperimentLayout:
    """Read the authoritative ScriptEngine run root and DTSTART without mutating it."""
    documents = yaml.load(content, Loader=_ExperimentConfigLoader)
    if not isinstance(documents, list):
        documents = [documents]
    context: dict[str, Any] = {}
    for document in documents:
        if isinstance(document, dict) and isinstance(document.get("base.context"), dict):
            _merge_mapping(context, document["base.context"])
    experiment = context.get("experiment")
    if not isinstance(experiment, dict) or "run_dir" not in experiment:
        raise ValueError("experiment config must define base.context.experiment.run_dir")
    scratch = _resolve_static_path(
        context.get("scratch", source_runtime),
        source_runtime,
        {"se.cli.cwd": source_runtime},
    )
    base_dir = _resolve_static_path(
        experiment.get("base_dir", scratch),
        source_runtime,
        {"se.cli.cwd": source_runtime, "scratch": scratch},
    )
    run_root = _resolve_static_path(
        experiment["run_dir"],
        source_runtime,
        {
            "se.cli.cwd": source_runtime,
            "scratch": scratch,
            "experiment.base_dir": base_dir,
        },
    )
    schedule = experiment.get("schedule")
    rrule = schedule.get("all") if isinstance(schedule, dict) else None
    match = re.search(r"DTSTART:(\d{8})", str(rrule))
    if not match:
        raise ValueError("experiment config schedule.all must contain DTSTART:YYYYMMDD")
    years = None
    frequency = re.search(r"FREQ=(YEARLY|MONTHLY|DAILY|HOURLY)", str(rrule))
    interval = re.search(r"INTERVAL=(\d+)", str(rrule))
    if frequency:
        unit = {"YEARLY": "year", "MONTHLY": "month", "DAILY": "day", "HOURLY": "hour"}[frequency.group(1)]
        years = scheduled_simulated_years(match.group(1), int(interval.group(1)) if interval else 1, unit)
    return ExperimentLayout(
        simulated_years=years,
        run_root=run_root,
        start_date=match.group(1),
        source_digest=hashlib.sha256(content.encode()).hexdigest(),
    )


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


def task_run_dir(layout: ExperimentLayout, task_name: str, workflow_id: str) -> str:
    return remote_join(layout.run_root, "autolb", safe_task_name(workflow_id), safe_task_name(task_name))


def task_runtime_dir(contract: ScriptEngineConfig, project_root: str, workflow_id: str, task_name: str) -> str:
    return remote_join(resolve_remote_path(project_root, contract.output_remote), workflow_id, safe_task_name(task_name), "runtime")


def _overlay_payload(
    config: WorkflowConfig,
    contract: ScriptEngineConfig,
    task: ScriptEngineTask,
    project_root: str,
) -> list[dict[str, Any]]:
    task_id = safe_task_name(f"ALB_{task.name}")
    slurm_name = task_id[:120]
    slurm_opts = {
        "account": contract.slurm.account,
        "qos": contract.slurm.qos,
        "time": contract.slurm.wallclock_min,
        "job-name": slurm_name,
        "output": f"{slurm_name}.log",
    }
    if contract.slurm.partition is not None:
        slurm_opts["partition"] = contract.slurm.partition
    if contract.slurm.export is not None:
        slurm_opts["export"] = contract.slurm.export
    if contract.slurm.exclusive:
        slurm_opts["exclusive"] = True
    return [{
        "base.context": {
            "scratch": project_root,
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
                    "omp_num_threads": config.threads_for("oifs"),
                    "omp_stacksize": "64M",
                },
                "slurm": {
                    "sbatch": {
                        "opts": slurm_opts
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
            "scratch": project_root,
            "experiment": {
                "base_dir": project_root,
                "src_dir": remote_join(project_root, "sources"),
                "run_dir": task.run_dir,
            }
        }
    }]
    return yaml.safe_dump(payload, sort_keys=False)


def workflow_digest(config_path: Path, config: WorkflowConfig) -> str:
    digest = hashlib.sha256()
    digest.update(config_path.read_bytes())
    resolved = config.model_dump(mode="json")
    if config.balancing.refinement == "fit":
        # Preserve compatibility with states created before this optional policy.
        resolved["balancing"].pop("refinement")
    digest.update(json.dumps(resolved, sort_keys=True).encode())
    return digest.hexdigest()
