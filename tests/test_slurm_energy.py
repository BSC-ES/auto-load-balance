from argparse import Namespace
from types import SimpleNamespace

import pytest
import yaml

from src.cli.collect_metrics_autosubmit import slurm_edp
from src.metrics.edp import aggregate_edp, edp_metadata, edp_value, parse_slurm_energy, scheduled_simulated_years, slurm_accounting_command

BATCH = "46253902|COMPLETED|0:0|5|1404|6093753\n"
STEPS = "46253902.extern|COMPLETED|0:0|5|1404|6093753\n46253902.0|COMPLETED|0:0|5|1320|5892508\n"


def test_slurm_reads_only_batch_energy_without_multiplying_nodes():
    energy = parse_slurm_energy("module message\n" + BATCH + STEPS, "46253902", 5)
    assert energy.source == "slurm_sacct"
    assert energy.scope == "slurm_job_total"
    assert energy.nodes == 5
    assert energy.elapsed_seconds == 1404
    assert energy.energy_joules == 6093753


@pytest.mark.parametrize("text", [STEPS, BATCH + BATCH, BATCH.replace("6093753", "0"),
                                  BATCH.replace("6093753", "nan"),
                                  BATCH.replace("1404", "inf"), BATCH.replace("|5|", "|5.5|"), BATCH.replace("COMPLETED", "FAILED"),
                                  BATCH.replace("0:0", "1:0"), BATCH.replace("6093753", ""),
                                  BATCH.replace("6093753", str(2**64 - 2))])
def test_slurm_rejects_invalid_or_ambiguous_records(text):
    assert parse_slurm_energy(text, "46253902") is None


def test_slurm_rejects_wrong_job_or_partial_node_coverage():
    assert parse_slurm_energy(BATCH, "123") is None
    assert parse_slurm_energy(BATCH, "46253902", 6) is None
    assert parse_slurm_energy("malformed output", "46253902") is None


def test_explicit_work_does_not_include_job_runtime_overhead():
    energy = parse_slurm_energy(BATCH, "46253902")
    years = 31 / 365
    result = edp_metadata(energy, simulated_years=years)
    assert float(result["simulated_years"]) == years
    assert result["simulated_years_source"] == "explicit_interval"
    assert result["slurm_elapsed_seconds"] == "1404.0"
    assert edp_value(result) == pytest.approx(6093753 * 1404 / years**2)
    assert edp_metadata(energy)["edp_status"] == "N/A: explicit simulated duration required"


def test_slurm_chunk_aggregation_preserves_source_and_sums_explicit_work():
    energy = parse_slurm_energy(BATCH, "46253902")
    first = {"sypd": "999", **edp_metadata(energy, simulated_years=0.5)}
    second = {**first, "slurm_job_id": "46253903"}
    result = aggregate_edp([first, second])
    assert result["energy_source"] == "slurm_sacct"
    assert result["energy_scope"] == "slurm_job_total"
    assert float(result["simulated_years"]) == 1
    assert edp_value(result) == pytest.approx(2 * energy.energy_joules * 2 * energy.elapsed_seconds)
    assert aggregate_edp([first, first])["edp_status"].startswith("N/A: one energy observation reused")
    second["energy_source"] = "historical"
    assert aggregate_edp([first, second])["edp_status"].startswith("N/A: incompatible energy")


@pytest.mark.parametrize("start,size,unit,days", [("18500101", 1, "month", 31),
    ("20000201", 1, "month", 29), ("20000101", 1, "year", 366),
    ("18500101", 2, "day", 2), ("18500101", 12, "hour", 0.5)])
def test_schedule_duration(start, size, unit, days):
    assert scheduled_simulated_years(start, size, unit) == pytest.approx(days / 365)


def test_invalid_schedule_and_job_id():
    with pytest.raises(ValueError):
        scheduled_simulated_years("18500101", 0, "month")
    with pytest.raises(ValueError):
        scheduled_simulated_years("18500101", 1, "unknown")
    with pytest.raises(ValueError):
        slurm_accounting_command("1; echo bad")


def test_collector_queries_slurm_and_retains_raw_evidence(tmp_path, monkeypatch):
    packing = tmp_path / "packing.yml"
    packing.write_text(yaml.safe_dump({"nodes": 5}))
    table = tmp_path / "table.csv"
    table.write_text("component_name,sypd\ncoupled,6\n")
    args = Namespace(case="ece4-as4", edp_unavailable_reason="", slurm_job_id="46253902", slurm_host="glogin4",
        slurm_user="user", packing=packing, table=table, dataset=tmp_path / "measurements.csv",
        simulated_years=None, simulation_start="18500101", chunk_size=1, chunk_unit="month")
    def run(command, **kwargs):
        assert "sacct -X" in command[-1] and "ConsumedEnergyRaw" in command[-1]
        return SimpleNamespace(returncode=0, stdout=BATCH + STEPS, stderr="")
    monkeypatch.setattr("src.cli.collect_metrics_autosubmit.subprocess.run", run)
    result = slurm_edp(args)
    assert result["energy_source"] == "slurm_sacct"
    assert float(result["simulated_years"]) == pytest.approx(31 / 365)
    assert (tmp_path / "energy/46253902.json").is_file()
    monkeypatch.setattr("src.cli.collect_metrics_autosubmit.subprocess.run",
                        lambda *a, **kw: SimpleNamespace(returncode=1, stdout="", stderr="DB unavailable"))
    assert slurm_edp(args)["edp_status"] == "N/A: Slurm accounting query failed"
    args.case = "toy-model"
    assert slurm_edp(args)["edp_status"] == "N/A: synthetic measurements"
    assert edp_value({**result, "measurement_source": "synthetic"}) is None


def test_scriptengine_first_leg_duration_is_explicit():
    from src.scriptengine.configs import load_experiment_layout
    layout = load_experiment_layout("""- base.context:
    scratch: /scratch
    experiment:
      run_dir: /scratch/run
      schedule:
        all: !rrule |
          DTSTART:18500101
          RRULE:FREQ=MONTHLY;UNTIL=18500201;INTERVAL=1
""", "/runtime")
    assert layout.simulated_years == pytest.approx(31 / 365)


def test_non_finite_edp_is_unavailable():
    from src.metrics.edp import JobEnergy
    energy = JobEnergy("1", 1e308, 1e308, "slurm_sacct")
    assert edp_metadata(energy, simulated_years=1)["edp_status"] == "N/A: non-finite energy-delay product"
