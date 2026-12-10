import csv
from pathlib import Path
import subprocess
import sys

import pytest
import yaml

from src.allocation import raw_allocation, write_raw_allocation
from src.balancers import pipeline
from src.balancers.min_max import select_candidates
from src.config.config_manager import ConfigManager
from src.core.exceptions import ConfigError
from src.packing import build_packing, write_packing
from src.scriptengine.orchestrator import _generate_candidates

ROOT = Path(__file__).resolve().parents[1]
PROFILES = {"ece3-as3": "ecearth3-as3.yml", "ece4-as4": "ecearth4-as4.yml",
            "ece4-scriptengine": "ecearth4-scriptengine.yml", "balancer": "ecearth4-as4.yml"}


def setup(tmp_path, case):
    data = yaml.safe_load((ROOT / "config" / PROFILES[case]).read_text())
    data["balancing"].update(method="min_max", members=1)
    path = tmp_path / "config.yml"
    path.write_text(yaml.safe_dump(data))
    return ConfigManager.load_config(path, case=case), path


def measurements(config, case, directory, phase="scalability", iteration="1"):
    ranks = {"oifs": 200 if case == "ece3-as3" else 50, "nemo": 200}
    path = directory / f"{phase}-{iteration}.yml"
    if case == "ece3-as3":
        packing = raw_allocation(config, 4, ranks)
        write_raw_allocation(path, packing)
        total_ranks = sum(ranks.values()) + sum(config.fixed_processes.values())
        cores = total_ranks
    else:
        packing = build_packing(config, 4, ranks)
        write_packing(path, packing)
        total_ranks = sum(packing.ranks.values())
        cores = sum(packing.cores.values())
    rows = []
    for name in ("oifs", "nemo", "coupled"):
        count = ranks.get(name, total_ranks)
        threads = config.threads_for(name)
        rows.append({"phase": phase, "iteration": iteration, "member": "1", "chunk": "1",
                     "component_name": name, "nproc": str(count), "nthreads": str(threads),
                     "ncores": str(count * threads if name != "coupled" else cores),
                     "sypd": "10", "chsy": "100", "cpl_cost": "5" if name == "nemo" else "1",
                     "packing": str(path)})
    return rows


def write_dataset(path, rows):
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=rows[0])
        writer.writeheader()
        writer.writerows(rows)
    return path


@pytest.mark.parametrize("case", PROFILES)
def test_min_max_is_fit_free_and_conserves_cores(tmp_path, monkeypatch, case):
    config, _ = setup(tmp_path, case)
    rows = measurements(config, case, tmp_path)
    monkeypatch.setattr(pipeline, "fit_models", lambda *args: pytest.fail("min_max must not fit"))
    analysis = pipeline.analyze_measurements(config, rows, case)
    assert analysis.models == {} and analysis.excluded == set()
    assert analysis.search["method"] == "min_max"
    assert len(analysis.candidates) == 1
    costs = {name: config.threads_for(name) for name in config.components.balanced}
    old = {row["component_name"]: int(row["nproc"]) for row in rows}
    for candidate in analysis.candidates:
        assert candidate["nodes"] == 4
        assert candidate["oifs"] > old["oifs"] and candidate["nemo"] < old["nemo"]
        assert candidate["oifs"] % 2 == 0
        assert sum(candidate[name] * costs[name] for name in costs) == sum(old[name] * costs[name] for name in costs)
        assert candidate["predicted_score"] is None
        record = pipeline.candidate_record(config, {}, candidate, 1, tmp_path / "packing.yml")
        assert record["predicted_coupled_sypd"] is None
        assert record["predictions"]["coupled"]["chsy"] is None
    assert analysis.candidates == pipeline.analyze_measurements(config, list(reversed(rows)), case).candidates


@pytest.mark.parametrize("count", [1, 3, 4])
def test_min_max_rejects_other_component_counts_before_execution(tmp_path, count):
    data = yaml.safe_load((ROOT / "config/ecearth4-as4.yml").read_text())
    data["components"]["balanced"] = ["oifs", "nemo", "third", "fourth"][:count]
    data["balancing"]["method"] = "min_max"
    path = tmp_path / "invalid.yml"
    path.write_text(yaml.safe_dump(data))
    with pytest.raises(ConfigError, match="min_max requires exactly two balanced components"):
        ConfigManager.load_config(path)


def test_unknown_method_is_rejected(tmp_path):
    data = yaml.safe_load((ROOT / "config/ecearth4-as4.yml").read_text())
    data["balancing"]["method"] = "unknown"
    path = tmp_path / "invalid.yml"
    path.write_text(yaml.safe_dump(data))
    with pytest.raises(ConfigError, match="method"):
        ConfigManager.load_config(path)


def test_generic_two_component_transfer_accounts_for_both_thread_counts(tmp_path):
    data = yaml.safe_load((ROOT / "config/ecearth4-as4.yml").read_text())
    data["components"]["balanced"] = ["atmosphere", "ocean"]
    data["component_nthreads"] = {"atmosphere": 2, "ocean": 3}
    data["balancing"]["method"] = "min_max"
    path = tmp_path / "generic.yml"
    path.write_text(yaml.safe_dump(data))
    config = ConfigManager.load_config(path, case="balancer")
    rows = [{"phase": "scalability", "iteration": "1", "member": "1", "chunk": "1",
             "component_name": name, "nproc": str(ranks), "sypd": "10", "chsy": "100",
             "cpl_cost": str(cost)} for name, ranks, cost in
            (("atmosphere", 100, 1), ("ocean", 60, 5), ("coupled", 165, 1))]
    result = select_candidates(config, rows, "balancer")
    assert result
    for candidate in result:
        assert candidate["atmosphere"] > 100 and candidate["ocean"] < 60
        assert 2 * candidate["atmosphere"] + 3 * candidate["ocean"] == 380


def test_missing_packing_uses_feasible_baseline_without_guessing_predictions(tmp_path):
    config, _ = setup(tmp_path, "balancer")
    rows = measurements(config, "balancer", tmp_path)
    for row in rows:
        row["packing"] = str(tmp_path / "unavailable.yml")
    candidates = select_candidates(config, rows, "balancer")
    assert len(candidates) == 1
    assert all(candidate["nodes"] == 4 for candidate in candidates)


def test_history_and_infeasibility_force_step_halving(tmp_path):
    config, _ = setup(tmp_path, "balancer")
    config.balancing.members = 1
    rows = measurements(config, "balancer", tmp_path)
    first = select_candidates(config, rows, "balancer")[0]
    blocked = {(first["nodes"], first["oifs"], first["nemo"])}
    second = select_candidates(config, rows, "balancer", blocked)[0]
    assert second["balance_step"] < first["balance_step"]
    history = [dict(row, member="2", nproc=str(first[row["component_name"]]))
               for row in rows if row["component_name"] in config.components.balanced]
    history.append(dict(rows[-1], member="2"))
    assert select_candidates(config, rows + history, "balancer")[0]["balance_step"] == second["balance_step"]


def test_latest_round_and_chunk_mean_control_transfer_direction(tmp_path):
    config, _ = setup(tmp_path, "balancer")
    old = measurements(config, "balancer", tmp_path)
    recent = measurements(config, "balancer", tmp_path, "balancing", "2")
    for row in recent:
        row["cpl_cost"] = "9" if row["component_name"] == "oifs" else "1"
    other_chunk = [dict(row, chunk="2") for row in recent]
    for row in other_chunk:
        row["cpl_cost"] = "5" if row["component_name"] == "nemo" else "0"
    # Mean OIFS CPL 4.5 exceeds NEMO CPL 3, despite chunk 2 reversing direction.
    result = select_candidates(config, old + recent + other_chunk, "balancer")
    assert result[0]["oifs"] < 50
    assert result[0]["refinement_source"]["iteration"] == "2"


def test_branch_reuses_its_recorded_step(tmp_path):
    config, _ = setup(tmp_path, "balancer")
    rows = measurements(config, "balancer", tmp_path, "balancing", "2")
    [candidate] = select_candidates(config, rows, "balancer", steps={"1": 24})
    assert candidate["balance_step"] == 24
    assert candidate["nodes"] == 4
    assert candidate["refinement_source"] == {"phase": "balancing", "iteration": "2", "member": "1"}


def test_ties_and_exhaustion_do_not_invent_layouts(tmp_path):
    config, _ = setup(tmp_path, "balancer")
    rows = measurements(config, "balancer", tmp_path)
    for row in rows:
        row["cpl_cost"] = "1"
    assert pipeline.analyze_measurements(config, rows, "balancer").candidates == []
    with pytest.raises(ValueError, match="enough novel feasible transfers"):
        pipeline.analyze_measurements(config, rows, "ece4-as4")


def test_changing_allocation_between_chunks_is_rejected(tmp_path):
    config, _ = setup(tmp_path, "balancer")
    rows = measurements(config, "balancer", tmp_path)
    rows += [dict(row, chunk="2", nproc="1") for row in rows]
    with pytest.raises(ValueError, match="constant component ranks"):
        select_candidates(config, rows, "balancer")


@pytest.mark.parametrize("case", ["balancer", "ece3-as3", "ece4-as4", "ece4-scriptengine"])
def test_min_max_proposals_work_through_each_adapter(tmp_path, case):
    config, profile = setup(tmp_path, case)
    rows = measurements(config, case, tmp_path)
    if case == "balancer":
        dataset = write_dataset(tmp_path / "measurements.csv", rows)
        before = dataset.read_bytes()
        output = tmp_path / "output"
        subprocess.run([sys.executable, "-m", "src.cli.run_balancer", "--case", case,
                        "--config", str(profile), "--dataset", str(dataset), "--output-dir", str(output)],
                       cwd=ROOT, check=True, capture_output=True)
        document = yaml.safe_load((output / "analysis.yml").read_text())
        assert document["fit_models"] == {} and document["fit_validation"] == {}
        assert dataset.read_bytes() == before
    elif case == "ece4-scriptengine":
        output = tmp_path / "output"
        dataset = write_dataset(tmp_path / "measurements.csv", rows)
        candidates = _generate_candidates(ROOT, config, 1, output, dataset)
        assert len(candidates) == 1
        document = yaml.safe_load((output / "candidates_1.yml").read_text())
        assert "no performance predictions" in (output / "diagnostics_1.svg").read_text()
    else:
        experiment = tmp_path / "abtest"
        conf = experiment / "conf"
        conf.mkdir(parents=True)
        output = experiment / "auto_lb_workflow/out"
        write_dataset(output / "measurements.csv", rows)
        if case == "ece3-as3":
            (conf / "jobs_abtest.conf").write_text("".join(
                f"[SIM_BALANCING_1_{member}]\nFILE = old\nPROCESSORS = 448\n\n" for member in range(1, 4)))
            runtime = experiment / "proj/auto-ecearth3/sources/runtime/autosubmit"
            runtime.mkdir(parents=True)
            (runtime / "ece-esm.sh").write_text("source ./ecconf.cfg\n\nconfigure\n")
        else:
            (conf / "expdef_abtest.yml").write_text("DEFAULT: {EXPID: abtest}\n")
            (conf / "jobs_abtest.yml").write_text(yaml.safe_dump(
                {"JOBS": {f"SIM_BALANCING_1_{member}": {"PROCESSORS": 448} for member in range(1, 4)}}))
        command = [sys.executable, "-m", "src.cli.run_load_balancer_autosubmit", "--case", case,
                   "--config", str(profile), "--rootdir", str(experiment), "--iteration", "1"]
        subprocess.run(command, cwd=ROOT, check=True, capture_output=True)
        document = yaml.safe_load((output / "candidates_1.yml").read_text())
        if case == "ece3-as3":
            failed = document["candidates"][0]["ranks"]
            subprocess.run([sys.executable, "-m", "src.cli.recover_failed_autosubmit3_candidate",
                            "--case", case, "--config", str(profile), "--rootdir", str(experiment),
                            "--iteration", "1", "--member", "1"], cwd=ROOT, check=True, capture_output=True)
            recovered = yaml.safe_load((output / "candidates_1.yml").read_text())
            assert recovered["candidates"][0]["ranks"] != failed
    assert len(document["candidates"]) == 1
    assert all(candidate["strategy"] == "min_max" and candidate["predicted_score"] is None
               for candidate in document["candidates"])
