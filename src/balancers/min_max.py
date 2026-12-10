"""Two-component coupling-wait balancing without performance fits."""
from math import ceil, lcm
from pathlib import Path

import yaml

from .function_fit import (
    build_packing, component_cost, measured_rank_layouts,
    minimum_packing, rank_distance, PackingError,
)
from ..allocation import raw_allocation
from ..metrics.dataset import simulation_samples


def previous_steps(directory, iteration):
    """Read the accepted core step by member from a persisted candidate batch."""
    path = directory / f"candidates_{iteration - 1}.yml"
    if not path.is_file():
        return {}
    batch = yaml.safe_load(path.read_text(encoding="utf8"))
    return {str(item["member"]): int(item["balance_step"]) for item in batch["candidates"]
            if item.get("strategy") == "min_max" and item.get("balance_step") is not None}


def select_candidates(config, rows, case, infeasible=None, steps=None):
    """Propose at most one fixed-size transfer per measured branch."""
    components = config.components.balanced
    if len(components) != 2:
        raise ValueError("min_max requires exactly two balanced components")
    samples = simulation_samples(row for row in rows if row["component_name"] in [*components, "coupled"])
    latest = max((identity[0] == "balancing", int(identity[1])) for identity in samples)
    anchors = [sample for identity, sample in samples.items()
               if (identity[0] == "balancing", int(identity[1])) == latest]
    anchors.sort(key=lambda sample: int(sample["coupled"]["member"]))
    costs = {name: component_cost(config, name, case) for name in components}
    quantum = lcm(*(costs[name] * (2 if name == "oifs" else 1) for name in components))
    historical = measured_rank_layouts(rows, components)
    distance = max(config.balancing.minimum_candidate_rank_distance, 1e-12)
    selected = []
    for sample in anchors:
        donor, receiver = sorted(components, key=lambda name: float(sample[name]["cpl_cost"]), reverse=True)
        if float(sample[donor]["cpl_cost"]) == float(sample[receiver]["cpl_cost"]):
            continue
        ranks = {name: int(sample[name]["nproc"]) for name in components}
        if "oifs" in ranks and ranks["oifs"] % 2:
            continue
        source = sample[receiver]
        nodes = None
        if source.get("packing"):
            try:
                nodes = int(yaml.safe_load(Path(source["packing"]).read_text())["nodes"])
            except (OSError, KeyError, TypeError, ValueError, yaml.YAMLError):
                pass
        if nodes is None:
            if case == "ece3-as3":
                nodes = max(config.scalability.min_nodes,
                            ceil((sum(ranks.values()) + sum(config.fixed_processes.values()))
                                 / config.platform.cores_per_node))
            else:
                nodes = minimum_packing(config, ranks, case).nodes
        if not config.scalability.min_nodes <= nodes <= config.scalability.max_nodes:
            continue
        capacity = config.platform.cores_per_node
        previous = (steps or {}).get(str(source["member"]), capacity // 2)
        step = previous // quantum
        minimum = max(1, ceil(capacity / (8 * quantum)))
        while step >= minimum:
            transfer = step * quantum
            trial = {**ranks, donor: ranks[donor] - transfer // costs[donor],
                     receiver: ranks[receiver] + transfer // costs[receiver]}
            step //= 2
            if min(trial.values()) < 1:
                continue
            key = (nodes, *(trial[name] for name in components))
            if key in (infeasible or set()) or any(
                rank_distance(trial, old, components) < distance for old in [*historical, *selected]
            ):
                continue
            try:
                if case == "ece3-as3":
                    raw_allocation(config, nodes, trial)
                else:
                    build_packing(config, nodes, trial)
            except (PackingError, ValueError):
                continue
            selected.append({
                **trial, "nodes": nodes, "strategy": "min_max", "balance_step": transfer,
                "refinement_source": {name: source[name] for name in ("phase", "iteration", "member")},
                "predicted_score": None, "predicted_balance_ratio": None, "balance_target_met": None,
            })
            break
        if len(selected) == config.balancing.members:
            break
    return selected
