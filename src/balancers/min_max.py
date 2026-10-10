"""Two-component coupling-wait balancing without performance fits."""
from collections import defaultdict
from math import ceil, lcm
from pathlib import Path
from statistics import fmean

import yaml

from .function_fit import (
    build_packing, component_cost, measured_objective, measured_rank_layouts,
    minimum_packing, rank_distance, sample_key, PackingError,
)
from ..allocation import raw_allocation


def select_candidates(config, rows, case, infeasible=None):
    """Transfer cores from the highest-CPL component to the lowest; halve on retry."""
    components = config.components.balanced
    if len(components) != 2:
        raise ValueError("min_max requires exactly two balanced components")
    grouped = defaultdict(list)
    for row in rows:
        if row["component_name"] in [*components, "coupled"]:
            grouped[(*sample_key(row)[:3], row["component_name"])].append(row)
    samples = {}
    for (*identity, component), chunks in grouped.items():
        if len({row["nproc"] for row in chunks}) != 1:
            raise ValueError("min_max requires constant component ranks across chunks")
        average = dict(chunks[0])
        for metric in ("sypd", "chsy", "cpl_cost"):
            average[metric] = str(fmean(float(row[metric]) for row in chunks))
        samples.setdefault(tuple(identity), {})[component] = average
    for sample in samples.values():
        for row in sample.values():
            row["chunk"] = sample["coupled"]["chunk"]
    latest = max((identity[0] == "balancing", int(identity[1])) for identity in samples)
    anchors = [sample for identity, sample in samples.items()
               if (identity[0] == "balancing", int(identity[1])) == latest]
    coupled = [sample["coupled"] for sample in anchors]
    scores = measured_objective(config, coupled, [row for sample in anchors for row in sample.values()])
    anchors.sort(key=lambda sample: (-scores[sample_key(sample["coupled"])],
                                    -float(sample["coupled"]["sypd"]), sample_key(sample["coupled"])))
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
        step = max(1, config.platform.cores_per_node // quantum)
        while step:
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
            if len(selected) == config.balancing.members:
                return selected
    return selected
