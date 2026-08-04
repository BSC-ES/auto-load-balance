from __future__ import annotations

import argparse
import csv
from pathlib import Path

import yaml

from ..config.config_manager import ConfigManager
from ..metrics.dataset import append_table, canonical_component


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Validate and accumulate a Lucia Lite table.")
    parser.add_argument("--config", required=True, type=Path)
    parser.add_argument("--packing", required=True, type=Path)
    parser.add_argument("--table", required=True, type=Path)
    parser.add_argument("--dataset", required=True, type=Path)
    parser.add_argument("--phase", required=True, choices=("scalability", "balancing"))
    parser.add_argument("--iteration", type=int, required=True)
    parser.add_argument("--member", type=int, required=True)
    parser.add_argument("--chunk", type=int, required=True)
    return parser.parse_args()


def validate_table(table: Path, packing: Path, config_path: Path) -> None:
    config = ConfigManager.load_config(config_path)
    packing_data = yaml.safe_load(packing.read_text(encoding="utf8"))
    expected = packing_data["ranks"]
    with table.open(newline="", encoding="utf8") as stream:
        rows = list(csv.DictReader(stream))
    reconciled_nemo = None
    for row in rows:
        component = canonical_component(row["component_name"])
        if component not in expected:
            continue
        nproc = int(row["nproc"])
        nthreads = int(row["nthreads"])
        ncores = int(row["ncores"])
        expected_threads = config.configuration.oifs.omp_num_threads if component == "oifs" else 1
        if nthreads != expected_threads or ncores != nproc * nthreads:
            raise ValueError(f"Lucia accounting mismatch for {component}: {row}")
        if nproc == expected[component]:
            continue
        # EC-Earth3 ELPiN rounds a requested NEMO rank count down to a valid
        # ocean decomposition. Persist that measured effective allocation.
        if (config.execution.backend == "autosubmit3" and component == "nemo"
                and 0 < nproc < expected[component]):
            reconciled_nemo = nproc
            continue
        raise ValueError(f"Lucia accounting mismatch for {component}: {row}")
    if reconciled_nemo is not None:
        packing_data.setdefault("requested_ranks", dict(expected))
        packing_data["ranks"]["nemo"] = reconciled_nemo
        if "nemo" in packing_data.get("cores", {}):
            packing_data["cores"]["nemo"] = reconciled_nemo
        if "allocated_cores" in packing_data and "idle_cores" in packing_data:
            packing_data["idle_cores"] = packing_data["allocated_cores"] - sum(packing_data["cores"].values())
        packing.write_text(yaml.safe_dump(packing_data, sort_keys=False), encoding="utf8")


def main() -> None:
    args = parse_args()
    validate_table(args.table, args.packing, args.config)
    rows = append_table(args.table, args.dataset, {
        "phase": args.phase,
        "iteration": args.iteration,
        "member": args.member,
        "chunk": args.chunk,
        "packing": args.packing,
    })
    print(f"Accumulated {rows} Lucia rows in {args.dataset}")


if __name__ == "__main__":
    main()
