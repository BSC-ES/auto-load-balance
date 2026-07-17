import csv
from pathlib import Path

import yaml

from src.cli.collect_metrics_autosubmit import validate_table
from src.config.config_manager import ConfigManager
from src.packing import build_packing

ROOT = Path(__file__).resolve().parents[1]


def test_lucia_table_uses_oifs_threads_once(tmp_path):
    config = ConfigManager.load_config(ROOT / "config.yml")
    packing = build_packing(config, 4)
    packing_path = tmp_path / "packing.yml"
    packing_path.write_text(yaml.safe_dump(packing.as_dict()))
    table = tmp_path / "table.csv"
    fields = ("component_name", "nproc", "nthreads", "ncores", "sypd", "chsy", "cpl_cost")
    with table.open("w", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=fields)
        writer.writeheader()
        for component in ("oifs", "nemo", "rnfm", "lpjg", "xios"):
            ranks = packing.ranks[component]
            threads = 4 if component == "oifs" else 1
            writer.writerow({"component_name": component, "nproc": ranks, "nthreads": threads,
                             "ncores": ranks * threads, "sypd": 1, "chsy": ranks * threads * 24, "cpl_cost": 1})
        writer.writerow({"component_name": "Coupled", "nproc": sum(packing.ranks.values()), "nthreads": 1,
                         "ncores": sum(packing.cores.values()), "sypd": 1, "chsy": sum(packing.cores.values()) * 24, "cpl_cost": 1})
    validate_table(table, packing_path, ROOT / "config.yml")
