"""Small bridges used by the reference integrations."""
from __future__ import annotations

from collections.abc import Mapping
from pathlib import Path

from .contract import (
    IntegrationContext,
    IntegrationError,
    PackedAllocation,
    RunRequest,
    RunResult,
    read_metric_table,
)


def require_config(context: IntegrationContext):
    if context.config is None:
        raise IntegrationError(f"{context.config_path} did not provide an AutoLB configuration")
    return context.config


def _value(source: object, name: str, default: object = None) -> object:
    if isinstance(source, Mapping):
        return source.get(name, default)
    return getattr(source, name, default)


def packed_from_layout(
    layout: object,
    config: object,
    payload: Mapping[str, object],
) -> PackedAllocation:
    """Convert either the shared EC-Earth Packing or raw allocation mapping."""

    raw_ranks = dict(_value(layout, "ranks", {}) or {})
    fixed = dict(_value(layout, "fixed_processes", {}) or {})
    ranks = {str(name): int(value) for name, value in {**fixed, **raw_ranks}.items()}
    cores = {str(name): int(value) for name, value in dict(_value(layout, "cores", {}) or {}).items()}
    threads_for = getattr(config, "threads_for", lambda _name: 1)
    threads = {name: int(threads_for(name)) for name in ranks}
    for name, value in ranks.items():
        cores.setdefault(name, value * threads[name])
    nodes = int(_value(layout, "nodes"))
    allocated = int(_value(layout, "allocated_cores"))
    idle = int(_value(layout, "idle_cores"))
    return PackedAllocation(
        nodes=nodes,
        ranks=ranks,
        threads=threads,
        cores=cores,
        allocated_cores=allocated,
        idle_cores=idle,
        payload=dict(payload),
    )


def delegated_result(request: RunRequest, entrypoint: str) -> RunResult:
    """Represent work owned by an external scheduler without pretending it ran."""

    return RunResult(
        task_id=request.task_id,
        status="delegated",
        allocation=request.allocation,
        artifacts={"entrypoint": entrypoint},
        details={
            "phase": request.phase,
            "iteration": request.iteration,
            "member": request.member,
            "message": "the integration's workflow manager owns execution",
        },
    )


def collect_result(context: IntegrationContext, result: RunResult):
    if result.status not in {"completed", "delegated"}:
        raise IntegrationError(
            f"cannot collect metrics from {result.status} run {result.task_id}"
        )
    metric_path = result.artifacts.get("metrics")
    if not metric_path:
        raise IntegrationError(
            f"run {result.task_id} has no 'metrics' artifact; collect must receive completed pair output"
        )
    config = require_config(context)
    expected = getattr(getattr(config, "components", None), "balanced", ())
    return read_metric_table(Path(metric_path), expected)
