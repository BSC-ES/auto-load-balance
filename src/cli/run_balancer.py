"""Analyze an existing AutoLB dataset without submitting simulations."""
from __future__ import annotations

import argparse
import csv
import hashlib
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
    physical_bounds = full_physical_rank_bounds(config, spec.name)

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
        "best_measured": {
            "sample": list(sample_key(best)),
            "coupled_sypd": float(best["sypd"]),
            "coupled_chsy": float(best["chsy"]),
            "energy_delay_product": {
                "value": edp_value(best),
                "status": best.get("edp_status", "N/A: Slurm energy unavailable"),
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
