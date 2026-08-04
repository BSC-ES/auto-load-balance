from __future__ import annotations

from pathlib import Path

import yaml


def raw_allocation(config, nodes: int, ranks: dict[str, int]) -> dict[str, object]:
    """Describe a whole-node raw-MPI allocation without ScriptEngine groups."""
    fixed = {name: int(value) for name, value in config.fixed_processes.items()}
    balanced = {name: int(value) for name, value in ranks.items()}
    cores = {**balanced, **fixed}
    allocated = nodes * config.platform.cores_per_node
    used = sum(cores.values())
    if used > allocated:
        raise ValueError(f"raw MPI allocation exceeds {nodes} nodes: {cores}")
    return {
        "nodes": nodes,
        "groups": [],
        "ranks": balanced,
        "fixed_processes": fixed,
        "cores": cores,
        "idle_cores": allocated - used,
        "processors": used,
        "allocated_cores": allocated,
    }


def write_raw_allocation(path: Path, allocation: dict[str, object]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(yaml.safe_dump(allocation, sort_keys=False), encoding="utf8")
