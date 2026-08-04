import csv
from pathlib import Path

import yaml

from src.cli.collect_metrics_autosubmit import validate_table
from src.config.config_manager import ConfigManager
from src.packing import build_packing

ROOT = Path(__file__).resolve().parents[1]
AS4_CONFIG = ROOT / "config" / "ecearth4-as4.yml"
AS3_CONFIG = ROOT / "config" / "ecearth3-as3.yml"

def test_lucia_table_uses_oifs_threads_once(tmp_path):
    config = ConfigManager.load_config(AS4_CONFIG)
    packing = build_packing(config, 4)
    packing_path = tmp_path / "packing.yml"
    packing_path.write_text(yaml.safe_dump(packing.as_dict()))
    table = tmp_path / "table.csv"
    fields = ("component_name", "nproc", "nthreads", "ncores", "sypd", "chsy", "cpl_cost")
    with table.open("w", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=fields)
        writer.writeheader()
        for component in packing.ranks:
            ranks = packing.ranks[component]
            threads = 4 if component == "oifs" else 1
            writer.writerow({"component_name": component, "nproc": ranks, "nthreads": threads,
                             "ncores": ranks * threads, "sypd": 1, "chsy": ranks * threads * 24, "cpl_cost": 1})
        writer.writerow({"component_name": "Coupled", "nproc": sum(packing.ranks.values()), "nthreads": 1,
                         "ncores": sum(packing.cores.values()), "sypd": 1, "chsy": sum(packing.cores.values()) * 24, "cpl_cost": 1})
    validate_table(table, packing_path, AS4_CONFIG)


def test_autosubmit3_reconciles_elpin_nemo_ranks(tmp_path):
    config = ConfigManager.load_config(AS3_CONFIG)
    packing = {"ranks": {"oifs": 448, "nemo": 437}, "cores": {"oifs": 448, "nemo": 437},
               "allocated_cores": 896, "idle_cores": 11}
    packing_path = tmp_path / "packing.yml"
    packing_path.write_text(yaml.safe_dump(packing, sort_keys=False))
    table = tmp_path / "table.csv"
    table.write_text("component_name,nproc,nthreads,ncores\natmifs,448,1,448\noceanx,433,1,433\n")
    validate_table(table, packing_path, AS3_CONFIG, "ece3-as3")
    reconciled = yaml.safe_load(packing_path.read_text())
    assert reconciled["requested_ranks"]["nemo"] == 437
    assert reconciled["ranks"]["nemo"] == 433
    assert reconciled["cores"]["nemo"] == 433
    assert reconciled["idle_cores"] == 15
