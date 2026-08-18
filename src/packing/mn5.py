from __future__ import annotations

from collections import Counter
from dataclasses import dataclass
from pathlib import Path

import yaml

from ..config.models import WorkflowConfig


class PackingError(ValueError):
    """The requested allocation cannot be represented on the configured platform."""



def _packing_rules(config: WorkflowConfig):
    if config.configuration is None or config.packing_rules is None:
        raise PackingError("ScriptEngine packing requires configuration and packing_rules")
    return config.packing_rules


def _component_cost(config: WorkflowConfig, component: str) -> int:
    if component != "oifs":
        return 1
    if config.configuration is None:
        raise PackingError("ScriptEngine packing requires configuration.oifs")
    return config.configuration.oifs.omp_num_threads


@dataclass(frozen=True)
class Packing:
    nodes: int
    groups: list[dict[str, int]]
    ranks: dict[str, int]
    cores: dict[str, int]
    idle_cores: int

    @property
    def processors(self) -> int:
        return sum(self.cores.values())

    @property
    def allocated_cores(self) -> int:
        return self.processors + self.idle_cores

    def as_dict(self) -> dict[str, object]:
        return {
            "nodes": self.nodes,
            "groups": self.groups,
            "ranks": self.ranks,
            "cores": self.cores,
            "idle_cores": self.idle_cores,
            "processors": self.processors,
            "allocated_cores": self.allocated_cores,
        }


def write_packing(path: Path, packing: Packing) -> None:
    """Write a taskset packing with compact, readable node groups."""
    data = packing.as_dict()
    lines = [f"nodes: {data['nodes']}", "groups:"]
    for group in data["groups"]:
        rendered = yaml.safe_dump(group, default_flow_style=True, sort_keys=False, width=10000).strip()
        lines.append(f"  - {rendered}")
    for key in ("ranks", "cores", "idle_cores", "processors", "allocated_cores"):
        lines.append(yaml.safe_dump({key: data[key]}, sort_keys=False).strip())
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(lines) + "\n", encoding="utf8")

def scalability_node_counts(min_nodes: int, max_nodes: int, members: int) -> list[int]:
    if members == 1:
        return [min_nodes]
    span = max_nodes - min_nodes
    counts = [min_nodes + round(index * span / (members - 1)) for index in range(members)]
    if len(set(counts)) != members:
        raise PackingError("scalability members do not produce distinct node counts")
    return counts


def _component_cores(config: WorkflowConfig, component: str, ranks: int) -> int:
    return ranks * _component_cost(config, component)


def _fixed_nodes(config: WorkflowConfig, nodes: int) -> tuple[list[dict[str, int]], list[int]]:
    rules = _packing_rules(config)
    per_node = rules.per_node
    layouts = [{component: count for component, count in per_node.items() if component != "idle" and count}
               for _ in range(nodes)]
    used = [sum(_component_cores(config, component, ranks) for component, ranks in layout.items())
            + per_node.get("idle", 0) for layout in layouts]
    capacities = [config.platform.cores_per_node - value for value in used]
    if min(capacities) < 0:
        raise PackingError("per-node fixed components and reserved cores exceed cores_per_node")

    for component, count in rules.once.items():
        remaining = count
        cost = _component_cost(config, component)
        for index in range(nodes):
            fit = min(remaining, capacities[index] // cost)
            if fit:
                layouts[index][component] = layouts[index].get(component, 0) + fit
                capacities[index] -= fit * cost
                remaining -= fit
            if not remaining:
                break
        if remaining:
            raise PackingError(f"cannot pack fixed component {component}={count}")
    return layouts, capacities


def _initial_balanced_cores(config: WorkflowConfig, capacities: list[int]) -> dict[str, int]:
    available = sum(capacities)
    balanced = config.components.balanced
    if available < len(balanced):
        raise PackingError("insufficient available cores for balanced components")
    if "oifs" not in balanced:
        quotient, remainder = divmod(available, len(balanced))
        return {component: quotient + (index < remainder) for index, component in enumerate(balanced)}

    threads = _component_cost(config, "oifs")
    if balanced == ["oifs"]:
        oifs_cores = sum((capacity // threads) * threads for capacity in capacities)
        if oifs_cores == 0:
            raise PackingError("insufficient cores for one threaded OIFS rank")
        return {"oifs": oifs_cores}
    oifs_cores = (available // len(balanced) // threads) * threads
    if oifs_cores == 0:
        raise PackingError("insufficient cores for one threaded OIFS rank")
    remaining = available - oifs_cores
    others = [component for component in balanced if component != "oifs"]
    quotient, remainder = divmod(remaining, len(others))
    result = {"oifs": oifs_cores}
    result.update({component: quotient + (index < remainder) for index, component in enumerate(others)})
    return result


def _normalise_balanced_ranks(config: WorkflowConfig, capacities: list[int], ranks: dict[str, int] | None) -> dict[str, int]:
    if ranks is None:
        cores = _initial_balanced_cores(config, capacities)
        return {component: cores[component] // _component_cost(config, component)
                for component in config.components.balanced}
    unknown = set(ranks) - set(config.components.balanced)
    if unknown:
        raise PackingError(f"only balanced components may be allocated: {sorted(unknown)}")
    result = {component: int(ranks.get(component, 0)) for component in config.components.balanced}
    if any(value <= 0 for value in result.values()):
        raise PackingError("every balanced component requires at least one rank")
    required = sum(_component_cores(config, component, value) for component, value in result.items())
    if required > sum(capacities):
        raise PackingError("balanced allocation exceeds available cores")
    return result


def _place_balanced(config: WorkflowConfig, layouts: list[dict[str, int]], capacities: list[int], ranks: dict[str, int]) -> None:
    """Place every balanced component on every node with the closest feasible share."""
    order = list(config.components.balanced)
    nodes = len(layouts)
    missing = [component for component in order if ranks[component] < nodes]
    if missing:
        raise PackingError(f"every node requires one rank of each balanced component: {missing}")

    for position, component in enumerate(order):
        cost = _component_cost(config, component)
        reserve = sum(
            _component_cost(config, future)
            for future in order[position + 1:]
        )
        available = capacities.copy()

        # Seed every node, then distribute by the smallest component-core density.
        for index in range(nodes):
            if capacities[index] < cost + reserve:
                raise PackingError(f"cannot place {component} on every node")
            layouts[index][component] = layouts[index].get(component, 0) + 1
            capacities[index] -= cost

        pending = ranks[component] - nodes
        while pending:
            candidates = [
                index for index in range(nodes)
                if capacities[index] >= cost + reserve
            ]
            if not candidates:
                raise PackingError(f"cannot distribute balanced component {component}")
            index = min(
                candidates,
                key=lambda item: (
                    layouts[item][component] * cost / available[item],
                    -available[item],
                    item,
                ),
            )
            layouts[index][component] += 1
            capacities[index] -= cost
            pending -= 1


def _groups(layouts: list[dict[str, int]]) -> list[dict[str, int]]:
    groups: list[dict[str, int]] = []
    for layout, count in Counter(tuple(sorted(item.items())) for item in layouts).items():
        group = {"nodes": count}
        group.update(dict(layout))
        groups.append(group)
    return groups


def build_packing(config: WorkflowConfig, nodes: int, balanced_ranks: dict[str, int] | None = None) -> Packing:
    if nodes <= 0:
        raise PackingError("nodes must be positive")
    _packing_rules(config)
    layouts, capacities = _fixed_nodes(config, nodes)
    ranks = _normalise_balanced_ranks(config, capacities, balanced_ranks)
    _place_balanced(config, layouts, capacities, ranks)

    all_ranks: dict[str, int] = {}
    for layout in layouts:
        for component, count in layout.items():
            all_ranks[component] = all_ranks.get(component, 0) + count
    cores = {component: _component_cores(config, component, count) for component, count in all_ranks.items()}
    idle = sum(capacities) + nodes * _packing_rules(config).per_node.get("idle", 0)
    packing = Packing(nodes=nodes, groups=_groups(layouts), ranks=all_ranks, cores=cores, idle_cores=idle)
    expected = nodes * config.platform.cores_per_node
    if packing.allocated_cores != expected:
        raise PackingError("packing does not account for every allocated core")
    return packing
