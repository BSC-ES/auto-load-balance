"""Generate valid measured-data-driven AutoLB candidates for one Autosubmit iteration."""
from __future__ import annotations

import argparse
import base64
import configparser
import subprocess
import csv
import math

import numpy as np
from pathlib import Path
import random

import yaml

from ..config.cases import CASE_NAMES, CaseName, resolve_case
from ..allocation import raw_allocation, write_raw_allocation
from ..metrics.dataset import canonical_component
from ..metrics.edp import edp_value
from ..packing import PackingError, build_packing, write_packing


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--rootdir", required=True, type=Path)
    parser.add_argument("--case", required=True, choices=CASE_NAMES)
    parser.add_argument("--config", type=Path, default=None)
    parser.add_argument("--hpc-user", default="")
    parser.add_argument("--hpc-host", default="")
    parser.add_argument("--hpc-root", default="")
    parser.add_argument("--iteration", required=True, type=int)
    parser.add_argument("--expid", default="")
    return parser.parse_args()


def amdahl(n: float, ymax: float, parallel: float, contention: float) -> float:
    return ymax / ((1 - parallel) + parallel / n + contention * (n - 1))


def exponential(n: float, coefficient: float, exponent: float) -> float:
    return coefficient * np.exp(exponent * n)


SampleKey = tuple[str, str, str, str]


def component_cost(config, component: str, case: CaseName) -> int:
    if case == "ece3-as3":
        return 1
    return config.threads_for(component)


def raw_max_rank(config) -> int:
    return max(1, config.scalability.max_nodes * config.platform.cores_per_node - sum(config.fixed_processes.values()) - 1)


def sample_key(row: dict[str, str]) -> SampleKey:
    """Identity of one measured run; member numbers repeat across phases."""
    return tuple(str(row[name]) for name in ("phase", "iteration", "member", "chunk"))  # type: ignore[return-value]


def outlier_members(rows: list[dict[str, str]], components: list[str]) -> set[SampleKey]:
    """Exclude only whole scalability samples where all components regress."""
    grouped: dict[tuple[str, str, str], list[dict[str, str]]] = {}
    for row in rows:
        if row["phase"] == "scalability" and row["component_name"] in components:
            grouped.setdefault((row["phase"], row["iteration"], row["chunk"]), []).append(row)
    excluded: set[SampleKey] = set()
    for group in grouped.values():
        members = sorted({row["member"] for row in group}, key=int)
        if len(members) < 4:
            continue
        for member in members[3:]:
            previous = {item for item in members if int(item) < int(member)}
            regressed = []
            for component in components:
                current = next(row for row in group if row["member"] == member and row["component_name"] == component)
                history = [row for row in group if row["member"] in previous and row["component_name"] == component]
                regressed.append(float(current["sypd"]) < .85 * max(float(row["sypd"]) for row in history) and float(current["chsy"]) > 1.25 * min(float(row["chsy"]) for row in history))
            if all(regressed):
                excluded.add(sample_key(current))
    return excluded

def fit_models(rows: list[dict[str, str]], components: list[str], excluded: set[SampleKey] | None = None):
    """Fit bounded Amdahl+contention and exponential component models."""
    excluded = excluded or set()
    try:
        from scipy.optimize import curve_fit
    except ModuleNotFoundError as exc:
        raise RuntimeError("function_fit requires scipy in the AutoLB execution environment") from exc
    models = {}
    for component in components:
        data = [row for row in rows if row["component_name"].lower() == component and sample_key(row) not in excluded]
        if len({row["nproc"] for row in data}) < 3:
            raise ValueError(f"function_fit needs at least three distinct measurements for {component}")
        nproc = [float(row["nproc"]) for row in data]
        sypd = [float(row["sypd"]) for row in data]
        chsy = [float(row["chsy"]) for row in data]
        # p and contention are physical fractions. In particular, negative
        # contention creates an unphysical pole and was causing the OIFS fit.
        sypd_parameters, _ = curve_fit(
            amdahl, nproc, sypd, p0=[max(sypd), .9, 1e-7],
            bounds=([1e-12, 0.0, 0.0], [np.inf, 1.0, 1e-5]), maxfev=20000,
        )
        chsy_parameters, _ = curve_fit(exponential, nproc, chsy, p0=[max(min(chsy), 1e-6), 1e-6], maxfev=20000)
        models[component] = (sypd_parameters, chsy_parameters)
    return models


def residual_outliers(rows: list[dict[str, str]], components: list[str], preliminary_models) -> set[SampleKey]:
    """Classic AutoLB IQR residual filter, promoted to whole-run identities."""
    excluded: set[SampleKey] = set()
    for component in components:
        data = [row for row in rows if row["component_name"] == component]
        nproc = np.array([float(row["nproc"]) for row in data])
        sypd = np.array([float(row["sypd"]) for row in data])
        chsy = np.array([float(row["chsy"]) for row in data])
        expected_sypd = amdahl(nproc, *preliminary_models[component][0])
        expected_chsy = exponential(nproc, *preliminary_models[component][1])
        sypd_q1, sypd_q3 = np.percentile(sypd - expected_sypd, [25, 75])
        chsy_q1, chsy_q3 = np.percentile(chsy - expected_chsy, [25, 75])
        tolerance = 1.0 + .001 * nproc
        low_sypd = expected_sypd + sypd_q1 - tolerance * (sypd_q3 - sypd_q1)
        high_chsy = expected_chsy + chsy_q3 + tolerance * (chsy_q3 - chsy_q1)
        for row, bad in zip(data, (sypd < low_sypd) | (chsy > high_chsy)):
            if bad:
                excluded.add(sample_key(row))
    return excluded

def coupled_surrogate(rows: list[dict[str, str]], models, allocation: dict[str, int]) -> tuple[float, float, float]:
    """Predict coupled metrics from component fits plus measured coupling overhead."""
    by_sample: dict[SampleKey, dict[str, dict[str, str]]] = {}
    for row in rows:
        by_sample.setdefault(sample_key(row), {})[row["component_name"]] = row
    observations = []
    for sample in by_sample.values():
        if not {"oifs", "nemo", "coupled"}.issubset(sample):
            continue
        oifs, nemo, coupled = sample["oifs"], sample["nemo"], sample["coupled"]
        bottleneck = min(float(oifs["sypd"]), float(nemo["sypd"]))
        component_chsy = float(oifs["chsy"]) + float(nemo["chsy"])
        if bottleneck > 0 and component_chsy > 0:
            observations.append((float(oifs["nproc"]), float(coupled["sypd"]) / bottleneck, float(coupled["chsy"]) / component_chsy, float(coupled["cpl_cost"])))
    base_sypd = min(amdahl(allocation[name], *models[name][0]) for name in models)
    base_chsy = sum(exponential(allocation[name], *models[name][1]) for name in models)
    if not observations:
        return base_sypd, base_chsy, 0.0
    observations.sort()
    x = [item[0] for item in observations]
    sypd_factor = float(np.interp(allocation["oifs"], x, [item[1] for item in observations]))
    chsy_factor = float(np.interp(allocation["oifs"], x, [item[2] for item in observations]))
    cpl_cost = float(np.interp(allocation["oifs"], x, [item[3] for item in observations]))
    return float(base_sypd * sypd_factor), float(base_chsy * chsy_factor), float(cpl_cost)


def physical_rank_upper_bounds(config, lower_bounds: dict[str, int], case: CaseName) -> dict[str, int]:
    """Return the largest individually packable rank for each component."""
    components = config.components.balanced
    if case == "ece3-as3":
        capacity = config.scalability.max_nodes * config.platform.cores_per_node - sum(config.fixed_processes.values())
        return {
            component: capacity - sum(lower_bounds[other] for other in components if other != component)
            for component in components
        }
    packing_lower = {name: max(lower_bounds[name], config.scalability.max_nodes) for name in components}
    upper_bounds = {}
    for component in components:
        minimum = packing_lower[component]
        maximum = config.scalability.max_nodes * config.platform.cores_per_node // component_cost(config, component, case)
        feasible = minimum - 1
        while minimum <= maximum:
            trial_rank = (minimum + maximum) // 2
            trial = {**packing_lower, component: trial_rank}
            try:
                build_packing(config, config.scalability.max_nodes, trial)
            except PackingError:
                maximum = trial_rank - 1
            else:
                feasible = trial_rank
                minimum = trial_rank + 1
        if feasible < packing_lower[component]:
            raise PackingError(f"no physical rank bound for {component}")
        upper_bounds[component] = feasible
    return upper_bounds


def full_physical_rank_bounds(config, case: CaseName = "ece4-as4") -> dict[str, tuple[int, int]]:
    """Return the shared, observation-independent rank domain for every case."""
    components = config.components.balanced
    minimum = 1 if case == "ece3-as3" else config.scalability.min_nodes
    lower_bounds = {name: minimum for name in components}
    physical = physical_rank_upper_bounds(config, lower_bounds, case)
    return {name: (lower_bounds[name], physical[name]) for name in components}


def component_rank_bounds(config, _rows=None, _models=None, case: CaseName = "ece4-as4") -> dict[str, tuple[int, int]]:
    """Compatibility wrapper for the shared full physical rank domain."""
    return full_physical_rank_bounds(config, case)


def physical_boundary_allocations(
    config,
    case: CaseName = "ece4-as4",
    bounds: dict[str, tuple[int, int]] | None = None,
) -> list[dict[str, int]]:
    """Return packable lower and upper domain anchors every global search evaluates."""
    bounds = bounds or full_physical_rank_bounds(config, case)
    components = config.components.balanced
    lower = {component: bounds[component][0] for component in components}
    packing_floor = {
        component: max(bounds[component][0], config.scalability.max_nodes)
        if case != "ece3-as3" else bounds[component][0]
        for component in components
    }
    boundaries = [lower]
    for component in components:
        allocation = {**packing_floor, component: bounds[component][1]}
        if allocation not in boundaries:
            boundaries.append(allocation)
    return boundaries


def minimum_packing(config, ranks: dict[str, int], case: CaseName = "ece4-as4"):

    """Return the smallest whole-node packing feasible for predicted ranks."""
    if case == "ece3-as3" or config.packing_rules is None:
        raise PackingError("minimum_packing is only available for ScriptEngine cases")
    component_cores = lambda component, count: count * component_cost(config, component, case)
    fixed_per_node = sum(
        component_cores(component, count)
        for component, count in config.packing_rules.per_node.items()
        if component != "idle"
    ) + config.packing_rules.per_node.get("idle", 0)
    fixed_once = sum(
        component_cores(component, count)
        for component, count in config.packing_rules.once.items()
    )
    required = fixed_once + sum(component_cores(component, count) for component, count in ranks.items())
    lower_nodes = max(config.scalability.min_nodes, math.ceil(required / (config.platform.cores_per_node - fixed_per_node)))
    for nodes in range(lower_nodes, config.scalability.max_nodes + 1):
        try:
            return build_packing(config, nodes, ranks)
        except PackingError:
            continue
    raise PackingError(f"no feasible packing for {ranks}")


def saturate_packing(config, models, ranks: dict[str, int], case: CaseName = "ece4-as4"):
    """Use residual cores of the minimum packing for the predicted bottleneck."""
    packing = minimum_packing(config, ranks, case)
    upper = full_physical_rank_bounds(config, case)
    reserved_per_node = config.packing_rules.per_node.get("idle", 0) if config.packing_rules else 0
    while True:
        spare_cores = packing.idle_cores - packing.nodes * reserved_per_node
        if spare_cores <= 0:
            return ranks, packing
        ordered = sorted(
            config.components.balanced,
            key=lambda component: amdahl(ranks[component], *models[component][0]),
        )
        for component in ordered:
            cost = component_cost(config, component, case)
            maximum = min(upper[component][1] - ranks[component], spare_cores // cost)
            if maximum <= 0:
                continue
            low, high, best = 1, maximum, 0
            while low <= high:
                increase = (low + high) // 2
                trial = {**ranks, component: ranks[component] + increase}
                try:
                    trial_packing = build_packing(config, packing.nodes, trial)
                except PackingError:
                    high = increase - 1
                else:
                    best, best_packing = increase, trial_packing
                    low = increase + 1
            if best:
                ranks, packing = {**ranks, component: ranks[component] + best}, best_packing
                break
        else:
            return ranks, packing

def component_sypd_balance(sypd: dict[str, float]) -> float:
    """Return the slowest-to-fastest component throughput ratio in [0, 1]."""
    values = list(sypd.values())
    if not values or min(values) <= 0:
        return 0.0
    return min(values) / max(values)


def predicted_component_sypd(config, models, allocation: dict[str, int]) -> dict[str, float]:
    return {
        component: float(amdahl(allocation[component], *models[component][0]))
        for component in config.components.balanced
    }


def balanced_ranks_are_even(config, allocation: dict[str, int]) -> bool:
    """Return whether every balanced component uses an even MPI rank count."""
    return all(int(allocation[component]) % 2 == 0 for component in config.components.balanced)


def score_rank_allocations(config, models, allocations: list[dict[str, int]]) -> list[tuple[float, dict[str, int]]]:
    """Score allocations by TTS/ETS performance and optional component balance."""
    if not allocations:
        return []
    metrics = []
    for allocation in allocations:
        ranks = {name: allocation[name] for name in config.components.balanced}
        component_sypd = predicted_component_sypd(config, models, ranks)
        sypd = min(component_sypd.values())
        chsy = sum(exponential(ranks[name], *models[name][1]) for name in ranks)
        balance = component_sypd_balance(component_sypd)
        metrics.append((allocation, sypd, chsy, balance))
    sypd_bounds = min(item[1] for item in metrics), max(item[1] for item in metrics)
    chsy_bounds = min(item[2] for item in metrics), max(item[2] for item in metrics)

    def high(value, bounds):
        low, upper = bounds
        return 1 if upper == low else (value - low) / (upper - low)

    return sorted((
        (
            (1 - config.balancing.balance_weight)
            * (config.balancing.tts * high(sypd, sypd_bounds) + config.ets * (1 - high(chsy, chsy_bounds)))
            + config.balancing.balance_weight * balance,
            allocation,
        )
        for allocation, sypd, chsy, balance in metrics
    ), reverse=True, key=lambda item: item[0])


def prioritize_predicted_balance(config, models, ranked: list[tuple[float, dict[str, int]]]) -> list[tuple[float, dict[str, int]]]:
    """Keep TTS/ETS ordering while proposing target-balanced layouts first."""
    eligible, fallback = [], []
    for item in ranked:
        balance = component_sypd_balance(predicted_component_sypd(config, models, item[1]))
        (eligible if balance >= config.balancing.balance_target_sypd_ratio else fallback).append(item)
    return [*eligible, *fallback]


def rank_distance(first: dict[str, int], second: dict[str, int], components: list[str]) -> float:
    """Return the largest relative component-rank change between two layouts."""
    return max(
        abs(int(first[component]) - int(second[component]))
        / max(1, int(first[component]), int(second[component]))
        for component in components
    )


def measured_rank_layouts(rows: list[dict[str, str]], components: list[str]) -> list[dict[str, int]]:
    """Return complete, unique component-rank layouts already measured."""
    grouped: dict[SampleKey, dict[str, int]] = {}
    for row in rows:
        component = row.get("component_name", "").lower()
        if component not in components or not row.get("nproc"):
            continue
        grouped.setdefault(sample_key(row), {})[component] = int(row["nproc"])
    layouts = [layout for layout in grouped.values() if set(layout) == set(components)]
    return list({tuple(layout[component] for component in components): layout for layout in layouts}.values())


def candidate_ranks(config, models, samples: int, rows: list[dict[str, str]] | None = None,
                    count: int | None = None, case: CaseName = "ece4-as4") -> list[dict[str, int]]:
    """Return feasible rank-only global candidates, including physical extremes."""
    if set(models) != set(config.components.balanced):
        raise ValueError("function-fit models must cover every balanced component")
    count = count or config.balancing.members
    rng = random.Random(config.balancing.optimizer_random_seed)
    bounds = full_physical_rank_bounds(config, case)

    def feasible(allocation: dict[str, int]) -> bool:
        if not balanced_ranks_are_even(config, allocation):
            return False
        if case == "ece3-as3":
            required = sum(allocation.values()) + sum(config.fixed_processes.values())
            return math.ceil(required / config.platform.cores_per_node) <= config.scalability.max_nodes
        try:
            minimum_packing(config, allocation, case)
        except PackingError:
            return False
        return True

    def nearest_even(value: int, component: str) -> int:
        lower, upper = bounds[component]
        options = [candidate for candidate in (value - 1, value + 1) if lower <= candidate <= upper and candidate % 2 == 0]
        return min(options, key=lambda candidate: (abs(candidate - value), candidate)) if value % 2 else value

    raw = []
    for boundary in physical_boundary_allocations(config, case, bounds):
        allocation = {component: nearest_even(boundary[component], component) for component in config.components.balanced}
        if case == "ece3-as3":
            while not feasible(allocation):
                reducible = [
                    component for component in config.components.balanced
                    if allocation[component] - 2 >= bounds[component][0]
                ]
                if not reducible:
                    break
                component = max(reducible, key=lambda name: allocation[name] - bounds[name][0])
                allocation[component] -= 2
        if feasible(allocation):
            raw.append(allocation)
    target_samples = max(samples, count, config.balancing.members)
    attempts = 0
    while len(raw) < target_samples and attempts < target_samples * 100:
        attempts += 1
        allocation = {
            component: rng.randrange(bounds[component][0] + bounds[component][0] % 2, bounds[component][1] + 1, 2)
            for component in config.components.balanced
        }
        if feasible(allocation):
            raw.append(allocation)
    if len(raw) < config.balancing.members:
        raise ValueError("optimizer did not produce enough feasible rank allocations")
    ranked = prioritize_predicted_balance(config, models, score_rank_allocations(config, models, raw))
    selected, seen = [], set()
    for _, allocation in ranked:
        key = tuple(allocation[component] for component in config.components.balanced)
        if key not in seen:
            seen.add(key)
            selected.append({**allocation, "strategy": "global_search"})
        if len(selected) == count:
            return selected
    if len(selected) < config.balancing.members:
        raise ValueError("optimizer did not produce enough rank-distinct candidates")
    return selected


def fill_proportionally(
    config,
    requested: dict[str, int],
    case: CaseName = "ece4-as4",
    upper_bounds: dict[str, int] | None = None,
):

    """Map rank allocations to a minimum-node packing and fill shared residual cores."""
    ranks = {name: requested[name] for name in config.components.balanced}
    packing = minimum_packing(config, ranks, case)
    if len(ranks) == 1:
        return ranks, packing
    original = ranks.copy()
    reserved = config.packing_rules.per_node.get("idle", 0) if config.packing_rules else 0
    while packing.idle_cores > packing.nodes * reserved:
        choices = []
        for component in config.components.balanced:
            trial = {**ranks, component: ranks[component] + 2}
            if upper_bounds and trial[component] > upper_bounds[component]:
                continue
            try:
                trial_packing = build_packing(config, packing.nodes, trial)
            except PackingError:
                continue
            choices.append((trial[component] / original[component], component, trial, trial_packing))
        if not choices:
            break
        _, _, ranks, packing = min(choices, key=lambda item: (item[0], item[1]))
    return ranks, packing


def pack_rank_candidates(
    config,
    models,
    requested: list[dict[str, int]],
    case: CaseName = "ece4-as4",
    upper_bounds: dict[str, int] | None = None,
    rows: list[dict[str, str]] | None = None,
) -> list[dict[str, int]]:
    """Backend adapter: ScriptEngine packs ranks; AS3 only derives a full-node request."""
    packed, seen = [], set()
    for candidate in requested:
        if not balanced_ranks_are_even(config, candidate):
            continue
        try:
            if case == "ece3-as3":
                ranks = {name: candidate[name] for name in config.components.balanced}
                required = sum(ranks.values()) + sum(config.fixed_processes.values())
                nodes = max(config.scalability.min_nodes, math.ceil(required / config.platform.cores_per_node))
                if nodes > config.scalability.max_nodes:
                    continue
            else:
                if candidate.get("fixed_nodes") is not None:
                    ranks = {name: candidate[name] for name in config.components.balanced}
                    nodes = int(candidate["fixed_nodes"])
                    packing = build_packing(config, nodes, ranks)
                elif case == "balancer":
                    ranks = {name: candidate[name] for name in config.components.balanced}
                    packing = minimum_packing(config, ranks, case)
                    nodes = packing.nodes
                else:
                    ranks, packing = fill_proportionally(config, candidate, case, upper_bounds)
                    nodes = packing.nodes
        except PackingError:
            continue
        key = (nodes, *(ranks[component] for component in config.components.balanced))
        if key not in seen:
            seen.add(key)
            metadata = {
                name: candidate[name]
                for name in ("balance_step", "balance_target", "fixed_nodes")
                if name in candidate
            }
            packed.append({"nodes": nodes, **ranks, "strategy": candidate.get("strategy", "global_search"), "refinement_source": candidate.get("refinement_source"), **metadata})
    return packed

def random_candidate_space(config, models, samples: int, case: CaseName = "ece4-as4", rows: list[dict[str, str]] | None = None):
    """Sample packable rank-first layouts across the configured search bounds."""
    rng = random.Random(config.balancing.optimizer_random_seed)
    bounds = full_physical_rank_bounds(config, case)
    evaluated = []
    for _ in range(samples):
        allocation = {
            name: rng.randrange(bounds[name][0] + bounds[name][0] % 2, bounds[name][1] + 1, 2)
            for name in config.components.balanced
        }
        if case == "ece3-as3":
            nodes = max(config.scalability.min_nodes, math.ceil((sum(allocation.values()) + sum(config.fixed_processes.values())) / config.platform.cores_per_node))
            if nodes > config.scalability.max_nodes:
                continue
            evaluated.append(({"nodes": nodes, **allocation}, min(amdahl(allocation[name], *models[name][0]) for name in allocation), sum(exponential(allocation[name], *models[name][1]) for name in allocation)))
            continue
        try:
            packing = minimum_packing(config, allocation, case)
        except PackingError:
            continue
        evaluated.append(({"nodes": packing.nodes, **allocation}, min(amdahl(allocation[name], *models[name][0]) for name in allocation), sum(exponential(allocation[name], *models[name][1]) for name in allocation)))
    return evaluated

def measured_component_balance(rows: list[dict[str, str]], components: list[str]) -> dict[SampleKey, float]:
    """Return measured slowest-to-fastest SYPD ratios for complete component samples."""
    grouped: dict[SampleKey, dict[str, float]] = {}
    for row in rows:
        component = row["component_name"].lower()
        if component in components:
            grouped.setdefault(sample_key(row), {})[component] = float(row["sypd"])
    return {
        key: component_sypd_balance(values)
        for key, values in grouped.items()
        if set(values) == set(components)
    }


def measured_objective(
    config,
    coupled_rows: list[dict[str, str]],
    component_rows: list[dict[str, str]] | None = None,
) -> dict[SampleKey, float]:
    """Score measured runs by TTS/ETS performance and optional component balance."""
    if not coupled_rows:
        return {}
    sypd = [float(row["sypd"]) for row in coupled_rows]
    chsy = [float(row["chsy"]) for row in coupled_rows]
    low_sypd, high_sypd = min(sypd), max(sypd)
    low_chsy, high_chsy = min(chsy), max(chsy)
    balance = measured_component_balance(component_rows or [], config.components.balanced)
    scores = {}
    for row in coupled_rows:
        sypd_score = 1 if high_sypd == low_sypd else (float(row["sypd"]) - low_sypd) / (high_sypd - low_sypd)
        chsy_score = 1 if high_chsy == low_chsy else 1 - (float(row["chsy"]) - low_chsy) / (high_chsy - low_chsy)
        performance = config.balancing.tts * sypd_score + config.ets * chsy_score
        key = sample_key(row)
        scores[key] = (
            (1 - config.balancing.balance_weight) * performance
            + config.balancing.balance_weight * balance[key]
            if key in balance else performance
        )
    return scores


def local_refinement_candidates(config, rows: list[dict[str, str]], models, excluded: set[SampleKey], case: CaseName = "ece4-as4") -> list[dict[str, int]]:
    """Return spaced rank-only transfers from measured faster to bottleneck component."""
    components = config.components.balanced
    if len(components) < 2:
        return []
    by_key = {(sample_key(row), row["component_name"]): row for row in rows}
    coupled = [row for row in rows if row["component_name"] == "coupled" and row["phase"] == "balancing" and sample_key(row) not in excluded]
    if not coupled:
        return []
    scores = measured_objective(config, coupled, rows)
    incumbent_key = max(scores, key=scores.get)
    component_rows = {component: by_key[(incumbent_key, component)] for component in components}
    measured_sypd = {component: float(component_rows[component]["sypd"]) for component in components}
    if component_sypd_balance(measured_sypd) >= config.balancing.balance_target_sypd_ratio:
        return []
    bottleneck = min(components, key=measured_sypd.get)
    donor = max((component for component in components if component != bottleneck), key=lambda component: float(component_rows[component]["sypd"]))
    ranks = {component: int(component_rows[component]["nproc"]) for component in components}
    bounds = full_physical_rank_bounds(config, case)
    cost = {component: component_cost(config, component, case) for component in components}
    quantum = math.lcm(cost[bottleneck], cost[donor])
    increase, decrease = quantum // cost[bottleneck], quantum // cost[donor]
    steps = sorted({1, config.balancing.local_refinement_steps})
    candidates = []
    for step in steps:
        trial = {**ranks, bottleneck: ranks[bottleneck] + step * increase, donor: ranks[donor] - step * decrease}
        if trial[donor] < bounds[donor][0]:
            continue
        candidates.append({**trial, "strategy": "local_refinement", "refinement_source": {"iteration": incumbent_key[1], "member": incumbent_key[2]}})
    return candidates

def balance_transfer_candidates(config, rows: list[dict[str, str]], models, excluded: set[SampleKey], case: CaseName = "ece4-as4") -> list[dict[str, int]]:
    """Explore same-resource transfers until component SYPD reaches the target ratio."""
    if case == "ece3-as3" or len(config.components.balanced) != 2:
        return []
    components = config.components.balanced
    by_key = {(sample_key(row), row["component_name"].lower()): row for row in rows}
    coupled = [
        row for row in rows
        if row["component_name"].lower() == "coupled"
        and row["phase"] == "balancing"
        and sample_key(row) not in excluded
    ]
    if not coupled:
        return []
    scores = measured_objective(config, coupled, rows)
    incumbent_key = max(scores, key=scores.get)
    try:
        component_rows = {component: by_key[(incumbent_key, component)] for component in components}
    except KeyError:
        return []
    measured_sypd = {component: float(row["sypd"]) for component, row in component_rows.items()}
    if component_sypd_balance(measured_sypd) >= config.balancing.balance_target_sypd_ratio:
        return []
    bottleneck = min(components, key=measured_sypd.get)
    donor = max(components, key=measured_sypd.get)
    ranks = {component: int(component_rows[component]["nproc"]) for component in components}
    try:
        packing_data = yaml.safe_load(Path(component_rows[bottleneck]["packing"]).read_text(encoding="utf8"))
        nodes = int(packing_data["nodes"])
    except (KeyError, OSError, TypeError, ValueError):
        nodes = minimum_packing(config, ranks, case).nodes
    baseline = build_packing(config, nodes, ranks)
    cost = {component: component_cost(config, component, case) for component in components}
    quantum = math.lcm(cost[bottleneck], cost[donor])
    increase, decrease = quantum // cost[bottleneck], quantum // cost[donor]
    trials = []
    for step in range(1, ranks[donor] // decrease + 1):
        trial = {**ranks, bottleneck: ranks[bottleneck] + step * increase, donor: ranks[donor] - step * decrease}
        if trial[donor] < nodes:
            break
        try:
            trial_packing = build_packing(config, nodes, trial)
        except PackingError:
            continue
        if trial_packing.idle_cores != baseline.idle_cores:
            continue
        balance = component_sypd_balance(predicted_component_sypd(config, models, trial))
        trials.append((step, balance, trial))
    if not trials:
        return []
    target = next((trial for trial in trials if trial[1] >= config.balancing.balance_target_sypd_ratio), None)
    pivot = target or max(trials, key=lambda trial: trial[1])
    steps = {1, max(1, pivot[0] // 2), pivot[0]}
    selected = [trial for trial in trials if trial[0] in steps]
    return [
        {
            **trial,
            "strategy": "balance_transfer",
            "refinement_source": {"iteration": incumbent_key[1], "member": incumbent_key[2]},
            "balance_step": step,
            "balance_target": config.balancing.balance_target_sypd_ratio,
            "fixed_nodes": nodes,
        }
        for step, _, trial in selected
    ]


def ranked_candidates(config, models, rows: list[dict[str, str]], excluded: set[SampleKey],
                      case: CaseName = "ece4-as4", global_count: int | None = None):
    """Return a deterministic packed proposal window in score order."""
    global_count = min(
        global_count or max(12, config.balancing.members * 4),
        config.balancing.optimizer_samples,
    )
    requested = balance_transfer_candidates(config, rows, models, excluded, case)
    requested += local_refinement_candidates(config, rows, models, excluded, case)
    requested += candidate_ranks(
        config,
        models,
        config.balancing.optimizer_samples,
        rows,
        count=global_count,
        case=case,
    )
    bounds = full_physical_rank_bounds(config, case)
    upper_bounds = {component: upper for component, (_, upper) in bounds.items()}
    return score_rank_allocations(config, models, pack_rank_candidates(config, models, requested, case, upper_bounds, rows))


def select_candidates(config, models, rows: list[dict[str, str]], excluded: set[SampleKey],
                      infeasible: set[tuple[int, ...]] | None = None, case: CaseName = "ece4-as4") -> list[dict[str, int]]:
    """Select target-balanced, rank-distinct candidates without remeasuring layouts."""
    infeasible = infeasible or set()
    historical = measured_rank_layouts(rows, config.components.balanced)
    minimum_distance = max(config.balancing.minimum_candidate_rank_distance, 1e-12)
    global_count = min(max(12, config.balancing.members * 4), config.balancing.optimizer_samples)
    while True:
        ranked = ranked_candidates(config, models, rows, excluded, case, global_count)
        scored = [
            (score, candidate, component_sypd_balance(predicted_component_sypd(config, models, candidate)))
            for score, candidate in ranked
        ]
        eligible = [item for item in scored if item[2] >= config.balancing.balance_target_sypd_ratio]
        fallback = [item for item in scored if item[2] < config.balancing.balance_target_sypd_ratio]
        selected = []
        for score, candidate, balance in [*eligible, *fallback]:
            key = (candidate["nodes"], *(candidate[component] for component in config.components.balanced))
            layouts = [*historical, *selected]
            if key in infeasible or any(
                rank_distance(candidate, layout, config.components.balanced) < minimum_distance
                for layout in layouts
            ):
                continue
            selected.append({
                **candidate,
                "predicted_score": float(score),
                "predicted_balance_ratio": float(balance),
                "balance_target_met": balance >= config.balancing.balance_target_sypd_ratio,
            })
            if len(selected) == config.balancing.members:
                return selected
        if global_count == config.balancing.optimizer_samples:
            break
        global_count = min(config.balancing.optimizer_samples, global_count * 2)
    raise ValueError("packing adapter did not produce enough rank-distinct feasible candidates")


def first_iteration_candidates(config, rows: list[dict[str, str]], case: CaseName = "ece4-as4") -> list[dict[str, int]]:
    """Directly transfer cores from the faster component to the observed bottleneck."""
    if case == "ece3-as3":
        raise ValueError("first_iteration_candidates is not available for raw-MPI cases")
    components = config.components.balanced
    latest = {
        component: max((row for row in rows if row["component_name"] == component), key=lambda row: int(row["nproc"]))
        for component in components
    }
    bottleneck = min(components, key=lambda component: float(latest[component]["sypd"]))
    donor = next(component for component in components if component != bottleneck)
    ranks = {component: build_packing(config, config.scalability.max_nodes).ranks[component] for component in components}
    bottleneck_cost = component_cost(config, bottleneck, case)
    donor_cost = component_cost(config, donor, case)
    step = config.platform.cores_per_node
    candidates = []
    for multiplier in range(1, config.balancing.members + 1):
        moved = multiplier * step
        donor_ranks = ranks[donor] - moved // donor_cost
        bottleneck_ranks = ranks[bottleneck] + moved // bottleneck_cost
        allocation = {**ranks, donor: donor_ranks, bottleneck: bottleneck_ranks}
        build_packing(config, config.scalability.max_nodes, allocation)
        candidates.append(allocation)
    return candidates



def write_diagnostics(workflow: Path, rows: list[dict[str, str]], candidates: list[dict[str, int]], models, random_space, excluded, iteration: int, config, selected: SampleKey | None = None, output_index: int | None = None, show_candidates: bool = True, output_stem: str | None = None, footnote: str | None = None, case: CaseName = "ece4-as4", output_dir: Path | None = None, candidate_dir: Path | None = None) -> None:
    """Write fit curves, complete random-search Pareto space, and measured workflow scores."""
    output_dir = output_dir or workflow / "out"
    candidate_dir = candidate_dir or workflow / "out"
    output_dir.mkdir(parents=True, exist_ok=True)
    import matplotlib.pyplot as plt
    from matplotlib.gridspec import GridSpec
    from matplotlib.patches import FancyBboxPatch

    components = config.components.balanced
    winner_rows = {row["component_name"]: row for row in rows if selected is not None and sample_key(row) == selected and row["component_name"] in components}
    selected_coupled = next((row for row in rows if selected is not None and sample_key(row) == selected and row["component_name"] == "coupled"), None)
    observed_iterations = [int(row["iteration"]) for row in rows if row["phase"] == "balancing"]
    last_iteration = config.balancing.iterations if show_candidates else max([iteration, *observed_iterations], default=1)
    balancing_iterations = list(range(1, last_iteration + 1))
    if selected_coupled is not None and selected_coupled["phase"] == "balancing":
        selected_iteration = int(selected_coupled["iteration"])
        if selected_iteration not in balancing_iterations:
            balancing_iterations = [selected_iteration, *balancing_iterations]
    workflow_rows = 1 + len(balancing_iterations)
    fig = plt.figure(figsize=(15, 9.5 + workflow_rows * 1.85), constrained_layout=True)
    fig.suptitle(
        f"AutoLB Performance and Resource Dashboard\nSelection policy: TTS {config.balancing.tts:.0%} · ETS {config.ets:.0%} · EDP reporting only",
        fontsize=18,
        fontweight="bold",
    )
    fig.set_constrained_layout_pads(w_pad=.08, h_pad=.14, hspace=.10, wspace=.08)
    columns = 3 if show_candidates else 2
    grid = GridSpec(2 + workflow_rows, columns, figure=fig, height_ratios=[1, 1] + [.85] * workflow_rows)
    fit_axes = [[fig.add_subplot(grid[row, column]) for column in range(2)] for row in range(2)]
    pareto_axis = fig.add_subplot(grid[0, 2]) if show_candidates else None
    allocation_axis = fig.add_subplot(grid[1, 2]) if show_candidates else None
    workflow_axis = fig.add_subplot(grid[2:, :])
    predicted = []
    for column, component in enumerate(components):
        data = [row for row in rows if row["component_name"] == component]
        clean = [row for row in data if sample_key(row) not in excluded]
        outliers = [row for row in data if sample_key(row) in excluded]
        x = np.array([float(row["nproc"]) for row in clean])
        sypd, chsy = np.array([float(row["sypd"]) for row in clean]), np.array([float(row["chsy"]) for row in clean])
        candidate_limit = max((candidate[component] for candidate in candidates), default=0)
        curve_x = np.linspace(max(1, x.min() * .7), max(x.max() * 1.45, candidate_limit * 1.05), 250)
        for axis, values, fitted, title, ylabel, color in ((fit_axes[0][column], sypd, amdahl(curve_x, *models[component][0]), "throughput", "SYPD", "#343a40"), (fit_axes[1][column], chsy, exponential(curve_x, *models[component][1]), "core-hours", "CHSY", "#343a40")):
            axis.scatter(x, values, color="#111111", label="measured")
            if outliers: axis.scatter([float(row["nproc"]) for row in outliers], [float(row["sypd"] if ylabel == "SYPD" else row["chsy"]) for row in outliers], color="#c1121f", marker="x", s=85, linewidths=2.5, label="excluded outlier")
            axis.plot(curve_x, fitted, color=color, label="fit")
            if show_candidates:
                for index, candidate in enumerate(candidates):
                    value = amdahl(candidate[component], *models[component][0]) if ylabel == "SYPD" else exponential(candidate[component], *models[component][1])
                    axis.scatter(candidate[component], value, marker="x", s=60, color="#1f4e79", linewidths=1.8, label="candidate" if index == 0 else None)
            if component in winner_rows:
                winner = winner_rows[component]
                axis.scatter(float(winner["nproc"]), float(winner["sypd"] if ylabel == "SYPD" else winner["chsy"]), marker="*", s=190, color="#60a5fa", edgecolors="#1e3a8a", linewidths=1.4, zorder=5, label="final winner")
            axis.set(title=f"{component.upper()} {title}", xlabel="MPI ranks", ylabel=ylabel)
            axis.legend(frameon=True, facecolor="#f3f4f6", edgecolor="#d1d5db", framealpha=.9)
            axis.grid(alpha=.2)
    if show_candidates:
        for candidate in candidates:
            predicted.append((min(amdahl(candidate[name], *models[name][0]) for name in components), sum(exponential(candidate[name], *models[name][1]) for name in components)))
        cloud_x, cloud_y = [item[1] for item in random_space], [item[2] for item in random_space]
        pareto_axis.scatter(cloud_x, cloud_y, s=7, alpha=.12, color="#6c757d", label="random search")
        frontier, best_chsy = [], float("inf")
        for _, sypd, chsy in sorted(random_space, key=lambda item: item[1], reverse=True):
            if chsy < best_chsy:
                frontier.append((sypd, chsy)); best_chsy = chsy
        pareto_axis.plot(*zip(*frontier), color="#343a40", lw=2, label="Pareto frontier")
        for index, point in enumerate(predicted):
            pareto_axis.scatter(*point, marker="X", s=70, color="#1f4e79", label="validation candidate" if index == 0 else None)
            pareto_axis.annotate(f"C{index}", point, xytext=(4, -10), textcoords="offset points", va="top")
        pareto_axis.set(title="Random-search Pareto space", xlabel="predicted bottleneck SYPD ↑", ylabel="predicted CHSY ↓")
        pareto_axis.legend(frameon=True, facecolor="#f3f4f6", edgecolor="#d1d5db", framealpha=.9); pareto_axis.grid(alpha=.2)
        labels = [f"B{iteration}.{i + 1}" for i in range(len(candidates))]
        bottom = np.zeros(len(candidates))
        colors = ("#2878b5", "#e6ab02", "#7570b3", "#66a61e")
        for index, component in enumerate(components):
            cores = np.array([candidate[component] * component_cost(config, component, case) for candidate in candidates])
            allocation_axis.bar(labels, cores, bottom=bottom, label=f"{component.upper()} cores", color=colors[index % len(colors)])
            bottom += cores
        allocation_axis.set(title="Candidate allocations", ylabel="cores"); allocation_axis.legend(frameon=True, facecolor="#f3f4f6", edgecolor="#d1d5db", framealpha=.9); allocation_axis.grid(alpha=.2)
    candidate_metadata = {}
    for candidate_path in candidate_dir.glob("candidates_*.yml"):
        data = yaml.safe_load(candidate_path.read_text(encoding="utf8")) or {}
        for candidate in data.get("candidates", []):
            if candidate.get("strategy") in {"local_refinement", "balance_transfer"} and not candidate.get("refinement_source"):
                earlier = [row for row in rows if row["component_name"] == "coupled" and row["phase"] == "balancing" and int(row["iteration"]) < int(data.get("iteration"))]
                if earlier:
                    scores = measured_objective(config, earlier, rows)
                    source = max(scores, key=scores.get)
                    candidate = {**candidate, "refinement_source": {"iteration": source[1], "member": source[2]}}
            candidate_metadata[(str(data.get("iteration")), str(candidate.get("member")))] = candidate
    coupled = {sample_key(row): row for row in rows if row["component_name"] == "coupled"}
    metrics = list(coupled.values())
    component_rows = {(sample_key(row), row["component_name"]): row for row in rows}
    measured_scores = measured_objective(config, metrics, rows)
    phase_rows = [("Scalability", "scalability", 1)] + [
        ("Seeded balancing" if index == 0 else f"Balancing {index}", "balancing", index)
        for index in balancing_iterations
    ]
    width = max([len(candidates), *[sum(row["phase"] == phase and int(row["iteration"]) == phase_iteration for row in coupled.values()) for _, phase, phase_iteration in phase_rows]])
    workflow_axis.set(xlim=(-.32, width + .42), ylim=(-.55, workflow_rows)); workflow_axis.axis("off")
    workflow_axis.set_title("Simulations workflow and measured performance", fontsize=12, fontweight="bold", pad=16)
    positions = {}
    lineage = []
    def job_box(x, y, title, geometry, state, metric_line, footer, color, edge="none", linewidth=2):
        box = FancyBboxPatch((x + .06, y + .06), .88, .84, boxstyle="round,pad=.03", facecolor=color, edgecolor=edge, linewidth=linewidth)
        workflow_axis.add_patch(box)
        workflow_axis.text(x + .5, y + .74, title, ha="center", va="center", fontsize=7.3, fontweight="bold")
        workflow_axis.text(x + .5, y + .54, geometry, ha="center", va="center", fontsize=6.4)
        workflow_axis.text(x + .5, y + .31, state, ha="center", va="center", fontsize=6.0, color="#000000", fontweight="bold")
        workflow_axis.text(x + .5, y + .23, metric_line, ha="center", va="center", fontsize=6.3)
        strategy, separator, score = footer.partition(" · score ")
        workflow_axis.text(x + .5, y + .15, strategy, ha="center", va="center", fontsize=6.2)
        workflow_axis.text(x + .5, y + .08, f"score {score}" if separator else footer, ha="center", va="center", fontsize=6.2, fontweight=("bold" if edge != "none" else "normal"))
    def measured_box(x, y, key, row, title, metadata):
        ranks = " · ".join(f"{component.upper()} {int(component_rows[(key, component)]['nproc'])}" for component in components)
        nodes = yaml.safe_load(Path(row["packing"]).read_text(encoding="utf8"))["nodes"]
        score = measured_scores[key]
        strategy = metadata.get("strategy", "scalability")
        source = metadata.get("refinement_source") if strategy in {"local_refinement", "balance_transfer"} else None
        provenance = "resource-conserving balance transfer" if strategy == "balance_transfer" else "local rank-transfer refinement" if strategy == "local_refinement" else strategy.replace("_", " ")
        if source: provenance += f" of {source['iteration']}_{source['member']}"
        flag = " · excluded fit outlier" if key in excluded else ""
        winner = key == selected
        label = " · WINNER" if winner else flag
        edp = edp_value(row)
        edp_text = f"EDP {edp:.2e}" if edp is not None else "EDP N/A"
        job_box(x, y, title, f"{ranks}\ntotal {int(row['nproc'])} MPI\n{nodes} nodes · {nodes * config.platform.cores_per_node} cores", "Measured", f"SYPD {float(row['sypd']):.2f} · CHSY {float(row['chsy']):.1f}\nCPL {float(row['cpl_cost']):.2f} · {edp_text}", f"{provenance} · score {score:.3f}{label}", plt.cm.RdYlGn(score), "#12355b" if winner else "#c1121f" if key in excluded else "none", 3.5 if winner or key in excluded else 2)
        return source
    for row_index, (label, phase, phase_iteration) in enumerate(phase_rows):
        y = workflow_rows - 1 - row_index
        measured = {int(row["member"]): (key, row) for key, row in coupled.items() if row["phase"] == phase and int(row["iteration"]) == phase_iteration}
        row_width = max(len(measured), len(candidates) if phase == "balancing" and show_candidates else 0)
        offset = (width - row_width) / 2
        for member in range(1, row_width + 1):
            x = offset + member - 1
            box_key = (phase, str(phase_iteration), str(member))
            positions[box_key] = (x, y)
            if member in measured:
                key, row = measured[member]
                metadata = candidate_metadata.get((str(phase_iteration), str(member)), {}) if phase == "balancing" else {"strategy": "scalability"}
                if row.get("source_workflow"):
                    metadata = {"strategy": "seeded historical measurement"}
                source = measured_box(x, y, key, row, f"SIM_{phase.upper()}_{phase_iteration}_{member}" if phase == "balancing" else f"SIM_SCALABILITY_{member}", metadata)
                if source and source != {"iteration": phase_iteration, "member": member}:
                    lineage.append((box_key, ("balancing", str(source["iteration"]), str(source["member"]))))
            elif phase == "balancing" and phase_iteration == iteration and member <= len(candidates):
                candidate = candidates[member - 1]
                ranks = {name: candidate[name] for name in config.components.balanced}
                if case == "ece3-as3":
                    total_ranks = sum(ranks.values()) + sum(config.fixed_processes.values())
                else:
                    packing = build_packing(config, candidate["nodes"], ranks)
                    total_ranks = sum(packing.ranks.values())
                predicted_rates = predicted_component_sypd(config, models, ranks)
                predicted_sypd = min(predicted_rates.values())
                predicted_chsy = sum(exponential(ranks[name], *models[name][1]) for name in ranks)
                strategy = candidate.get("strategy", "global_search").replace("_", " ")
                candidate_ranks_text = " · ".join(f"{component.upper()} {candidate[component]}" for component in components)
                job_box(x, y, f"SIM_BALANCING_{iteration}_{member}", f"{candidate_ranks_text}\ntotal {total_ranks} MPI\n{candidate['nodes']} nodes · {candidate['nodes'] * config.platform.cores_per_node} cores", "Predicted", f"SYPD {predicted_sypd:.2f} · CHSY {predicted_chsy:.1f}", strategy, "#d9e7f5")
            elif phase == "balancing" and show_candidates:
                empty_ranks = " · ".join(f"{component.upper()} -" for component in components)
                job_box(x, y, f"SIM_BALANCING_{phase_iteration}_{member}", f"{empty_ranks}\ntotal - MPI\n- nodes · - cores", "Awaiting prediction", "SYPD - · CHSY -", f"awaiting LOAD_BALANCE_{phase_iteration}", "#f3f4f6", "#d1d5db")
        workflow_axis.text(-.20, y + .45, label, rotation=90, va="center", fontsize=10, weight="bold")
    for target, source in lineage:
        if source in positions:
            tx, ty = positions[target]; sx, sy = positions[source]
            workflow_axis.annotate("", xy=(tx + .5, ty + .90), xytext=(sx + .5, sy + .04), arrowprops={"arrowstyle": "-|>", "connectionstyle": "arc3,rad=.18", "color": "#1d4ed8", "lw": 2.1, "linestyle": "--"}, zorder=8)
            workflow_axis.text((sx + tx) / 2 + .03, (sy + ty) / 2 + .47, "rank-transfer refinement", ha="center", va="center", fontsize=6.5, color="#1d4ed8", fontweight="bold", bbox={"boxstyle": "round,pad=.15", "facecolor": "white", "edgecolor": "none", "alpha": .9}, zorder=9)
    arrow_x = width + .16
    workflow_axis.annotate("", xy=(arrow_x, .12), xytext=(arrow_x, workflow_rows - .12), arrowprops={"arrowstyle": "->", "color": "#6c757d", "lw": 1.2, "alpha": .7})
    workflow_axis.text(arrow_x + .07, workflow_rows / 2, "Workflow direction", rotation=90, va="center", ha="left", fontsize=8, color="#6c757d")
    for axis in [*fit_axes[0], *fit_axes[1], *([pareto_axis, allocation_axis] if show_candidates else [])]: axis.spines[["top", "right"]].set_visible(False)
    if footnote:
        workflow_axis.text(width / 2, -.25, "Prediction quality (guidance only)", ha="center", va="center", fontsize=12, fontweight="bold", color="#1f2937")
        workflow_axis.text(width / 2, -.43, footnote, ha="center", va="center", fontsize=9, color="#4b5563")
    output_index = iteration if output_index is None else output_index
    output_stem = output_stem or f"diagnostics_{output_index}"
    fig.savefig(output_dir / f"{output_stem}.png", dpi=180)
    fig.savefig(output_dir / f"{output_stem}.svg")
    plt.close(fig)

def update_balancing_processors(root: Path, iteration: int, candidates: list[dict[str, int]], config, case: CaseName = "ece4-as4") -> Path:
    """Atomically refresh pending backend job resources and AS3 rendered SIM templates."""
    if case == "ece3-as3":
        expid = root.name
        jobs_path = root / "conf" / f"jobs_{expid}.conf"
        parser = configparser.RawConfigParser(); parser.optionxform = str
        parser.read(jobs_path)
        source = root / "proj" / "auto-ecearth3" / "sources/runtime/autosubmit/ece-esm.sh"
        if not source.exists():
            raise FileNotFoundError(f"Auto-EC-Earth3 runtime script is unavailable: {source}")
        template_body = source.read_text(encoding="utf8")
        template_dir = root / "auto_lb_workflow/out/as3/templates"; template_dir.mkdir(parents=True, exist_ok=True)
        for member, candidate in enumerate(candidates, start=1):
            task = f"SIM_BALANCING_{iteration}_{member}"
            processors = candidate["nodes"] * config.platform.cores_per_node
            rendered = template_dir / f"{task}.tmpl.sh"
            body = template_body.replace("source ./ecconf.cfg\n\nconfigure", f"source ./ecconf.cfg\n\nconfigure\nexport run_dir=\"${{CURRENT_ROOTDIR}}/${{run_start_date_as}}/${{member}}/runtime_{task}\"", 1)
            rendered.write_text(f"export MY_IFS_NPROC={candidate['oifs']}\nexport MY_NEM_NPROC={candidate['nemo']}\n" + body, encoding="utf8")
            parser.set(task, "FILE", str(rendered))
            parser.set(task, "PROCESSORS", str(processors))
        temporary = jobs_path.with_suffix(".conf.tmp")
        with temporary.open("w", encoding="utf8") as stream: parser.write(stream)
        temporary.replace(jobs_path)
        return jobs_path
    expdefs = sorted((root / "conf").glob("expdef_*.yml"))
    if len(expdefs) != 1: raise ValueError("expected exactly one conf/expdef_*.yml")
    expid = yaml.safe_load(expdefs[0].read_text(encoding="utf8"))["DEFAULT"]["EXPID"]
    jobs_path = root / "conf" / f"jobs_{expid}.yml"; jobs = yaml.safe_load(jobs_path.read_text(encoding="utf8"))
    for member, candidate in enumerate(candidates, start=1):
        jobs["JOBS"][f"SIM_BALANCING_{iteration}_{member}"]["PROCESSORS"] = candidate["nodes"] * config.platform.cores_per_node
    temporary = jobs_path.with_suffix(jobs_path.suffix + ".tmp"); temporary.write_text(yaml.safe_dump(jobs, sort_keys=False), encoding="utf8"); temporary.replace(jobs_path)
    return jobs_path

def materialize_remote_groups(packing, task: str, hpc_user: str, hpc_host: str, hpc_root: str, local_dir: Path) -> None:
    if not (hpc_user and hpc_host and hpc_root):
        return
    groups = yaml.safe_dump(packing.groups, default_flow_style=True).strip()
    encoded = base64.b64encode(groups.encode()).decode()
    script = local_dir / f"{task}.sh"
    script.write_text(f"AUTOLB_GROUPS=\"$(printf %s {encoded} | base64 --decode)\"\n", encoding="utf8")
    remote_dir = f"{hpc_root}/auto_lb/packings"
    host = f"{hpc_user}@{hpc_host}"
    subprocess.run(["ssh", host, "mkdir", "-p", remote_dir], check=True)
    subprocess.run(["scp", str(script), f"{host}:{remote_dir}/{script.name}"], check=True)



def main() -> None:
    args = parse_args()
    root = args.rootdir.resolve()
    workflow = root / "auto_lb_workflow"
    spec, config, config_path = resolve_case(workflow, args.case, args.config)
    case = spec.name
    if spec.adapter == "rank-only":
        raise ValueError("use python -m src.cli.run_balancer for --case balancer")
    if args.iteration < 1 or args.iteration > config.balancing.iterations:
        raise ValueError(f"iteration must be in [1, {config.balancing.iterations}]")
    dataset = workflow / "out" / "measurements.csv"
    with dataset.open(newline="", encoding="utf8") as stream:
        rows = [{**row, "component_name": canonical_component(row["component_name"])} for row in csv.DictReader(stream)]
    regressions = outlier_members(rows, config.components.balanced)
    preliminary_models = fit_models(rows, config.components.balanced)
    excluded = residual_outliers(rows, config.components.balanced, preliminary_models)
    models = fit_models(rows, config.components.balanced, excluded)
    registry_path = workflow / "out" / "infeasible_layouts.yml"
    registry = yaml.safe_load(registry_path.read_text(encoding="utf8")) if registry_path.exists() else {"layouts": []}
    infeasible = {
        (int(item["nodes"]), *(int(item[component]) for component in config.components.balanced))
        for item in registry.get("layouts", [])
        if all(component in item for component in config.components.balanced)
    }
    candidates = select_candidates(config, models, rows, excluded, infeasible, case)
    write_diagnostics(workflow, rows, candidates, models, random_candidate_space(config, models, config.balancing.optimizer_samples, case, rows), excluded, args.iteration, config, case=case)
    packing_dir = workflow / "out" / ("as3" if case == "ece3-as3" else "autosubmit") / "packings"
    result = []
    for member, candidate in enumerate(candidates, start=1):
        nodes = candidate["nodes"]
        ranks = {name: candidate[name] for name in config.components.balanced}
        if case == "ece3-as3":
            packing = raw_allocation(config, nodes, ranks)
            path = packing_dir / f"balancing_{args.iteration}_{member}.yml"
            path.parent.mkdir(parents=True, exist_ok=True)
            write_raw_allocation(path, packing)
        else:
            packing = build_packing(config, nodes, ranks)
            path = packing_dir / f"balancing_{args.iteration}_{member}.yml"
            path.parent.mkdir(parents=True, exist_ok=True)
            write_packing(path, packing)
            materialize_remote_groups(packing, f"SIM_BALANCING_{args.iteration}_{member}", args.hpc_user, args.hpc_host, args.hpc_root, packing_dir)
        predicted_sypd = min(amdahl(ranks[name], *models[name][0]) for name in ranks)
        predicted_chsy = sum(exponential(ranks[name], *models[name][1]) for name in ranks)
        predicted_cpl_cost = None
        predictions = {
            name: {
                "sypd": float(amdahl(ranks[name], *models[name][0])),
                "chsy": float(exponential(ranks[name], *models[name][1])),
                "cpl_cost": None,
            }
            for name in config.components.balanced
        }
        predictions["coupled"] = {"sypd": float(predicted_sypd), "chsy": float(predicted_chsy), "cpl_cost": None}
        result.append({"member": member, "strategy": candidate.get("strategy", "global_search"),
                       "predicted_score": candidate["predicted_score"],
                       "predicted_balance_ratio": candidate["predicted_balance_ratio"],
                       "balance_target_met": candidate["balance_target_met"],
                       "balance_step": candidate.get("balance_step"),
                       "refinement_source": candidate.get("refinement_source"),
                       "nodes": nodes, "ranks": ranks, "packing": str(path), "predictions": predictions, "predicted_coupled_sypd": float(predicted_sypd), "predicted_coupled_chsy": float(predicted_chsy), "predicted_cpl_cost": None})
    output = workflow / "out" / f"candidates_{args.iteration}.yml"
    output.write_text(yaml.safe_dump({"case": case, "config": str(config_path), "iteration": args.iteration, "candidates": result}, sort_keys=False), encoding="utf8")
    jobs_path = update_balancing_processors(root, args.iteration, candidates, config, case)
    audit = {
        "case": case,
        "config": str(config_path),
        "iteration": args.iteration,
        "samples": len({sample_key(row) for row in rows}),
        "component_rows": {name: sum(row["component_name"] == name for row in rows) for name in config.components.balanced},
        "joint_scaling_regressions": [dict(zip(("phase", "iteration", "member", "chunk"), key)) for key in sorted(regressions)],
        "excluded_fit_outliers": [dict(zip(("phase", "iteration", "member", "chunk"), key)) for key in sorted(excluded)],
        "fit_parameters": {name: {"sypd_amdahl": [float(value) for value in values[0]], "chsy_exponential": [float(value) for value in values[1]]} for name, values in models.items()},
        "candidate_minimum_rank_distance": config.balancing.minimum_candidate_rank_distance,
        "candidates": result,
        "autosubmit_jobs": str(jobs_path),
        "note": "Coupled rows are retained for diagnostics and final ranking; component models use only their matching component rows.",
    }
    (workflow / "out" / f"lb_audit_{args.iteration}.yml").write_text(yaml.safe_dump(audit, sort_keys=False), encoding="utf8")
    print(yaml.safe_dump(audit, sort_keys=False), end="")
    print(f"Generated {len(result)} packable candidates for iteration {args.iteration}")


if __name__ == "__main__":
    main()
