from __future__ import annotations

from collections import defaultdict
from statistics import fmean
from typing import Any

METRICS = ("sypd", "chsy", "cpl_cost")


def _mean(rows: list[dict[str, str]], metric: str) -> float | None:
    values = [float(row[metric]) for row in rows if row.get(metric) not in (None, "")]
    return float(fmean(values)) if values else None


def _comparison(predicted: float | None, measured: float | None) -> dict[str, float | None]:
    if predicted is None or measured is None:
        return {"predicted": predicted, "measured": measured, "absolute_error": None, "relative_error_percent": None}
    error = measured - predicted
    return {
        "predicted": predicted,
        "measured": measured,
        "absolute_error": error,
        "relative_error_percent": None if predicted == 0 else 100 * error / predicted,
    }


def _rank(values: dict[int, float], lower_is_better: bool = False) -> dict[int, int]:
    return {member: index + 1 for index, (member, _) in enumerate(sorted(values.items(), key=lambda item: item[1], reverse=not lower_is_better))}


def validate_predictions(candidates: list[dict[str, Any]], rows: list[dict[str, str]]) -> dict[str, Any]:
    """Compare persisted candidate predictions with measured balancing rows."""
    if not candidates:
        return {"candidates": [], "summary": {"complete": True, "metrics": {}, "ranking": {}}}
    iteration = int(candidates[0]["iteration"])
    by_member_component: dict[tuple[int, str], list[dict[str, str]]] = defaultdict(list)
    for row in rows:
        if row["phase"] == "balancing" and int(row["iteration"]) == iteration:
            by_member_component[(int(row["member"]), row["component_name"].lower())].append(row)

    reports = []
    comparisons: dict[tuple[str, str], list[dict[str, float | None]]] = defaultdict(list)
    predicted_ranks: dict[str, dict[int, float]] = defaultdict(dict)
    measured_ranks: dict[str, dict[int, float]] = defaultdict(dict)
    for candidate in candidates:
        member = int(candidate["member"])
        duplicate_of = candidate.get("validation_duplicate_of")
        components = {}
        for component, prediction in candidate["predictions"].items():
            measurements = by_member_component[(member, component)]
            actual = {metric: _mean(measurements, metric) for metric in METRICS}
            metrics = {
                metric: _comparison(prediction.get(metric), actual[metric])
                for metric in METRICS
            }
            for metric, comparison in metrics.items():
                if duplicate_of is None and comparison["predicted"] is not None and comparison["measured"] is not None:
                    comparisons[(component, metric)].append(comparison)
                    predicted_ranks[f"{component}.{metric}"][member] = float(comparison["predicted"])
                    measured_ranks[f"{component}.{metric}"][member] = float(comparison["measured"])
            components[component] = {"observations": len(measurements), "metrics": metrics}
        reports.append({
            "member": member,
            "nodes": candidate.get("nodes"),
            "ranks": candidate["ranks"],
            "packing": candidate["packing"],
            "validation_duplicate_of": duplicate_of,
            "components": components,
        })

    metric_summary = {}
    for (component, metric), values in sorted(comparisons.items()):
        absolute = [abs(float(value["absolute_error"])) for value in values if value["absolute_error"] is not None]
        relative = [abs(float(value["relative_error_percent"])) for value in values if value["relative_error_percent"] is not None]
        signed = [float(value["relative_error_percent"]) for value in values if value["relative_error_percent"] is not None]
        metric_summary.setdefault(component, {})[metric] = {
            "samples": len(values),
            "mean_absolute_error": float(fmean(absolute)),
            "mean_absolute_percentage_error": float(fmean(relative)) if relative else None,
            "mean_signed_percentage_error": float(fmean(signed)) if signed else None,
        }
    ranking = {}
    for key, predicted in sorted(predicted_ranks.items()):
        if set(predicted) != set(measured_ranks[key]) or len(predicted) < 2:
            continue
        metric = key.rsplit(".", 1)[1]
        predicted_rank = _rank(predicted, lower_is_better=metric in ("chsy", "cpl_cost"))
        measured_rank = _rank(measured_ranks[key], lower_is_better=metric in ("chsy", "cpl_cost"))
        ranking[key] = {
            "predicted_best_member": min(predicted_rank, key=predicted_rank.get),
            "measured_best_member": min(measured_rank, key=measured_rank.get),
            "rank_errors": {member: abs(predicted_rank[member] - measured_rank[member]) for member in predicted_rank},
        }
    complete = all(
        all(component["observations"] > 0 for component in report["components"].values())
        for report in reports
    )
    return {
        "iteration": iteration,
        "candidates": reports,
        "summary": {"complete": complete, "metrics": metric_summary, "ranking": ranking},
    }
