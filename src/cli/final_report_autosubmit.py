from __future__ import annotations

import argparse
import csv
from pathlib import Path

import yaml

from ..config.config_manager import ConfigManager
from ..metrics.prediction_validation import validate_predictions
from .run_load_balancer_autosubmit import (
    fit_models,
    outlier_members,
    random_candidate_space,
    residual_outliers,
    sample_key,
    write_diagnostics,
)


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Select the best measured AutoLB configuration.")
    parser.add_argument("--config", required=True, type=Path)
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


def main() -> None:
    args = parse_args()
    config = ConfigManager.load_config(args.config)
    with args.dataset.open(newline="", encoding="utf8") as stream:
        rows = list(csv.DictReader(stream))
    coupled = [row for row in rows if row["component_name"].lower() == "coupled"]
    if not coupled:
        raise ValueError("no measured coupled rows are available")
    sypd = [float(row["sypd"]) for row in coupled]
    chsy = [float(row["chsy"]) for row in coupled]
    low_sypd, high_sypd = min(sypd), max(sypd)
    low_chsy, high_chsy = min(chsy), max(chsy)
    for row in coupled:
        sypd_score = 1 if high_sypd == low_sypd else (float(row["sypd"]) - low_sypd) / (high_sypd - low_sypd)
        chsy_score = 1 if high_chsy == low_chsy else 1 - (float(row["chsy"]) - low_chsy) / (high_chsy - low_chsy)
        row["objective"] = config.balancing.tts * sypd_score + config.ets * chsy_score
    best = max(coupled, key=lambda row: row["objective"])

    preliminary = fit_models(rows, config.components.balanced)
    excluded = residual_outliers(rows, config.components.balanced, preliminary)
    models = fit_models(rows, config.components.balanced, excluded)
    final_iteration = max(int(row["iteration"]) for row in coupled if row["phase"] == "balancing")
    components = {(sample_key(row), row["component_name"]): row for row in rows}
    candidates = []
    for member in sorted({int(row["member"]) for row in coupled if row["phase"] == "balancing" and int(row["iteration"]) == final_iteration}):
        key = next(key for key, row in ((sample_key(row), row) for row in coupled) if key[:3] == ("balancing", str(final_iteration), str(member)))
        candidates.append({name: int(components[(key, name)]["nproc"]) for name in config.components.balanced})
    workflow = args.dataset.parent.parent
    write_diagnostics(
        workflow, rows, candidates, models,
        random_candidate_space(config, models, config.balancing.optimizer_samples),
        excluded, final_iteration, config, selected=sample_key(best),
        output_index=config.balancing.iterations,
        show_candidates=False,
        output_stem="final_report",
    )
    load_distribution = workflow / "out" / "final_load_distribution.yml"
    write_load_distribution(load_distribution, Path(best["packing"]))
    prediction_validation = []
    for candidate_path in sorted((workflow / "out").glob("candidates_*.yml")):
        with candidate_path.open(encoding="utf8") as stream:
            candidate_data = yaml.safe_load(stream) or {}
        candidate_rows = candidate_data.get("candidates", [])
        if not candidate_rows or "predictions" not in candidate_rows[0]:
            continue
        for candidate in candidate_rows:
            candidate["iteration"] = candidate_data["iteration"]
        validation = validate_predictions(candidate_rows, rows)
        validation_path = workflow / "out" / f"prediction_validation_{candidate_data['iteration']}.yml"
        validation_path.write_text(yaml.safe_dump(validation, sort_keys=False), encoding="utf8")
        prediction_validation.append({
            "iteration": candidate_data["iteration"],
            "path": str(validation_path),
            "summary": validation["summary"],
        })
    report = {
        "best_measured": best,
        "candidates": coupled,
        "diagnostics": str(workflow / "out" / "final_report.png"),
        "load_distribution": str(load_distribution),
        "prediction_validation": prediction_validation,
        "prediction_quality": [{
            "iteration": item["iteration"],
            "complete": item["summary"]["complete"],
            "metrics": item["summary"]["metrics"],
            "ranking": item["summary"]["ranking"],
        } for item in prediction_validation],
    }
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(yaml.safe_dump(report, sort_keys=False), encoding="utf8")
    print(f"Best measured configuration: {best['phase']} iteration={best['iteration']} member={best['member']}")

if __name__ == "__main__":
    main()
