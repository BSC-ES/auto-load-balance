import csv
from pathlib import Path

import pytest

from src.metrics.dataset import append_table


def write_table(path: Path, sypd: str = "1.0") -> None:
    with path.open("w", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=("component_name", "nproc", "nthreads", "ncores", "sypd", "chsy", "cpl_cost"))
        writer.writeheader()
        writer.writerow({"component_name": "oifs", "nproc": "4", "nthreads": "4", "ncores": "16", "sypd": sypd, "chsy": "4", "cpl_cost": "1"})
        writer.writerow({"component_name": "Coupled", "nproc": "4", "nthreads": "1", "ncores": "16", "sypd": sypd, "chsy": "16", "cpl_cost": "1"})


def test_append_replaces_same_measurement_identity(tmp_path):
    table = tmp_path / "table.csv"
    dataset = tmp_path / "measurements.csv"
    metadata = {"phase": "scalability", "iteration": 1, "member": 1, "chunk": 1, "packing": "packing.yml"}
    write_table(table, "1.0")
    assert append_table(table, dataset, metadata) == 2
    write_table(table, "2.0")
    assert append_table(table, dataset, metadata) == 2
    with dataset.open(newline="") as stream:
        rows = list(csv.DictReader(stream))
    assert len(rows) == 2
    assert {row["sypd"] for row in rows} == {"2.0"}


@pytest.mark.parametrize("incoming", [
    {},
    {"measurement_source": "synthetic", "measurement_scenario": "different"},
])
def test_synthetic_dataset_rejects_mixing_even_on_upsert(tmp_path, incoming):
    table = tmp_path / "table.csv"
    dataset = tmp_path / "measurements.csv"
    write_table(table)
    append_table(table, dataset, {"measurement_source": "synthetic", "measurement_scenario": "original"})
    before = dataset.read_bytes()
    with pytest.raises(ValueError, match="cannot mix"):
        append_table(table, dataset, incoming)
    assert dataset.read_bytes() == before
