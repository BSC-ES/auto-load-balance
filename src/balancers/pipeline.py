"""Shared analysis stages and method dispatch with explicit backend search policies."""
from __future__ import annotations

import itertools
import math
from dataclasses import dataclass
from pathlib import Path

from .function_fit import (
    amdahl, fit_models, residual_outliers, sample_key,
    predicted_component_sypd, full_physical_rank_bounds, minimum_packing,
    score_rank_allocations, measured_rank_layouts, component_sypd_balance,
    rank_distance, select_candidates, PackingError, search_cache,
    predict_performance, prediction_metadata,
)
from .prediction import fit_coupling_overheads

EXHAUSTIVE_GRID_LIMIT = 20_000


@dataclass
class Analysis:
    models: dict
    excluded: set
    candidates: list
    search: dict
    outlier_filter_status: str = "applied"
    bounds: dict | None = None


def analyze_measurements(config, rows, case, *, infeasible=None, residual_filter=residual_outliers, propose=True, min_max_steps=None):
    """Fit/filter/refit once and dispatch the existing proposal policy.

    Only standalone analysis has exact-flat/support safeguards and exhaustive
    small-domain search. Both paths use the shared coupled prediction policy.
    """
    if config.balancing.method == "min_max":
        from .min_max import select_candidates as min_max_candidates
        with search_cache():
            candidates = min_max_candidates(config, rows, case, infeasible, steps=min_max_steps) if propose else []
            if propose and case in {"ece3-as3", "ece4-as4"} and len(candidates) != config.balancing.members:
                raise ValueError("min_max did not produce enough novel feasible transfers; reduce balancing.members or inspect convergence and packing constraints")
            bounds = full_physical_rank_bounds(config, case) if propose else None
        return Analysis({}, set(), candidates,
                        {"method": "min_max", "optimality": "local coupling-cost heuristic; no global optimum guarantee",
                         "status": "complete" if len(candidates) == config.balancing.members else "insufficient novel transfers in halving search"},
                        "not applied: min_max uses measured coupling cost", bounds)
    models = fit_models(rows, config.components.balanced)
    excluded = residual_filter(rows, config.components.balanced, models)
    status = "applied"
    if case == "balancer" and propose and any(
        len({row["nproc"] for row in rows if row["component_name"] == name and sample_key(row) not in excluded}) < 3
        for name in config.components.balanced
    ):
        excluded = set()
        status = "retained all samples: filtering would leave fewer than three distinct ranks"
    models = fit_models(rows, config.components.balanced, excluded)
    if case == "balancer" and propose:
        for name in config.components.balanced:
            support = [row for row in rows if row["component_name"] == name and sample_key(row) not in excluded]
            sypd = {float(row["sypd"]) for row in support}
            chsy = {float(row["chsy"]) for row in support}
            models[name] = ((next(iter(sypd)), 0., 0.) if len(sypd) == 1 else models[name][0],
                            (next(iter(chsy)), 0.) if len(chsy) == 1 else models[name][1])
    if config.balancing.prediction_model == "coupling_aware":
        models = fit_coupling_overheads(models, rows, config.components.balanced, excluded)
    if not propose:
        return Analysis(models, excluded, [], {}, status)
    with search_cache():
        bounds = full_physical_rank_bounds(config, case)
        if case == "balancer":
            candidates, search = propose_candidates(config, models, rows, excluded, case)
        else:
            candidates = select_candidates(config, models, rows, infeasible, case)
            search = {"method": "seeded_random_search", "optimality": "heuristic; no global optimum guarantee"}
    return Analysis(models, excluded, candidates, search, status, bounds)


def analyze_scriptengine_round(config, rows, iteration, min_max_steps=None):
    """Use the scalability fit first, then optionally refine measured layouts."""
    if iteration > 1 and config.balancing.refinement == "measured_transfer":
        from .measured_transfer import select_candidates
        return Analysis({}, set(), select_candidates(config, rows), {"method": "measured_transfer"},
                        "not applied: measured transfer does not fit")
    case = getattr(config, "_case", None) or "ece4-scriptengine"
    if min_max_steps is not None:
        return analyze_measurements(config, rows, case, min_max_steps=min_max_steps)
    return analyze_measurements(config, rows, case)


def propose_candidates(config, models, rows, excluded, case):
    """Preserve standalone exhaustive search and its heuristic large-domain fallback."""
    bounds = full_physical_rank_bounds(config, case)
    components = config.components.balanced
    domains = [range(bounds[name][0] + bounds[name][0] % 2, bounds[name][1] + 1, 2) for name in components]
    grid_size = math.prod(len(domain) for domain in domains)
    if grid_size > EXHAUSTIVE_GRID_LIMIT:
        candidates = select_candidates(config, models, rows, case=case)
        return candidates, {"method": "seeded_random_search", "rank_grid_size": grid_size,
                            "optimality": "heuristic; no global optimum guarantee"}
    packed = []
    for values in itertools.product(*domains):
        ranks = dict(zip(components, values))
        try:
            packing = minimum_packing(config, ranks, case)
        except PackingError:
            continue
        packed.append({"nodes": packing.nodes, **ranks, "strategy": "exhaustive_search"})
    ranked = score_rank_allocations(config, models, packed)
    historical = measured_rank_layouts(rows, components)
    available = [(score, allocation, component_sypd_balance(predicted_component_sypd(config, models, allocation)))
                 for score, allocation in ranked
                 if all(rank_distance(allocation, old, components) >= max(config.balancing.minimum_candidate_rank_distance, 1e-12)
                        for old in historical)]
    target = config.balancing.balance_target_sypd_ratio
    balanced = [item for item in available if item[2] >= target]
    fallback = [item for item in available if item[2] < target]
    selected = []
    ordered = available if config.balancing.prediction_model == "coupling_aware" else [*balanced, *fallback]
    for score, allocation, balance in ordered:
        if any(rank_distance(allocation, old, components) < max(config.balancing.minimum_candidate_rank_distance, 1e-12)
               for old in selected):
            continue
        selected.append({**allocation, "predicted_score": float(score),
                         "predicted_balance_ratio": float(balance), "balance_target_met": balance >= target})
        if len(selected) == config.balancing.members:
            break
    return selected, {"method": "exhaustive_search", "rank_grid_size": grid_size,
                      "evaluated_feasible_layouts": len(packed), "novel_feasible_layouts": len(available),
                      "optimality": "first proposal is model-optimal under the configured objective/novelty policy; not a measured optimum",
                      "status": "complete" if len(selected) == config.balancing.members else "feasible novel domain exhausted"}


def candidate_record(config, models, candidate, member, packing: Path) -> dict:
    """One machine-readable prediction record used by orchestration adapters."""
    ranks = {name: int(candidate[name]) for name in config.components.balanced}
    if models:
        performance = predict_performance(config, models, ranks)
        predictions = {**performance["components"], "coupled": performance["coupled"]}
    else:
        predictions = {name: {"sypd": None, "chsy": None, "cpl_cost": None} for name in [*ranks, "coupled"]}
    coupled = predictions["coupled"]
    return {"member": member, "strategy": candidate.get("strategy", "global_search"),
            "refinement_source": candidate.get("refinement_source"), "balance_step": candidate.get("balance_step"),
            "predicted_score": candidate["predicted_score"],
            "predicted_balance_ratio": candidate["predicted_balance_ratio"],
            "balance_target_met": candidate["balance_target_met"], "nodes": int(candidate["nodes"]),
            "ranks": ranks, "packing": str(packing), "predictions": predictions,
            "predicted_coupled_sypd": coupled["sypd"], "predicted_coupled_chsy": coupled["chsy"],
            "predicted_cpl_cost": coupled["cpl_cost"],
            "prediction_model": prediction_metadata(config, models) if models else None}


def fit_diagnostics(config, rows, models, excluded):
    if not models:
        return {}
    result = {}
    for name in config.components.balanced:
        support = [row for row in rows if row["component_name"] == name and sample_key(row) not in excluded]
        measured = [float(row["sypd"]) for row in support]
        predicted = [float(amdahl(int(row["nproc"]), *models[name][0])) for row in support]
        rms = math.sqrt(sum((actual - fitted)**2 for actual, fitted in zip(measured, predicted)) / len(support)) / (sum(measured) / len(support))
        result[name] = {"distinct_ranks": len({row["nproc"] for row in support}),
                        "observed_rank_range": [min(int(row["nproc"]) for row in support), max(int(row["nproc"]) for row in support)],
                        "sypd_relative_rms": rms,
                        "status": "poor fit: predictions require validation" if rms > .1 else "fit residual check passed; not an extrapolation guarantee"}
    return result
