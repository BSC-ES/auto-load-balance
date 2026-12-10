from __future__ import annotations

import argparse
import csv
import json
import subprocess
from pathlib import Path

import yaml

from ..metrics.validation import validate_metric_rows, validate_resources

from ..config.cases import CASE_NAMES, CaseName, resolve_case
from ..config.config_manager import ConfigManager
from ..metrics.dataset import append_table, canonical_component
from ..metrics.edp import edp_metadata, parse_slurm_energy, scheduled_simulated_years, slurm_accounting_command


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Validate and accumulate a Lucia Lite table.")
    parser.add_argument("--case", required=True, choices=CASE_NAMES)
    parser.add_argument("--config", type=Path, default=None)
    parser.add_argument("--packing", required=True, type=Path)
    parser.add_argument("--table", required=True, type=Path)
    parser.add_argument("--dataset", required=True, type=Path)
    parser.add_argument("--phase", required=True, choices=("scalability", "balancing"))
    parser.add_argument("--iteration", type=int, required=True)
    parser.add_argument("--member", type=int, required=True)
    parser.add_argument("--chunk", type=int, required=True)
    parser.add_argument("--simulated-years", type=float, default=None)
    parser.add_argument("--simulation-start", default="")
    parser.add_argument("--chunk-size", type=int, default=None)
    parser.add_argument("--chunk-unit", default="")
    parser.add_argument("--slurm-job-id", default="")
    parser.add_argument("--slurm-host", default="")
    parser.add_argument("--slurm-user", default="")
    parser.add_argument("--edp-unavailable-reason", default="")
    return parser.parse_args()


def slurm_edp(args: argparse.Namespace) -> dict[str, str]:
    if args.case == "toy-model" or (args.table.parent.parent / "autolb-provenance.json").is_file():
        return edp_metadata(None, "synthetic measurements")
    if args.edp_unavailable_reason:
        return edp_metadata(None, args.edp_unavailable_reason)
    if not args.slurm_job_id:
        return edp_metadata(None, "Slurm job ID not provided")
    try:
        command_text = slurm_accounting_command(str(args.slurm_job_id))
    except ValueError:
        return edp_metadata(None, "invalid Slurm job ID")
    command = ["bash", "-lc", command_text]
    if args.slurm_host:
        target = f"{args.slurm_user}@{args.slurm_host}" if args.slurm_user else args.slurm_host
        command = ["ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=10", target, command_text]
    try:
        result = subprocess.run(command, text=True, capture_output=True, check=False, timeout=30)
    except (OSError, subprocess.TimeoutExpired):
        return edp_metadata(None, "Slurm accounting query failed")
    if result.returncode:
        return edp_metadata(None, "Slurm accounting query failed")
    packing = yaml.safe_load(args.packing.read_text())
    energy = (parse_slurm_energy(result.stdout, str(args.slurm_job_id), packing["nodes"])
              if packing.get("nodes") else None)
    evidence = args.dataset.parent / "energy" / f"{args.slurm_job_id}.json"
    try:
        evidence.parent.mkdir(parents=True, exist_ok=True)
        evidence.write_text(json.dumps({"source": "slurm_sacct", "command": command_text,
                                       "stdout": result.stdout, "stderr": result.stderr}, indent=2) + "\n")
    except OSError:
        return edp_metadata(None, "cannot save Slurm accounting evidence")
    years = args.simulated_years
    if years is None and args.simulation_start and args.chunk_size is not None:
        try:
            years = scheduled_simulated_years(args.simulation_start, args.chunk_size, args.chunk_unit)
        except (ValueError, OverflowError):
            return edp_metadata(None, "invalid simulation interval")
    return edp_metadata(energy, "Slurm allocation energy unavailable or incomplete", simulated_years=years)


def validate_table(table: Path, packing: Path, config_path: Path, case: CaseName = "ece4-as4") -> None:
    """Validate allocation accounting, including legacy resource-only tables."""
    config = ConfigManager.load_config(config_path, case=case)
    packing_data = yaml.safe_load(packing.read_text(encoding="utf8"))
    expected = packing_data["ranks"]
    with table.open(newline="", encoding="utf8") as stream:
        rows = list(csv.DictReader(stream))
    reconciled_nemo = None
    for row in rows:
        component = canonical_component(row["component_name"])
        if component not in expected:
            continue
        checked = validate_resources(row)
        nproc, nthreads, ncores = (checked[name] for name in ("nproc", "nthreads", "ncores"))
        expected_threads = 1 if case == "ece3-as3" else config.threads_for(component)
        if nthreads != expected_threads or ncores != nproc * nthreads:
            raise ValueError(f"Lucia accounting mismatch for {component}: {row}")
        if nproc == expected[component]:
            continue
        # EC-Earth3 ELPiN rounds a requested NEMO rank count down to a valid
        # ocean decomposition. Persist that measured effective allocation.
        if (case == "ece3-as3" and component == "nemo"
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
    _, config, config_path = resolve_case(Path.cwd(), args.case, args.config)
    validate_table(args.table, args.packing, config_path, args.case)
    with args.table.open(newline="", encoding="utf8") as stream:
        validate_metric_rows(list(csv.DictReader(stream)), config.components.balanced, unique_components=True)
    rows = append_table(args.table, args.dataset, {
        "phase": args.phase,
        "iteration": args.iteration,
        "member": args.member,
        "chunk": args.chunk,
        "packing": args.packing,
    }, coupled_metadata=slurm_edp(args))
    print(f"Accumulated {rows} Lucia rows in {args.dataset}")


if __name__ == "__main__":
    main()
