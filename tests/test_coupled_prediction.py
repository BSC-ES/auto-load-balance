"""Independent elapsed-time, cost and history-only calibration regressions."""
from copy import deepcopy
from pathlib import Path

import pytest
import yaml

from src.balancers.function_fit import (
    predict_performance, prediction_metadata, random_candidate_space, score_rank_allocations,
)
from src.balancers.pipeline import analyze_measurements, candidate_record, propose_candidates
from src.balancers.prediction import elapsed_prediction, fit_coupling_overheads
from src.config.config_manager import ConfigManager
from src.config.models import WorkflowConfig
from scripts.validate_standalone_balancer import base_config

ROOT = Path(__file__).resolve().parents[1]


def timing_row(name, member, days, useful_per_day, overhead_per_day, phase="scalability"):
    return {
        "phase": phase, "iteration": "1", "member": str(member), "chunk": "1",
        "component_name": name, "nproc": str(2 * member),
        "exec_time": str(days * useful_per_day),
        "waiting_time": str(days * overhead_per_day * .8),
        "interpo_time": str(days * overhead_per_day * .15),
        "sending_time": str(days * overhead_per_day * .05),
        "sypd": str(86400 / (365 * useful_per_day)), "chsy": "10", "cpl_cost": "99",
    }


def models_with_history():
    # Exactly constant useful rates: 20 s/day and 15 s/day, independent of ranks.
    models = {"oifs": ((86400 / (365 * 20), 0., 0.), (999., .001)),
              "nemo": ((86400 / (365 * 15), 0., 0.), (888., .001))}
    rows = [timing_row("oifs", 1, 30, 20, 5), timing_row("nemo", 1, 30, 15, 2)]
    return fit_coupling_overheads(models, rows, list(models), set())


@pytest.mark.parametrize("days", [1, 29.125, 31, 365])
def test_calibration_normalizes_monitored_duration_and_never_reads_cost_percentage(days):
    models = {"oifs": (), "nemo": ()}
    rows = [timing_row("oifs", 1, days, 20, 5), timing_row("nemo", 1, days, 15, 2)]
    original = deepcopy(rows)
    calibrated = fit_coupling_overheads(models, rows, list(models), set())
    assert calibrated.coupling_overheads == pytest.approx({"oifs": 5, "nemo": 2})
    assert rows == original
    for row in rows:
        row["cpl_cost"] = "not a predictor input"
    assert fit_coupling_overheads(models, rows, list(models), set()).coupling_overheads == calibrated.coupling_overheads


def test_floor_uses_prior_nonexcluded_samples_and_records_provenance():
    rows = [timing_row("oifs", 1, 31, 20, 5), timing_row("oifs", 2, 10, 20, 8),
            timing_row("oifs", 3, 31, 20, .1)]
    excluded = {("scalability", "1", "3", "1")}
    first = fit_coupling_overheads({"oifs": ()}, rows, ["oifs"], excluded)
    assert first.coupling_overheads["oifs"] == pytest.approx(5)
    assert first.coupling_support["oifs"]["samples_used"] == [
        ["scalability", "1", "1", "1"], ["scalability", "1", "2", "1"]]
    # Creating a later observation cannot change a previously frozen calibration.
    later = timing_row("oifs", 4, 31, 20, 1, phase="balancing")
    rows.append(later)
    assert first.coupling_overheads["oifs"] == pytest.approx(5)
    assert fit_coupling_overheads({"oifs": ()}, rows, ["oifs"], excluded).coupling_overheads["oifs"] == pytest.approx(1)


def test_missing_timing_is_explicit_zero_overhead_limit_not_calibration():
    row = timing_row("oifs", 1, 31, 20, 5)
    del row["sending_time"]
    model = fit_coupling_overheads({"oifs": ()}, [row], ["oifs"], set())
    assert model.coupling_overheads == {"oifs": 0}
    assert model.coupling_support["oifs"]["samples"] == 0
    assert "uncalibrated" in model.coupling_support["oifs"]["status"]


@pytest.mark.parametrize("field, value", [("waiting_time", "-1"), ("exec_time", "0"), ("sending_time", "nan"), ("sypd", "inf")])
def test_invalid_complete_timing_is_rejected(field, value):
    row = timing_row("oifs", 1, 31, 20, 5)
    row[field] = value
    with pytest.raises(ValueError, match="invalid coupling calibration timing"):
        fit_coupling_overheads({"oifs": ()}, [row], ["oifs"], set())


@pytest.mark.parametrize("profile, threads", [("ecearth3-as3.yml", 1), ("ecearth4-as4.yml", 4), ("ecearth4-scriptengine.yml", 4)])
def test_prediction_has_one_interval_and_explicit_physical_core_scope(profile, threads, tmp_path):
    config = ConfigManager.load_config(ROOT / "config" / profile)
    assert config.balancing.prediction_model == "coupling_aware"
    assert config.threads_for("oifs") == threads
    models = models_with_history()
    ranks = {"oifs": 10, "nemo": 20}
    predicted = predict_performance(config, models, ranks)
    coupled = predicted["coupled"]
    # max(20+5, 15+2), not max(20,15) or max(20,15)+5+2.
    assert coupled["elapsed_seconds_per_simulated_day"] == pytest.approx(25)
    assert coupled["sypd"] == pytest.approx(86400 / (365 * 25))
    cores = 10 * threads + 20
    assert coupled["ncores"] == cores
    assert coupled["chsy"] == pytest.approx(cores * 24 / coupled["sypd"])
    components = predicted["components"]
    assert components["oifs"]["chsy"] == pytest.approx(10 * threads * 24 / components["oifs"]["sypd"])
    assert coupled["cpl_cost"] == pytest.approx(100 * (10 * threads * 5 + 20 * 10) / (cores * 25))
    assert sum(item["chsy"] for item in components.values()) / (1 - coupled["cpl_cost"] / 100) == pytest.approx(coupled["chsy"])
    candidate = {"nodes": 4, **ranks, "predicted_score": .9, "predicted_balance_ratio": .75, "balance_target_met": False}
    record = candidate_record(config, models, candidate, 1, tmp_path / "packing.yml")
    assert record["predictions"] == {**components, "coupled": coupled}
    assert record["predicted_cpl_cost"] == coupled["cpl_cost"]
    assert "auxiliary and idle cores excluded" in record["prediction_model"]["core_scope"]
    yaml.safe_dump(record)  # Metadata must remain serializable in every adapter.
    # CHSY exponential parameters do not influence the new coupled prediction.
    models["oifs"] = (models["oifs"][0], (1e9, .5))
    assert predict_performance(config, models, ranks) == predicted


def test_no_overhead_limit_uses_bottleneck_speed_but_charges_all_balanced_cores():
    rates = {"oifs": 20, "nemo": 40}
    result = elapsed_prediction(rates, {"oifs": 40, "nemo": 100}, {})
    assert result["coupled"]["sypd"] == pytest.approx(20)
    assert result["coupled"]["chsy"] == pytest.approx(140 * 24 / 20)
    # Ideal imbalance still costs core-time; it is not added as another delay.
    assert result["coupled"]["cpl_cost"] == pytest.approx(100 * 50 / 140)


def test_scoring_uses_coupled_cost_instead_of_independent_exponential_cost():
    config = ConfigManager.load_config(ROOT / "config/ecearth4-scriptengine.yml")
    config.balancing.tts, config.balancing.ets = 0., 1.
    models = models_with_history()
    # Same useful speed and overhead: fewer charged cores must always cost less.
    smaller, larger = {"oifs": 10, "nemo": 20}, {"oifs": 20, "nemo": 40}
    ranked = score_rank_allocations(config, models, [larger, smaller])
    assert ranked[0][1] == smaller
    assert ranked[0][0] > ranked[1][0]


def test_random_cloud_uses_the_exact_same_predictor():
    config = ConfigManager.load_config(ROOT / "config/ecearth4-scriptengine.yml")
    models = models_with_history()
    points = random_candidate_space(config, models, 20, "ece4-scriptengine")
    assert points
    for allocation, speed, cost in points:
        predicted = predict_performance(config, models, allocation)["coupled"]
        assert (speed, cost) == (predicted["sypd"], predicted["chsy"])


def test_small_domain_objective_has_no_useful_rate_balance_gate():
    data = base_config(tts=0)
    data["balancing"]["prediction_model"] = "coupling_aware"
    data["balancing"]["balance_target_sypd_ratio"] = 1
    config = WorkflowConfig.model_validate(data)
    models = models_with_history()
    candidates, _ = propose_candidates(config, models, [], set(), "balancer")
    assert candidates
    # All layouts have .75 useful-rate balance. The cheapest feasible one wins.
    from scripts.validate_standalone_balancer import oracle_domain
    domain = oracle_domain(data)
    expected = min(domain, key=lambda ranks: ranks[0] * 2 + ranks[1])
    assert (candidates[0]["oifs"], candidates[0]["nemo"]) == expected
    assert not candidates[0]["balance_target_met"]


def test_shared_pipeline_attaches_calibration_even_when_proposals_disabled():
    data = base_config()
    data["balancing"]["prediction_model"] = "coupling_aware"
    config = WorkflowConfig.model_validate(data)
    rows = [timing_row(name, member, days, 20 / member, overhead)
            for member, days in [(1, 31), (2, 10), (3, 365)]
            for name, overhead in [("oifs", 5), ("nemo", 2)]]
    analysis = analyze_measurements(config, rows, "balancer", residual_filter=lambda *a: set(), propose=False)
    metadata = prediction_metadata(config, analysis.models)
    assert metadata["coupling_seconds_per_simulated_day"] == pytest.approx({"oifs": 5, "nemo": 2})
    assert metadata["calibration"]["oifs"]["samples"] == 3


def test_default_cli_persists_consistent_predictions_without_mutating_input(tmp_path):
    import csv
    import hashlib
    import subprocess
    import sys

    data = base_config(tts=.75)
    del data["balancing"]["prediction_model"]  # Exercise the new default.
    config_path = tmp_path / "config.yml"
    config_path.write_text(yaml.safe_dump(data))
    rows = []
    for member in (1, 2, 3):
        sample = []
        for name, overhead in [("oifs", 5), ("nemo", 2)]:
            row = timing_row(name, member, 31, 20 / member, overhead)
            cores = 2 * member * (2 if name == "oifs" else 1)
            row["chsy"] = str(cores * 24 / float(row["sypd"]))
            sample.append(row)
        elapsed = 20 / member + 5
        coupled = timing_row("coupled", member, 31, elapsed, 0)
        coupled["nproc"] = str(4 * member)
        coupled["chsy"] = str(6 * member * 24 / float(coupled["sypd"]))
        rows.extend([*sample, coupled])
    dataset = tmp_path / "measurements.csv"
    with dataset.open("w", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)
    digest = hashlib.sha256(dataset.read_bytes()).hexdigest()
    output = tmp_path / "analysis"
    result = subprocess.run([sys.executable, "-m", "src.cli.run_balancer", "--case", "balancer",
                             "--config", str(config_path), "--dataset", str(dataset),
                             "--output-dir", str(output)], cwd=ROOT, capture_output=True, text=True)
    assert result.returncode == 0, result.stderr
    analysis = yaml.safe_load((output / "analysis.yml").read_text())
    assert hashlib.sha256(dataset.read_bytes()).hexdigest() == digest
    assert analysis["prediction_model"]["model"] == "coupling_aware"
    assert analysis["prediction_model"]["coupling_seconds_per_simulated_day"] == pytest.approx({"oifs": 5, "nemo": 2})
    assert analysis["candidates"]
    for candidate in analysis["candidates"]:
        cores = sum(candidate["cores"].values())
        assert candidate["predicted_chsy"] == pytest.approx(cores * 24 / candidate["predicted_coupled_sypd"])
        speeds = candidate["predicted_component_sypd"]
        elapsed = max(86400 / (365 * speeds[name]) + overhead for name, overhead in [("oifs", 5), ("nemo", 2)])
        assert candidate["predicted_coupled_sypd"] == pytest.approx(86400 / (365 * elapsed))
