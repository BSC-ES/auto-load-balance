"""Real-CLI regressions with independent feasible-domain and objective oracles."""
from argparse import Namespace
import csv
import hashlib
import math
from pathlib import Path
import subprocess
import sys

import pytest
import yaml

from scripts.validate_standalone_balancer import FIELDS, amdahl_value, base_config, oracle_domain, run_case, write_dataset
from src.config.models import WorkflowConfig
from src.cli.run_load_balancer_autosubmit import minimum_packing, pack_rank_candidates
from src.packing import PackingError

ROOT = Path(__file__).resolve().parents[1]


@pytest.mark.parametrize("name", ["asymmetric", "early_saturation", "flat_ties", "contention_peak",
    "post_peak_decline", "multiple_peaks", "sparse", "noisy", "outlier", "packing_boundary",
    "tts_only", "ets_only", "near_tts", "near_ets", "balance_only", "target_unreachable", "exhausted"])
def test_cli_matches_exhaustive_model_reference(tmp_path, name):
    result = run_case(ROOT, tmp_path, name)
    assert result["returncode"] == 0, result
    assert result["dataset_unchanged"]
    assert result["all_candidates_feasible"]
    assert result["predicted_metrics_consistent"]
    assert result["measured_winner_correct"]
    assert result["candidate_search"]["evaluated_feasible_layouts"] == result["feasible_layouts"]
    if name == "exhausted":
        assert result["proposed"] == []
        assert result["candidate_search"]["status"] == "feasible novel domain exhausted"
    else:
        assert abs(result["model_score_gap"]) < 1e-10
        if name in {"post_peak_decline", "multiple_peaks"}:
            assert result["true_score_gap"] > .1  # Model limitation, not search failure.
            assert any(v["status"].startswith("poor fit") for v in result["fit_validation"].values())
        else:
            assert abs(result["true_score_gap"]) < 1e-4
    if name == "outlier":
        assert result["fit_outliers"] == [["scalability", "1", "3", "1"]]


@pytest.mark.parametrize("threads", [1, 2, 4])
def test_production_packer_matches_independent_node_split_oracle(threads):
    data = base_config(threads=threads)
    config = WorkflowConfig.model_validate(data)
    oracle = oracle_domain(data)
    actual = {}
    capacity = data["platform"]["cores_per_node"] * data["scalability"]["max_nodes"]
    for oifs in range(2, capacity // threads + 1, 2):
        for nemo in range(2, capacity + 1, 2):
            try:
                actual[oifs, nemo] = minimum_packing(config, {"oifs": oifs, "nemo": nemo}, "balancer").nodes
            except PackingError:
                pass
    assert actual == oracle


def test_standalone_does_not_fill_unused_cores_unconditionally():
    config = WorkflowConfig.model_validate(base_config(tts=0))
    candidate = {"oifs": 2, "nemo": 6, "strategy": "global_search"}
    packed = pack_rank_candidates(config, {}, [candidate], case="balancer")
    assert [(p["nodes"], p["oifs"], p["nemo"]) for p in packed] == [(1, 2, 6)]


def invoke(dataset, config_path, output):
    return subprocess.run([sys.executable, "-m", "src.cli.run_balancer", "--case", "balancer", "--config", str(config_path),
                           "--dataset", str(dataset), "--output-dir", str(output)], cwd=ROOT, text=True, capture_output=True, timeout=120)


@pytest.mark.parametrize("problem, message", [
    ("empty", "measurement dataset is empty"), ("missing_column", "missing required dataset columns"),
    ("missing_coupled", "incomplete measured sample"), ("missing_component", "incomplete measured sample"),
    ("duplicate", "duplicate component measurement"), ("nan", "invalid measured sypd"), ("blank_component", "invalid measured component_name"),
    ("inf", "invalid measured chsy"), ("zero", "invalid measured sypd"),
    ("negative", "invalid measured chsy"), ("fractional_rank", "invalid measured nproc"),
    ("sparse_two", "at least three distinct measurements")])
def test_invalid_input_fails_without_mutating_source(tmp_path, problem, message):
    dataset = tmp_path / "measurements.csv"
    config_path = tmp_path / "config.yml"
    config = base_config()
    rows, _, _ = write_dataset(dataset, "asymmetric", config)
    fields = FIELDS.copy()
    if problem == "empty": rows = []
    if problem == "missing_column": fields.remove("chsy")
    if problem == "missing_coupled": rows = [r for r in rows if r["component_name"] != "coupled"]
    if problem == "missing_component": rows = rows[1:]
    if problem == "duplicate": rows.append(rows[0].copy())
    if problem == "blank_component": rows[0]["component_name"] = ""
    if problem == "nan": rows[0]["sypd"] = "nan"
    if problem == "inf": rows[0]["chsy"] = "inf"
    if problem == "zero": rows[0]["sypd"] = "0"
    if problem == "negative": rows[0]["chsy"] = "-1"
    if problem == "fractional_rank": rows[0]["nproc"] = "2.5"
    if problem == "sparse_two": rows = [r for r in rows if r["member"] <= 2]
    with dataset.open("w", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=fields, extrasaction="ignore"); writer.writeheader(); writer.writerows(rows)
    config_path.write_text(yaml.safe_dump(config))
    digest = hashlib.sha256(dataset.read_bytes()).hexdigest()
    output = tmp_path / "output"
    result = invoke(dataset, config_path, output)
    assert result.returncode != 0
    assert message in result.stderr
    assert hashlib.sha256(dataset.read_bytes()).hexdigest() == digest
    assert not (output / "analysis.yml").exists()


def test_flat_ties_are_stable_when_dataset_order_changes(tmp_path):
    run_case(ROOT, tmp_path, "flat_ties")
    folder = tmp_path / "flat_ties"
    original = yaml.safe_load((folder / "analysis/analysis.yml").read_text())
    dataset = folder / "measurements.csv"
    lines = dataset.read_text().splitlines()
    dataset.write_text("\n".join([lines[0], *reversed(lines[1:])]) + "\n")
    result = invoke(dataset, folder / "config.yml", folder / "reversed")
    assert result.returncode == 0, result.stderr
    reversed_analysis = yaml.safe_load((folder / "reversed/analysis.yml").read_text())
    assert original["best_measured"] == reversed_analysis["best_measured"]
    assert original["candidates"] == reversed_analysis["candidates"]


def test_outlier_filter_cannot_destroy_sparse_fit_support(tmp_path, monkeypatch):
    from src.cli import run_balancer
    config_path = tmp_path / "config.yml"
    config_path.write_text(yaml.safe_dump(base_config()))
    dataset = tmp_path / "measurements.csv"
    rows, _, _ = write_dataset(dataset, "sparse", base_config())
    monkeypatch.setattr(run_balancer, "parse_args", lambda: Namespace(case="balancer", config=config_path, dataset=dataset, output_dir=tmp_path / "analysis"))
    monkeypatch.setattr(run_balancer, "residual_outliers", lambda *a: {tuple(str(rows[0][k]) for k in ["phase", "iteration", "member", "chunk"])})
    run_balancer.main()
    analysis = yaml.safe_load((tmp_path / "analysis/analysis.yml").read_text())
    assert analysis["excluded_fit_outliers"] == []
    assert "fewer than three distinct ranks" in analysis["outlier_filter_status"]


def test_single_component_true_contention_peak(tmp_path):
    config = base_config(tts=1, threads=1, cores=512)
    config["components"]["balanced"] = ["oifs"]
    config["scalability"] = {"members": 1, "min_nodes": 1, "max_nodes": 1}
    dataset = tmp_path / "measurements.csv"
    config_path = tmp_path / "config.yml"
    config_path.write_text(yaml.safe_dump(config))
    rows = []
    for member, n in enumerate([100, 200, 300, 400, 500], 1):
        for component in ["oifs", "coupled"]:
            rows.append(dict(zip(FIELDS, ["scalability", 1, member, 1, component, n,
                amdahl_value(n, 15, .99, 8e-6), 3*math.exp(.001*n), 0])))
    with dataset.open("w", newline="") as f:
        writer=csv.DictWriter(f,fieldnames=FIELDS);writer.writeheader();writer.writerows(rows)
    result = invoke(dataset, config_path, tmp_path / "analysis")
    assert result.returncode == 0, result.stderr
    analysis = yaml.safe_load((tmp_path / "analysis/analysis.yml").read_text())
    proposed = analysis["candidates"][0]["ranks"]["oifs"]
    # The independent integer oracle covers all 254 even, packable ranks.
    best = max(range(2,510,2), key=lambda n:amdahl_value(n,15,.99,8e-6))
    assert proposed == best == 352
    assert analysis["candidate_search"]["evaluated_feasible_layouts"] == 254
    assert analysis["best_measured"]["component_ranks"] == {"oifs": 400}


def test_analysis_output_cannot_replace_the_source_csv(tmp_path):
    dataset = tmp_path / "analysis.yml"
    config_path = tmp_path / "config.yml"
    write_dataset(dataset, "asymmetric", base_config())
    config_path.write_text(yaml.safe_dump(base_config()))
    digest = hashlib.sha256(dataset.read_bytes()).hexdigest()
    result = invoke(dataset, config_path, tmp_path)
    assert result.returncode != 0
    assert "analysis output must not replace an input file" in result.stderr
    assert hashlib.sha256(dataset.read_bytes()).hexdigest() == digest
