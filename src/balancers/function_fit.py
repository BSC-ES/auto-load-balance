"""Shared fitting, scoring and packing policies for all AutoLB integrations."""
from __future__ import annotations

import math
import random
from contextlib import contextmanager
from contextvars import ContextVar
from pathlib import Path

import numpy as np
import yaml

from ..config.cases import CaseName
from ..packing import PackingError, build_packing as _build_packing

SampleKey = tuple[str, str, str, str]
_SEARCH_CACHE: ContextVar[dict | None] = ContextVar("autolb_search_cache", default=None)


@contextmanager
def search_cache():
    """Bound memoization to one analysis; concurrent studies never share it."""
    token = _SEARCH_CACHE.set({})
    try:
        yield
    finally:
        _SEARCH_CACHE.reset(token)


def _packing_key(config):
    rules = config.packing_rules
    return (tuple(config.components.balanced), config.platform.cores_per_node,
            tuple(sorted(config.component_nthreads.items())),
            rules.layout if rules else None,
            tuple(sorted(rules.per_node.items())) if rules else (),
            tuple(sorted(rules.once.items())) if rules else (),
            tuple(sorted(config.fixed_processes.items())))


def build_packing(config, nodes, ranks=None):
    cache = _SEARCH_CACHE.get()
    if cache is None:
        return _build_packing(config, nodes, ranks)
    key = (_packing_key(config), nodes, tuple(sorted(ranks.items())) if ranks is not None else None)
    if key not in cache:
        try:
            cache[key] = _build_packing(config, nodes, ranks)
        except PackingError as exc:
            cache[key] = str(exc)
    result = cache[key]
    if isinstance(result, str):
        raise PackingError(result)
    return result

def amdahl(n: float, ymax: float, parallel: float, contention: float) -> float:
    return ymax / ((1 - parallel) + parallel / n + contention * (n - 1))

def exponential(n: float, coefficient: float, exponent: float) -> float:
    return coefficient * np.exp(exponent * n)

def component_cost(config, component: str, case: CaseName) -> int:
    if case == "ece3-as3":
        return 1
    return config.threads_for(component)

def raw_max_rank(config) -> int:
    return max(1, config.scalability.max_nodes * config.platform.cores_per_node - sum(config.fixed_processes.values()) - 1)

def sample_key(row: dict[str, str]) -> SampleKey:
    """Identity of one measured run; member numbers repeat across phases."""
    return tuple(str(row[name]) for name in ("phase", "iteration", "member", "chunk"))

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
    cache = _SEARCH_CACHE.get()
    key = ("bounds", _packing_key(config), config.scalability.min_nodes, config.scalability.max_nodes, case)
    if cache is not None and key in cache:
        return dict(cache[key])
    physical = physical_rank_upper_bounds(config, lower_bounds, case)
    bounds = {name: (lower_bounds[name], physical[name]) for name in components}
    if cache is not None:
        cache[key] = bounds
    return dict(bounds)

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

def predicted_component_chsy(config, models, component, ranks):
    if config.balancing.prediction_model == "ideal_bottleneck":
        return exponential(ranks, *models[component][1])
    return ranks * config.threads_for(component) * 24 / amdahl(ranks, *models[component][0])


def prediction_metadata(config, models):
    return {
        "model": config.balancing.prediction_model,
        "coupling_seconds_per_simulated_day": getattr(models, "coupling_overheads", {}),
        "calibration": getattr(models, "coupling_support", {}),
        "core_scope": "balanced components only; auxiliary and idle cores excluded",
    }


def predict_performance(config, models, allocation):
    """One coupled predictor shared by scoring, persisted records and diagnostics."""
    speeds = predicted_component_sypd(config, models, allocation)
    if config.balancing.prediction_model == "ideal_bottleneck":
        components = {
            name: {"sypd": speed, "chsy": float(exponential(allocation[name], *models[name][1])), "cpl_cost": None}
            for name, speed in speeds.items()
        }
        return {"components": components,
                "coupled": {"sypd": min(speeds.values()), "chsy": sum(item["chsy"] for item in components.values()), "cpl_cost": None}}
    from .prediction import elapsed_prediction
    cores = {name: int(allocation[name]) * config.threads_for(name) for name in speeds}
    return elapsed_prediction(speeds, cores, getattr(models, "coupling_overheads", {}))


def balanced_ranks_are_even(config, allocation: dict[str, int]) -> bool:
    """Return whether every balanced component uses an even MPI rank count."""
    return all(int(allocation[component]) % 2 == 0 for component in config.components.balanced)

def score_rank_allocations(config, models, allocations: list[dict[str, int]],
                           rows: list[dict[str, str]] | None = None) -> list[tuple[float, dict[str, int]]]:
    """Score allocations by TTS/ETS performance and optional component balance."""
    if not allocations:
        return []
    metrics = []
    for allocation in allocations:
        ranks = {name: allocation[name] for name in config.components.balanced}
        component_sypd = predicted_component_sypd(config, models, ranks)
        coupled = predict_performance(config, models, ranks)["coupled"]
        sypd, chsy = coupled["sypd"], coupled["chsy"]
        balance = component_sypd_balance(component_sypd)
        metrics.append((allocation, sypd, chsy, balance))
    sypd_bounds = min(item[1] for item in metrics), max(item[1] for item in metrics)
    chsy_bounds = min(item[2] for item in metrics), max(item[2] for item in metrics)
    if rows and config.balancing.refinement == "measured_transfer":
        coupled = [row for row in rows if row["component_name"] == "coupled"]
        if coupled:
            speeds = [float(row["sypd"]) for row in coupled]
            costs = [float(row["chsy"]) for row in coupled]
            if min(speeds) != max(speeds) and min(costs) != max(costs):
                sypd_bounds = min(speeds), max(speeds)
                chsy_bounds = min(costs), max(costs)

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
    """Retain balance-target priority only for historical reproduction."""
    if config.balancing.prediction_model == "coupling_aware":
        return ranked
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
    score_args = (rows,) if config.balancing.refinement == "measured_transfer" else ()
    ranked = prioritize_predicted_balance(config, models, score_rank_allocations(config, models, raw, *score_args))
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
    if not models:
        return []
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
            coupled = predict_performance(config, models, allocation)["coupled"]
            evaluated.append(({"nodes": nodes, **allocation}, coupled["sypd"], coupled["chsy"]))
            continue
        try:
            packing = minimum_packing(config, allocation, case)
        except PackingError:
            continue
        coupled = predict_performance(config, models, allocation)["coupled"]
        evaluated.append(({"nodes": packing.nodes, **allocation}, coupled["sypd"], coupled["chsy"]))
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
    score_args = (rows,) if config.balancing.refinement == "measured_transfer" else ()
    return score_rank_allocations(config, models, pack_rank_candidates(config, models, requested, case, upper_bounds, rows), *score_args)

def select_candidates(config, models, rows: list[dict[str, str]], excluded: set[SampleKey],
                      infeasible: set[tuple[int, ...]] | None = None, case: CaseName = "ece4-as4") -> list[dict[str, int]]:
    """Select coupled-objective, rank-distinct candidates without remeasuring layouts."""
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
        ordered = scored if config.balancing.prediction_model == "coupling_aware" else [*eligible, *fallback]
        for score, candidate, balance in ordered:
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
