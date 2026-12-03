"""Analyze an existing AutoLB dataset without submitting simulations."""
from __future__ import annotations

import argparse
import hashlib
from pathlib import Path

import yaml

from ..config.cases import CASE_NAMES, resolve_case
from ..config.config_manager import ConfigManager
from ..metrics.dataset import canonical_component as canonical_component
from ..metrics.edp import EDP_POLICY, EDP_UNIT, edp_value
from ..metrics.validation import read_measurements
from ..balancers.pipeline import analyze_measurements, fit_diagnostics
from ..balancers.pipeline import propose_candidates as propose_candidates, EXHAUSTIVE_GRID_LIMIT as EXHAUSTIVE_GRID_LIMIT
from ..balancers.function_fit import (
    component_cost,
    component_sypd_balance,
    predict_performance,
    prediction_metadata,
    measured_component_balance,
    measured_objective,
    predicted_component_sypd,
    residual_outliers,
    sample_key,
)
from ..packing import PackingError as PackingError, build_packing
from ..balancers import function_fit as _core


def __getattr__(name):
    if name.startswith("_"):
        raise AttributeError(name)
    return getattr(_core, name)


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
    if any((args.output_dir / name).resolve() in {dataset, config_path}
           for name in ("analysis.yml", "config.resolved.yml", "config.provenance.yml")):
        raise ValueError("analysis output must not replace an input file")
    spec, config, _ = resolve_case(Path.cwd(), args.case, config_path)
    rows = read_measurements(dataset, config.components.balanced)
    analysis = analyze_measurements(config, rows, spec.name, residual_filter=residual_outliers)
    models, excluded = analysis.models, analysis.excluded
    candidates, search = analysis.candidates, analysis.search
    outlier_filter_status = analysis.outlier_filter_status

    physical_bounds = analysis.bounds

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
        component_sypd = predicted_component_sypd(config, models, ranks) if models else {name: None for name in ranks}
        packing = build_packing(config, int(candidate["nodes"]), ranks)
        coupled_prediction = predict_performance(config, models, ranks)["coupled"] if models else {}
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
            "predicted_coupled_sypd": coupled_prediction.get("sypd"),
            "predicted_chsy": coupled_prediction.get("chsy"),
            "predicted_cpl_cost": coupled_prediction.get("cpl_cost"),
            "predicted_balance_ratio": component_sypd_balance(component_sypd) if models else None,
            "balance_target_met": candidate["balance_target_met"],
        })

    fit_validation = fit_diagnostics(config, rows, models, excluded)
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
        "prediction_model": prediction_metadata(config, models) if models else None,
        "fit_validation": fit_validation,
        "candidate_search": search,
        "prediction_limitations": "Amdahl+contention cannot represent arbitrary multiple peaks or abrupt regressions; proposals require coupled measurements" if models else "min_max uses measured coupling wait cost; no performance predictions; proposals require coupled measurements",
        "measured_tie_policy": "objective, then higher SYPD, lower CHSY, stable sample identity",
        **({"measurement_source": "synthetic"} if best.get("measurement_source") == "synthetic" else {}),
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
    ConfigManager.write_snapshot(config, args.output_dir)
    args.output_dir.mkdir(parents=True, exist_ok=True)
    path = args.output_dir / "analysis.yml"
    path.write_text(yaml.safe_dump(output, sort_keys=False), encoding="utf8")
    print(f"Wrote read-only balancer analysis: {path}")


if __name__ == "__main__":
    main()
