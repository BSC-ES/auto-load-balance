"""Analyze an existing AutoLB dataset without submitting simulations."""
from __future__ import annotations

import argparse
import csv
import hashlib
import itertools
import math
from pathlib import Path

import yaml

from ..config.cases import CASE_NAMES, resolve_case
from ..metrics.dataset import canonical_component
from ..metrics.edp import EDP_POLICY, EDP_UNIT, edp_value
from .run_load_balancer_autosubmit import (
    component_cost,
    full_physical_rank_bounds,
    component_sypd_balance,
    exponential,
    fit_models,
    measured_component_balance,
    measured_objective,
    predicted_component_sypd,
    residual_outliers,
    measured_rank_layouts,
    minimum_packing,
    rank_distance,
    score_rank_allocations,
    sample_key,
    select_candidates,
)
from ..packing import PackingError, build_packing


EXHAUSTIVE_GRID_LIMIT = 20_000


def read_measurements(dataset: Path, components: list[str]) -> list[dict[str, str]]:
    """Reject malformed/incomplete measurements before fitting or writing output."""
    required = {"phase", "iteration", "member", "chunk", "component_name", "nproc", "sypd", "chsy"}
    with dataset.open(newline="", encoding="utf8") as stream:
        reader = csv.DictReader(stream)
        missing = required - set(reader.fieldnames or [])
        if missing:
            raise ValueError(f"missing required dataset columns: {', '.join(sorted(missing))}")
        rows = list(reader)
    if not rows:
        raise ValueError("measurement dataset is empty")
    grouped = {}
    for row in rows:
        if not isinstance(row["component_name"], str) or not row["component_name"].strip():
            raise ValueError("invalid measured component_name")
        row["component_name"] = canonical_component(row["component_name"])
        for name in ("nproc", "sypd", "chsy"):
            try:
                value = float(row[name])
            except (TypeError, ValueError):
                raise ValueError(f"invalid measured {name}: {row[name]!r}") from None
            if not math.isfinite(value) or value <= 0 or (name == "nproc" and not value.is_integer()):
                raise ValueError(f"invalid measured {name}: {row[name]!r}")
        row["nproc"] = str(int(float(row["nproc"])))
        for name in ("iteration", "member", "chunk"):
            if not str(row[name]).isdigit() or int(row[name]) < 1:
                raise ValueError(f"invalid measured {name}: {row[name]!r}")
        if row["phase"] not in {"scalability", "balancing"}:
            raise ValueError(f"invalid measured phase: {row['phase']!r}")
        sample = grouped.setdefault(sample_key(row), set())
        if row["component_name"] in sample:
            raise ValueError(f"duplicate component measurement for {sample_key(row)}")
        sample.add(row["component_name"])
    for key, names in grouped.items():
        if not {*components, "coupled"}.issubset(names):
            raise ValueError(f"incomplete measured sample {key}: requires balanced components and coupled")
    return rows


def propose_candidates(config, models, rows, excluded, case):
    """Exhaust small rank grids; keep larger analyses explicitly heuristic."""
    bounds = full_physical_rank_bounds(config, case)
    components = config.components.balanced
    domains = [range(bounds[name][0] + bounds[name][0] % 2, bounds[name][1] + 1, 2) for name in components]
    grid_size = math.prod(len(domain) for domain in domains)
    if grid_size > EXHAUSTIVE_GRID_LIMIT:
        candidates = select_candidates(config, models, rows, excluded, case=case)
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
    for score, allocation, balance in [*balanced, *fallback]:
        if any(rank_distance(allocation, old, components) < max(config.balancing.minimum_candidate_rank_distance, 1e-12)
               for old in selected):
            continue
        selected.append({**allocation, "predicted_score": float(score),
                         "predicted_balance_ratio": float(balance), "balance_target_met": balance >= target})
        if len(selected) == config.balancing.members:
            break
    return selected, {"method": "exhaustive_search", "rank_grid_size": grid_size,
                      "evaluated_feasible_layouts": len(packed), "novel_feasible_layouts": len(available),
                      "optimality": "first proposal is model-optimal under the target/novelty policy; not a measured optimum",
                      "status": "complete" if len(selected) == config.balancing.members else "feasible novel domain exhausted"}


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--case", required=True, choices=CASE_NAMES)
    parser.add_argument("--config", required=True, type=Path)
    parser.add_argument("--dataset", required=True, type=Path)
    parser.add_argument("--output-dir", required=True, type=Path)
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    if args.case != "balancer":
        raise ValueError("run_balancer only supports --case balancer")
    dataset = args.dataset.resolve()
    config_path = args.config.resolve()
    if (args.output_dir / "analysis.yml").resolve() in {dataset, config_path}:
        raise ValueError("analysis output must not replace an input file")
    spec, config, _ = resolve_case(Path.cwd(), args.case, config_path)
    rows = read_measurements(dataset, config.components.balanced)
    preliminary = fit_models(rows, config.components.balanced)
    excluded = residual_outliers(rows, config.components.balanced, preliminary)
    outlier_filter_status = "applied"
    if any(len({row["nproc"] for row in rows if row["component_name"] == component and sample_key(row) not in excluded}) < 3
           for component in config.components.balanced):
        excluded = set()
        outlier_filter_status = "retained all samples: filtering would leave fewer than three distinct ranks"
    models = fit_models(rows, config.components.balanced, excluded)
    # Exact flat curves must not acquire fictitious slope from fit tolerances.
    for component in config.components.balanced:
        support = [row for row in rows if row["component_name"] == component and sample_key(row) not in excluded]
        sypd = {float(row["sypd"]) for row in support}
        chsy = {float(row["chsy"]) for row in support}
        models[component] = ((next(iter(sypd)), 0., 0.) if len(sypd) == 1 else models[component][0],
                             (next(iter(chsy)), 0.) if len(chsy) == 1 else models[component][1])
    candidates, search = propose_candidates(config, models, rows, excluded, spec.name)

    physical_bounds = full_physical_rank_bounds(config, spec.name)

    component_balance = measured_component_balance(rows, config.components.balanced)
    coupled = [row for row in rows if row["component_name"] == "coupled"]
    scores = measured_objective(config, coupled, rows)
    balance_enforced = config.balancing.balance_weight > 0
    eligible = [row for row in coupled if component_balance.get(sample_key(row), 0.0) >= config.balancing.balance_target_sypd_ratio] if balance_enforced else []
    best = min((eligible or coupled) if balance_enforced else coupled,
               key=lambda row: (-scores[sample_key(row)], -float(row["sypd"]), float(row["chsy"]), sample_key(row)))
    best_components = {
        component: next(
            row for row in rows
            if sample_key(row) == sample_key(best) and row["component_name"] == component
        )
        for component in config.components.balanced
    }

    proposed = []
    for candidate in candidates:
        ranks = {component: int(candidate[component]) for component in config.components.balanced}
        component_sypd = predicted_component_sypd(config, models, ranks)
        packing = build_packing(config, int(candidate["nodes"]), ranks)
        proposed.append({
            "strategy": candidate["strategy"],
            "refinement_source": candidate.get("refinement_source"),
            "balance_step": candidate.get("balance_step"),
            "nodes": int(candidate["nodes"]),
            "ranks": ranks,
            "cores": {component: ranks[component] * component_cost(config, component, spec.name) for component in ranks},
            "idle_cores": packing.idle_cores,
            "predicted_score": candidate["predicted_score"],
            "predicted_component_sypd": component_sypd,
            "predicted_coupled_sypd": min(component_sypd.values()),
            "predicted_chsy": float(sum(exponential(ranks[component], *models[component][1]) for component in ranks)),
            "predicted_balance_ratio": component_sypd_balance(component_sypd),
            "balance_target_met": candidate["balance_target_met"],
        })

    fit_validation = {}
    for component in config.components.balanced:
        support = [row for row in rows if row["component_name"] == component and sample_key(row) not in excluded]
        measured = [float(row["sypd"]) for row in support]
        predicted = [predicted_component_sypd(config, models, {name: int(row["nproc"]) for name in config.components.balanced})[component]
                     for row in support]
        relative_rms = math.sqrt(sum((actual - fitted)**2 for actual, fitted in zip(measured, predicted)) / len(support)) / (sum(measured) / len(support))
        fit_validation[component] = {"distinct_ranks": len({row["nproc"] for row in support}),
                                     "observed_rank_range": [min(int(row["nproc"]) for row in support), max(int(row["nproc"]) for row in support)],
                                     "sypd_relative_rms": relative_rms,
                                     "status": "poor fit: predictions require validation" if relative_rms > .1 else "fit residual check passed; not an extrapolation guarantee"}
    source_digest = hashlib.sha256(dataset.read_bytes()).hexdigest()
    output = {
        "case": spec.name,
        "mode": "read_only",
        "dataset": str(dataset),
        "dataset_sha256": source_digest,
        "balance_policy": {
            "metric": "min(component SYPD) / max(component SYPD)",
            "target": config.balancing.balance_target_sypd_ratio,
            "weight": config.balancing.balance_weight,
            "enforced": balance_enforced,
        },
        "selection_policy": {
            "tts": config.balancing.tts,
            "ets": config.ets,
            "candidate_balance_target": config.balancing.balance_target_sypd_ratio,
            "minimum_candidate_rank_distance": config.balancing.minimum_candidate_rank_distance,
        },
        "physical_rank_ranges": {
            component: {"min": bounds[0], "max": bounds[1]}
            for component, bounds in physical_bounds.items()
        },
        "excluded_fit_outliers": [list(key) for key in sorted(excluded)],
        "outlier_filter_status": outlier_filter_status,
        "fit_models": {component: {"sypd": [float(value) for value in parameters[0]],
                                    "chsy": [float(value) for value in parameters[1]]}
                       for component, parameters in models.items()},
        "fit_validation": fit_validation,
        "candidate_search": search,
        "prediction_limitations": "Amdahl+contention cannot represent arbitrary multiple peaks or abrupt regressions; proposals require coupled measurements",
        "measured_tie_policy": "objective, then higher SYPD, lower CHSY, stable sample identity",
        "best_measured": {
            "sample": list(sample_key(best)),
            "coupled_sypd": float(best["sypd"]),
            "coupled_chsy": float(best["chsy"]),
            "energy_delay_product": {
                "value": edp_value(best),
                "status": best.get("edp_status", "N/A: energy unavailable"),
                "unit": EDP_UNIT,
            },
            "component_ranks": {component: int(row["nproc"]) for component, row in best_components.items()},
            "component_sypd": {component: float(row["sypd"]) for component, row in best_components.items()},
            "component_balance_ratio": component_balance.get(sample_key(best), 0.0),
            "objective": scores[sample_key(best)],
            "balance_target_met": sample_key(best) in component_balance and component_balance[sample_key(best)] >= config.balancing.balance_target_sypd_ratio,
        },
        "measured_balance_converged": bool(eligible) if balance_enforced else None,
        "energy_delay_product": {
            "unit": EDP_UNIT,
            "selection_use": EDP_POLICY,
            "available": any(edp_value(row) is not None for row in coupled),
        },
        "candidates": proposed,
    }
    args.output_dir.mkdir(parents=True, exist_ok=True)
    path = args.output_dir / "analysis.yml"
    path.write_text(yaml.safe_dump(output, sort_keys=False), encoding="utf8")
    print(f"Wrote read-only balancer analysis: {path}")


if __name__ == "__main__":
    main()
