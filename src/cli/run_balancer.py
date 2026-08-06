"""Analyze an existing AutoLB dataset without submitting simulations."""
from __future__ import annotations

import argparse
import csv
import hashlib
from pathlib import Path

import yaml

from ..config.cases import CASE_NAMES, resolve_case
from ..metrics.dataset import canonical_component
from .run_load_balancer_autosubmit import (
    component_cost,
    component_rank_bounds,
    component_sypd_balance,
    exponential,
    fit_models,
    measured_component_balance,
    measured_objective,
    predicted_component_sypd,
    residual_outliers,
    sample_key,
    select_candidates,
)
from ..packing import build_packing


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--case", required=True, choices=CASE_NAMES)
    parser.add_argument("--config", required=True, type=Path)
    parser.add_argument("--dataset", required=True, type=Path)
    parser.add_argument("--output-dir", required=True, type=Path)
    return parser.parse_args()


def observed_rank_ranges(rows: list[dict[str, str]], components: list[str]) -> dict[str, dict[str, int]]:
    return {
        component: {
            "min": min(int(row["nproc"]) for row in rows if row["component_name"] == component),
            "max": max(int(row["nproc"]) for row in rows if row["component_name"] == component),
        }
        for component in components
    }


def extrapolation(candidate: dict[str, int], ranges: dict[str, dict[str, int]], components: list[str]) -> dict[str, dict[str, int]]:
    return {
        component: {
            "below_observed": max(0, ranges[component]["min"] - int(candidate[component])),
            "above_observed": max(0, int(candidate[component]) - ranges[component]["max"]),
        }
        for component in components
    }


def main() -> None:
    args = parse_args()
    if args.case != "balancer":
        raise ValueError("run_balancer only supports --case balancer")
    dataset = args.dataset.resolve()
    config_path = args.config.resolve()
    spec, config, _ = resolve_case(Path.cwd(), args.case, config_path)
    with dataset.open(newline="", encoding="utf8") as stream:
        rows = [{**row, "component_name": canonical_component(row["component_name"])} for row in csv.DictReader(stream)]
    preliminary = fit_models(rows, config.components.balanced)
    excluded = residual_outliers(rows, config.components.balanced, preliminary)
    models = fit_models(rows, config.components.balanced, excluded)
    candidates = select_candidates(config, models, rows, excluded, case=spec.name)
    ranges = observed_rank_ranges(rows, config.components.balanced)
    global_bounds = component_rank_bounds(config, rows, models, spec.name)

    component_balance = measured_component_balance(rows, config.components.balanced)
    coupled = [row for row in rows if row["component_name"] == "coupled"]
    scores = measured_objective(config, coupled, rows)
    balance_enforced = config.balancing.balance_weight > 0
    eligible = [row for row in coupled if component_balance.get(sample_key(row), 0.0) >= config.balancing.balance_target_sypd_ratio] if balance_enforced else []
    best = max((eligible or coupled) if balance_enforced else coupled, key=lambda row: scores[sample_key(row)])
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
            "rank_extrapolation": extrapolation(candidate, ranges, config.components.balanced),
        })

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
        "observed_rank_ranges": ranges,
        "rank_exploration": config.balancing.rank_exploration,
        "bounded_global_rank_ranges": {
            component: {"min": bounds[0], "max": bounds[1]}
            for component, bounds in global_bounds.items()
        },
        "excluded_fit_outliers": [list(key) for key in sorted(excluded)],
        "best_measured": {
            "sample": list(sample_key(best)),
            "coupled_sypd": float(best["sypd"]),
            "coupled_chsy": float(best["chsy"]),
            "component_ranks": {component: int(row["nproc"]) for component, row in best_components.items()},
            "component_sypd": {component: float(row["sypd"]) for component, row in best_components.items()},
            "component_balance_ratio": component_balance.get(sample_key(best), 0.0),
            "objective": scores[sample_key(best)],
            "balance_target_met": sample_key(best) in component_balance and component_balance[sample_key(best)] >= config.balancing.balance_target_sypd_ratio,
        },
        "measured_balance_converged": bool(eligible) if balance_enforced else None,
        "candidates": proposed,
    }
    args.output_dir.mkdir(parents=True, exist_ok=True)
    path = args.output_dir / "analysis.yml"
    path.write_text(yaml.safe_dump(output, sort_keys=False), encoding="utf8")
    print(f"Wrote read-only balancer analysis: {path}")


if __name__ == "__main__":
    main()
