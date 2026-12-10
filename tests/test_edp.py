from src.cli.final_report_autosubmit import aggregate_simulation_rows, edp_report
from src.metrics.edp import JobEnergy, aggregate_edp, edp_metadata, edp_value, parse_slurm_energy


def test_parse_slurm_energy_accepts_completed_job_record():
    energy = parse_slurm_energy("44385753|COMPLETED|0:0|4|673|2295288\n", "44385753")

    assert energy == JobEnergy("44385753", 673.0, 2295288.0, nodes=4)


def test_edp_uses_energy_and_delay_per_simulated_year():
    metadata = edp_metadata(JobEnergy("1", 3600, 3600), simulated_years=1)

    assert metadata["edp_status"] == "available"
    assert float(metadata["energy_joules_per_simulated_year"]) == 3600.0
    assert float(metadata["delay_seconds_per_simulated_year"]) == 3600.0
    assert float(metadata["edp_joule_seconds_per_simulated_year_squared"]) == 12_960_000.0


def test_edp_is_na_without_valid_slurm_energy():
    metadata = edp_metadata(None, "Slurm energy unavailable")

    assert metadata == {"edp_status": "N/A: Slurm energy unavailable"}
    assert edp_value(metadata) is None


def test_aggregate_edp_uses_total_energy_and_simulated_work():
    first = {"sypd": "24", **edp_metadata(JobEnergy("1", 3600, 3600), simulated_years=1)}
    second = {"sypd": "12", **edp_metadata(JobEnergy("2", 7200, 7200), simulated_years=1)}

    metadata = aggregate_edp([first, second])

    assert metadata["edp_status"] == "available"
    assert float(metadata["energy_joules"]) == 10_800.0
    assert float(metadata["slurm_elapsed_seconds"]) == 10_800.0
    assert float(metadata["energy_joules_per_simulated_year"]) == 5400.0
    assert float(metadata["delay_seconds_per_simulated_year"]) == 5400.0
    assert float(metadata["edp_joule_seconds_per_simulated_year_squared"]) == 29_160_000.0


def test_final_report_aggregates_and_reports_edp_without_using_it_for_selection():
    rows = [
        {
            "phase": "balancing", "iteration": "1", "member": "1", "chunk": str(chunk),
            "component_name": "coupled", "sypd": "24", "chsy": "10", "cpl_cost": "1",
            **edp_metadata(JobEnergy(str(chunk), 3600, 3600), simulated_years=1),
        }
        for chunk in (1, 2)
    ]

    coupled = aggregate_simulation_rows(rows)
    report = edp_report(coupled, coupled[0])

    assert edp_value(coupled[0]) == 12_960_000.0
    assert report["selection_use"] == "reporting only; never used for candidate or final selection"
    assert report["selected_measured"]["value"] == 12_960_000.0


def test_aggregate_edp_is_na_when_a_chunk_has_no_attributable_energy():
    available = {"sypd": "24", **edp_metadata(JobEnergy("1", 3600, 3600), simulated_years=1)}
    unavailable = {"sypd": "24", "edp_status": "N/A: Slurm job ID not provided"}

    metadata = aggregate_edp([available, unavailable])

    assert metadata == {"edp_status": "N/A: Slurm job ID not provided"}


def test_dataset_records_edp_on_coupled_row_only(tmp_path):
    import csv

    from src.metrics.dataset import append_table

    table = tmp_path / "table.csv"
    dataset = tmp_path / "measurements.csv"
    fields = ("component_name", "nproc", "nthreads", "ncores", "sypd", "chsy", "cpl_cost")
    with table.open("w", newline="", encoding="utf8") as stream:
        writer = csv.DictWriter(stream, fieldnames=fields)
        writer.writeheader()
        writer.writerows([
            {"component_name": "oifs", "nproc": "4", "nthreads": "1", "ncores": "4", "sypd": "24", "chsy": "4", "cpl_cost": "1"},
            {"component_name": "coupled", "nproc": "4", "nthreads": "1", "ncores": "4", "sypd": "24", "chsy": "4", "cpl_cost": "1"},
        ])
    append_table(
        table,
        dataset,
        {"phase": "scalability", "iteration": 1, "member": 1, "chunk": 1, "packing": "packing.yml"},
        edp_metadata(JobEnergy("1", 3600, 3600), simulated_years=1),
    )
    with dataset.open(newline="", encoding="utf8") as stream:
        rows = {row["component_name"]: row for row in csv.DictReader(stream)}

    assert rows["coupled"]["edp_status"] == "available"
    assert rows["oifs"]["edp_status"] == ""
