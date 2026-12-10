"""Compatibility CLI for Autosubmit candidate generation."""
from __future__ import annotations

import argparse
import base64
import configparser
import subprocess
from pathlib import Path

import yaml
from ..config.cases import CASE_NAMES, CaseName, resolve_case
from ..allocation import raw_allocation, write_raw_allocation
from ..metrics.dataset import canonical_component as canonical_component
from ..metrics.validation import read_measurements
from ..balancers.pipeline import analyze_measurements, candidate_record
from ..packing import PackingError as PackingError, build_packing, write_packing
from ..plotters.function_fit import write_diagnostics
from ..balancers import function_fit as _core
from ..balancers.function_fit import outlier_members, prediction_metadata, random_candidate_space, sample_key


def __getattr__(name):
    """Retain established helper imports while the CLI remains a thin adapter."""
    if name.startswith("_"):
        raise AttributeError(name)
    return getattr(_core, name)


def __dir__():
    return sorted(set(globals()) | {name for name in vars(_core) if not name.startswith("_")})

def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--rootdir", required=True, type=Path)
    parser.add_argument("--workspace", type=Path)
    parser.add_argument("--output-dir", type=Path)
    parser.add_argument("--case", required=True, choices=CASE_NAMES)
    parser.add_argument("--config", type=Path, default=None)
    parser.add_argument("--hpc-user", default="")
    parser.add_argument("--hpc-host", default="")
    parser.add_argument("--hpc-root", default="")
    parser.add_argument("--iteration", required=True, type=int)
    parser.add_argument("--expid", default="")
    return parser.parse_args()

def update_balancing_processors(root: Path, iteration: int, candidates: list[dict[str, int]], config, case: CaseName = "ece4-as4", output_dir: Path | None = None) -> Path:
    """Atomically refresh pending backend job resources and AS3 rendered SIM templates."""
    if case == "ece3-as3":
        expid = root.name
        jobs_path = root / "conf" / f"jobs_{expid}.conf"
        parser = configparser.RawConfigParser(); parser.optionxform = str
        parser.read(jobs_path)
        source = root / "proj" / "auto-ecearth3" / "sources/runtime/autosubmit/ece-esm.sh"
        if not source.exists():
            raise FileNotFoundError(f"Auto-EC-Earth3 runtime script is unavailable: {source}")
        template_body = source.read_text(encoding="utf8")
        template_dir = (output_dir / "as3/templates" if output_dir else root / "auto_lb_workflow/out/as3/templates"); template_dir.mkdir(parents=True, exist_ok=True)
        for member, candidate in enumerate(candidates, start=1):
            task = f"SIM_BALANCING_{iteration}_{member}"
            processors = candidate["nodes"] * config.platform.cores_per_node
            rendered = template_dir / f"{task}.tmpl.sh"
            body = template_body.replace("source ./ecconf.cfg\n\nconfigure", f"source ./ecconf.cfg\n\nconfigure\nexport run_dir=\"${{CURRENT_ROOTDIR}}/${{run_start_date_as}}/${{member}}/runtime_{task}\"", 1)
            rendered.write_text(f"export MY_IFS_NPROC={candidate['oifs']}\nexport MY_NEM_NPROC={candidate['nemo']}\n" + body, encoding="utf8")
            parser.set(task, "FILE", str(rendered))
            parser.set(task, "PROCESSORS", str(processors))
        temporary = jobs_path.with_suffix(".conf.tmp")
        with temporary.open("w", encoding="utf8") as stream: parser.write(stream)
        temporary.replace(jobs_path)
        return jobs_path
    expdefs = sorted((root / "conf").glob("expdef_*.yml"))
    if len(expdefs) != 1: raise ValueError("expected exactly one conf/expdef_*.yml")
    expid = yaml.safe_load(expdefs[0].read_text(encoding="utf8"))["DEFAULT"]["EXPID"]
    jobs_path = root / "conf" / f"jobs_{expid}.yml"; jobs = yaml.safe_load(jobs_path.read_text(encoding="utf8"))
    for member, candidate in enumerate(candidates, start=1):
        jobs["JOBS"][f"SIM_BALANCING_{iteration}_{member}"]["PROCESSORS"] = candidate["nodes"] * config.platform.cores_per_node
    temporary = jobs_path.with_suffix(jobs_path.suffix + ".tmp"); temporary.write_text(yaml.safe_dump(jobs, sort_keys=False), encoding="utf8"); temporary.replace(jobs_path)
    return jobs_path

def materialize_remote_groups(packing, task: str, hpc_user: str, hpc_host: str, hpc_root: str, local_dir: Path) -> None:
    if not (hpc_user and hpc_host and hpc_root):
        return
    groups = yaml.safe_dump(packing.groups, default_flow_style=True).strip()
    encoded = base64.b64encode(groups.encode()).decode()
    script = local_dir / f"{task}.sh"
    script.write_text(f"AUTOLB_GROUPS=\"$(printf %s {encoded} | base64 --decode)\"\n", encoding="utf8")
    remote_dir = f"{hpc_root}/auto_lb/packings"
    host = f"{hpc_user}@{hpc_host}"
    subprocess.run(["ssh", host, "mkdir", "-p", remote_dir], check=True)
    subprocess.run(["scp", str(script), f"{host}:{remote_dir}/{script.name}"], check=True)

def main() -> None:
    args = parse_args()
    root = args.rootdir.resolve()
    workflow = args.workspace.resolve() if args.workspace else root / "auto_lb_workflow"
    output_dir = args.output_dir.resolve() if args.output_dir else workflow / "out"
    spec, config, config_path = resolve_case(workflow, args.case, args.config)
    case = spec.name
    if spec.adapter == "rank-only":
        raise ValueError("use python -m src.cli.run_balancer for --case balancer")
    if args.iteration < 1 or args.iteration > config.balancing.iterations:
        raise ValueError(f"iteration must be in [1, {config.balancing.iterations}]")
    dataset = output_dir / "measurements.csv"
    rows = read_measurements(dataset, config.components.balanced)
    regressions = outlier_members(rows, config.components.balanced)
    registry_path = output_dir / "infeasible_layouts.yml"
    registry = yaml.safe_load(registry_path.read_text(encoding="utf8")) if registry_path.exists() else {"layouts": []}
    infeasible = {
        (int(item["nodes"]), *(int(item[component]) for component in config.components.balanced))
        for item in registry.get("layouts", [])
        if all(component in item for component in config.components.balanced)
    }
    analysis_args = {}
    if config.balancing.method == "min_max":
        from ..balancers.min_max import previous_steps
        analysis_args["min_max_steps"] = previous_steps(output_dir, args.iteration)
    analysis = analyze_measurements(config, rows, case, infeasible=infeasible, **analysis_args)
    models, excluded, candidates = analysis.models, analysis.excluded, analysis.candidates
    write_diagnostics(workflow, rows, candidates, models, random_candidate_space(config, models, config.balancing.optimizer_samples, case, rows), excluded, args.iteration, config, case=case, output_dir=output_dir, candidate_dir=output_dir)
    packing_dir = output_dir / ("as3" if case == "ece3-as3" else "autosubmit") / "packings"
    result = []
    for member, candidate in enumerate(candidates, start=1):
        nodes = candidate["nodes"]
        ranks = {name: candidate[name] for name in config.components.balanced}
        if case == "ece3-as3":
            packing = raw_allocation(config, nodes, ranks)
            path = packing_dir / f"balancing_{args.iteration}_{member}.yml"
            path.parent.mkdir(parents=True, exist_ok=True)
            write_raw_allocation(path, packing)
        else:
            packing = build_packing(config, nodes, ranks)
            path = packing_dir / f"balancing_{args.iteration}_{member}.yml"
            path.parent.mkdir(parents=True, exist_ok=True)
            write_packing(path, packing)
            materialize_remote_groups(packing, f"SIM_BALANCING_{args.iteration}_{member}", args.hpc_user, args.hpc_host, args.hpc_root, packing_dir)
        result.append(candidate_record(config, models, candidate, member, path))
    output = output_dir / f"candidates_{args.iteration}.yml"
    output.write_text(yaml.safe_dump({"case": case, "config": str(config_path), "iteration": args.iteration, "candidates": result}, sort_keys=False), encoding="utf8")
    jobs_path = update_balancing_processors(root, args.iteration, candidates, config, case, output_dir)
    audit = {
        "case": case,
        "config": str(config_path),
        "iteration": args.iteration,
        "samples": len({sample_key(row) for row in rows}),
        "component_rows": {name: sum(row["component_name"] == name for row in rows) for name in config.components.balanced},
        "joint_scaling_regressions": [dict(zip(("phase", "iteration", "member", "chunk"), key)) for key in sorted(regressions)],
        "excluded_fit_outliers": [dict(zip(("phase", "iteration", "member", "chunk"), key)) for key in sorted(excluded)],
        "fit_parameters": {name: {"sypd_amdahl": [float(value) for value in values[0]], "chsy_exponential": [float(value) for value in values[1]]} for name, values in models.items()},
        "prediction_model": prediction_metadata(config, models) if models else None,
        "candidate_minimum_rank_distance": config.balancing.minimum_candidate_rank_distance,
        "candidates": result,
        "autosubmit_jobs": str(jobs_path),
        "note": "Coupled rows are retained for diagnostics and final ranking; component models use only their matching component rows." if models else "min_max transfers cores using measured coupling wait cost; performance predictions are unavailable.",
    }
    (output_dir / f"lb_audit_{args.iteration}.yml").write_text(yaml.safe_dump(audit, sort_keys=False), encoding="utf8")
    print(yaml.safe_dump(audit, sort_keys=False), end="")
    print(f"Generated {len(result)} packable candidates for iteration {args.iteration}")


__all__ = [name for name in __dir__() if not name.startswith("_")]


if __name__ == "__main__":
    main()
