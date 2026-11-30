from __future__ import annotations

import argparse
from collections import defaultdict
from pathlib import Path
from statistics import fmean

import yaml

from ..config.config_manager import ConfigManager
from ..config.cases import CASE_NAMES, resolve_case
from ..metrics.prediction_validation import validate_predictions
from ..metrics.edp import EDP_POLICY, EDP_UNIT, aggregate_edp, edp_value
from ..metrics.validation import read_measurements
from ..balancers.pipeline import analyze_measurements
from ..plotters.function_fit import write_diagnostics
from ..balancers.function_fit import (
    measured_component_balance,
    measured_objective,
    sample_key,
)


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Select the best measured AutoLB configuration.")
    parser.add_argument("--case", required=True, choices=CASE_NAMES)
    parser.add_argument("--config", type=Path, default=None)
    parser.add_argument("--dataset", required=True, type=Path)
    parser.add_argument("--output", required=True, type=Path)
    return parser.parse_args()


def write_load_distribution(path: Path, packing_path: Path) -> None:
    """Publish the selected slurm-wrapper-taskset group layout."""
    packing = yaml.safe_load(packing_path.read_text(encoding="utf8"))
    lines = [f"nodes: {packing['nodes']}", "groups:"]
    for group in packing["groups"]:
        rendered = yaml.safe_dump(group, default_flow_style=True, sort_keys=False, width=10000).strip()
        lines.append(f"  - {rendered}")
    path.write_text("\n".join(lines) + "\n", encoding="utf8")


def prediction_quality_entry(candidate_data: dict, validation: dict, config) -> dict:
    """Summarize search settings and coupled prediction-selection quality."""
    summary = validation["summary"]
    coupled_sypd = summary["ranking"].get("coupled.sypd", {})
    predicted_winner = coupled_sypd.get("predicted_best_member")
    measured_winner = coupled_sypd.get("measured_best_member")
    winner_status = (
        "match"
        if predicted_winner is not None and measured_winner is not None and predicted_winner == measured_winner
        else "differs"
        if predicted_winner is not None and measured_winner is not None
        else "unavailable"
    )
    return {
        "iteration": candidate_data["iteration"],
        "complete": summary["complete"],
        "search": {
            "optimizer_samples": config.balancing.optimizer_samples,
            "optimizer_random_seed": config.balancing.optimizer_random_seed,
            "local_refinement_steps": config.balancing.local_refinement_steps,
            "minimum_candidate_rank_distance": config.balancing.minimum_candidate_rank_distance,
            "candidate_strategies": [candidate.get("strategy", "global_search") for candidate in candidate_data["candidates"]],
        },
        "metrics": summary["metrics"],
        "ranking": summary["ranking"],
        "selection": {
            "predicted_sypd_winner": predicted_winner,
            "measured_sypd_winner": measured_winner,
            "sypd_winner_match": winner_status == "match",
            "sypd_winner_status": winner_status,
        },
    }


def prediction_quality_footnote(entries: list[dict]) -> str | None:
    """Build a compact, self-explanatory final-dashboard note."""
    if not entries:
        return None
    parts = []
    for entry in entries:
        metric = entry["metrics"].get("coupled", {}).get("sypd", {})
        mape = metric.get("mean_absolute_percentage_error")
        if mape is None:
            continue
        status = entry["selection"].get("sypd_winner_status")
        if status is None:
            match = entry["selection"].get("sypd_winner_match")
            status = "match" if match is True else "differs" if match is False else "unavailable"
        parts.append(f"I{entry['iteration']}: coupled SYPD {mape:.1f}% error ({status})")
    if not parts:
        return None
    return (
        "MAPE = mean absolute percentage error (lower is better); "
        "winner match means predicted and measured best SYPD agree; "
        "final selection uses measured results. "
        + " · ".join(parts)
    )


def aggregate_simulation_rows(rows: list[dict[str, str]]) -> list[dict[str, str]]:
    """Average metric chunks while preserving one real chunk identity for diagnostics."""
    grouped: dict[tuple[str, str, str, str], list[dict[str, str]]] = defaultdict(list)
    for row in rows:
        grouped[(row["phase"], row["iteration"], row["member"], row["component_name"].lower())].append(row)
    aggregated = []
    for group in grouped.values():
        row = dict(group[0])
        for metric in ("sypd", "chsy", "cpl_cost"):
            values = [float(item[metric]) for item in group if item.get(metric) not in (None, "")]
            if values:
                row[metric] = str(float(fmean(values)))
        if row["component_name"].lower() == "coupled":
            row.update(aggregate_edp(group))
        aggregated.append(row)
    return aggregated


def saved_scalability_fit(artifact_dir, rows):
    """Reuse the first-round component curves for plotting, without refitting."""
    audit_path = artifact_dir / "lb_audit_1.yml"
    audit = yaml.safe_load(audit_path.read_text(encoding="utf8")) if audit_path.is_file() else {}
    audit = audit or {}
    models = {name: (fit["sypd_amdahl"], fit["chsy_exponential"])
              for name, fit in audit.get("fit_parameters", {}).items()}
    exclusions = set(audit.get("excluded", ()))
    return models, {sample_key(row) for row in rows if str(sample_key(row)) in exclusions}


def edp_report(coupled: list[dict[str, str]], selected: dict[str, str]) -> dict:
    available = [row for row in coupled if edp_value(row) is not None]
    selected_value = edp_value(selected)
    return {
        "metric": "specific energy-delay product",
        "unit": EDP_UNIT,
        "selection_use": EDP_POLICY,
        "available": bool(available),
        "measured_samples_available": len(available),
        "measured_samples_total": len(coupled),
        "selected_measured": {
            "value": selected_value,
            "energy_source": selected.get("energy_source"),
            "energy_scope": selected.get("energy_scope"),
            "status": selected.get("edp_status", "N/A: energy unavailable"),
            "energy_joules_per_simulated_year": (
                float(selected["energy_joules_per_simulated_year"])
                if selected_value is not None else None
            ),
            "delay_seconds_per_simulated_year": (
                float(selected["delay_seconds_per_simulated_year"])
                if selected_value is not None else None
            ),
        },
        "unavailable_statuses": sorted({
            row.get("edp_status", "N/A: energy unavailable")
            for row in coupled if edp_value(row) is None
        }),
    }


def main() -> None:
    args = parse_args()
    workflow = args.dataset.parent.parent if args.dataset.parent.name == "out" else args.dataset.parent
    config_path = args.config.resolve() if args.config else None
    spec, config, _ = resolve_case(workflow, args.case, config_path)
    artifact_dir = workflow if args.dataset.parent.name != "out" else workflow / "out"
    rows = read_measurements(args.dataset, config.components.balanced)
    aggregated = aggregate_simulation_rows(rows)
    coupled = [row for row in aggregated if row["component_name"].lower() == "coupled"]
    if not coupled:
        raise ValueError("no measured coupled rows are available")
    component_balance = measured_component_balance(aggregated, config.components.balanced)
    objectives = measured_objective(config, coupled, aggregated)
    for row in coupled:
        key = sample_key(row)
        row["objective"] = objectives[key]
        row["component_sypd_balance"] = component_balance.get(key, 0.0)
        row["balance_target_met"] = component_balance.get(key, 0.0) >= config.balancing.balance_target_sypd_ratio
    balance_enforced = config.balancing.balance_weight > 0
    eligible = [row for row in coupled if row["balance_target_met"]] if balance_enforced else []
    best = max((eligible or coupled) if balance_enforced else coupled, key=lambda row: row["objective"])

    if spec.name == "ece4-scriptengine" and config.balancing.refinement == "measured_transfer":
        models, excluded = saved_scalability_fit(artifact_dir, rows)
    else:
        analysis = analyze_measurements(config, rows, spec.name, propose=False)
        models, excluded = analysis.models, analysis.excluded
    final_iteration = max(int(row["iteration"]) for row in coupled if row["phase"] == "balancing")
    candidates = []
    for member in sorted({int(row["member"]) for row in coupled if row["phase"] == "balancing" and int(row["iteration"]) == final_iteration}):
        candidates.append({
            name: int(next(row for row in aggregated
                           if row["phase"] == "balancing"
                           and int(row["iteration"]) == final_iteration
                           and int(row["member"]) == member
                           and row["component_name"].lower() == name)["nproc"])
            for name in config.components.balanced
        })
    prediction_validation = []
    prediction_quality = []
    for candidate_path in sorted(artifact_dir.glob("candidates_*.yml")):
        with candidate_path.open(encoding="utf8") as stream:
            candidate_data = yaml.safe_load(stream) or {}
        candidate_rows = candidate_data.get("candidates", [])
        if not any(candidate.get("predictions", {}).get("coupled", {}).get("sypd") is not None
                   for candidate in candidate_rows):
            continue
        for candidate in candidate_rows:
            candidate["iteration"] = candidate_data["iteration"]
        validation = validate_predictions(candidate_rows, rows)
        validation_path = artifact_dir / f"prediction_validation_{candidate_data['iteration']}.yml"
        validation_path.write_text(yaml.safe_dump(validation, sort_keys=False), encoding="utf8")
        prediction_validation.append({
            "iteration": candidate_data["iteration"],
            "path": str(validation_path),
            "summary": validation["summary"],
        })
        prediction_quality.append(prediction_quality_entry(candidate_data, validation, config))
    write_diagnostics(
        workflow, rows, candidates, models, [], excluded, final_iteration, config, selected=sample_key(best),
        output_index=config.balancing.iterations,
        show_candidates=False,
        output_stem="final_report",
        footnote=prediction_quality_footnote(prediction_quality),
        case=spec.name,
        output_dir=artifact_dir,
        candidate_dir=artifact_dir,
    )
    load_distribution = artifact_dir / "final_load_distribution.yml"
    write_load_distribution(load_distribution, Path(best["packing"]))
    report = {
        "selection_policy": {
            "tts": config.balancing.tts,
            "ets": config.ets,
            "candidate_balance_target": config.balancing.balance_target_sypd_ratio,
            "minimum_candidate_rank_distance": config.balancing.minimum_candidate_rank_distance,
        },
        "best_measured": best,
        "balance": {
            "metric": "min(component SYPD) / max(component SYPD)",
            "target": config.balancing.balance_target_sypd_ratio,
            "enforced": balance_enforced,
            "converged": bool(eligible) if balance_enforced else None,
            "eligible_measured_samples": len(eligible) if balance_enforced else None,
        },
        "candidates": coupled,
        "diagnostics": str(artifact_dir / "final_report.png"),
        "load_distribution": str(load_distribution),
        "prediction_validation": prediction_validation,
        "prediction_quality": prediction_quality,
        "energy_delay_product": edp_report(coupled, best),
    }
    if config._source_path != str((args.output.parent / "config.resolved.yml").resolve()):
        ConfigManager.write_snapshot(config, args.output.parent)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(yaml.safe_dump(report, sort_keys=False), encoding="utf8")
    print(f"Best measured configuration: {best['phase']} iteration={best['iteration']} member={best['member']}")

if __name__ == "__main__":
    main()
