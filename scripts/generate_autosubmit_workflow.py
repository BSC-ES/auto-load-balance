#!/usr/bin/env python3
"""Generate the Autosubmit 4 AutoLB graph and authoritative MN5 packings."""
from __future__ import annotations

import argparse
import base64
import copy
import sys
from pathlib import Path

import yaml

REPOSITORY = Path(__file__).resolve().parents[1]
if str(REPOSITORY) not in sys.path:
    sys.path.insert(0, str(REPOSITORY))

if __package__ and __package__.startswith("autolb."):
    from ..config.config_manager import ConfigManager
    from ..packing import build_packing, scalability_node_counts, write_packing
    from ..resources import resource_path, runtime_scripts
else:
    from src.config.config_manager import ConfigManager
    from src.packing import build_packing, scalability_node_counts, write_packing
    from src.resources import resource_path, runtime_scripts

FOUNDATION_JOBS = ("SYNCHRONIZE", "CONFIG_SETUP", "REMOTE_SETUP")
FOUNDATION_FIELDS = {
    "SYNCHRONIZE": {"FILE", "WALLCLOCK", "PLATFORM", "RUNNING", "PROCESSORS"},
    "CONFIG_SETUP": {"FILE", "DEPENDENCIES", "RUNNING", "WALLCLOCK", "PLATFORM", "PROCESSORS"},
    "REMOTE_SETUP": {"FILE", "DEPENDENCIES", "WALLCLOCK", "RUNNING", "PLATFORM", "PROCESSORS"},
}


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--experiment-root", type=Path, default=REPOSITORY.parent)
    parser.add_argument("--config", type=Path, default=REPOSITORY / "config" / "ecearth4-as4.yml")
    parser.add_argument("--output-dir", type=Path, default=None)
    parser.add_argument("--workspace", type=Path)
    parser.add_argument("--write", action="store_true", help="Atomically replace conf/jobs_<expid>.yml")
    return parser.parse_args()


def experiment_definition(root: Path) -> tuple[str, str]:
    files = sorted((root / "conf").glob("expdef_*.yml"))
    if len(files) != 1:
        raise ValueError("expected exactly one conf/expdef_*.yml")
    with files[0].open(encoding="utf8") as stream:
        data = yaml.safe_load(stream)
    default = data.get("DEFAULT", {})
    expid = default.get("EXPID")
    hpcarch = default.get("HPCARCH")
    if not expid or not hpcarch:
        raise ValueError(f"DEFAULT.EXPID and DEFAULT.HPCARCH are required in {files[0]}")
    return str(expid), str(hpcarch)


def load_baseline(path: Path) -> dict[str, dict[str, object]]:
    with path.open(encoding="utf8") as stream:
        jobs = yaml.safe_load(stream) or {}
    source = jobs.get("JOBS", {})
    if not isinstance(source, dict):
        raise ValueError(f"JOBS must be a mapping in {path}")
    for name in FOUNDATION_JOBS:
        if name not in source:
            raise ValueError(f"baseline job {name} is required")
    return copy.deepcopy(source)


def merge_job(existing: dict[str, object] | None, managed: dict[str, object]) -> dict[str, object]:
    """Keep user-defined job attributes while replacing AutoLB-managed fields."""
    result = copy.deepcopy(existing) if existing else {}
    result.update(managed)
    return result


def foundation_job(existing: dict[str, object], name: str) -> dict[str, object]:
    allowed = FOUNDATION_FIELDS[name]
    managed = {key: copy.deepcopy(value) for key, value in existing.items() if key in allowed}
    return merge_job(existing, managed)


def inherited_sim_job(existing_jobs: dict[str, dict[str, object]], task: str) -> dict[str, object]:
    """Return the copied experiment's SIM properties for an AutoLB SIM."""
    phase_names = (
        ["SIM_SCALABILITY_1", "SIM_SCALABILITY", "SIM"]
        if task.startswith("SIM_SCALABILITY_")
        else ["SIM_BALANCING_1_1", "SIM_BALANCING_1", "SIM_BALANCING", "SIM"]
    )
    names = [task, *phase_names]
    names.extend(
        name for name in sorted(existing_jobs)
        if name.startswith("SIM") and not name.startswith("POST_") and name not in names
    )
    for name in names:
        job = existing_jobs.get(name)
        if isinstance(job, dict):
            return copy.deepcopy(job)
    return {}


def sim_job(
    template: str,
    processors: int,
    dependencies: str,
    inherited: dict[str, object] | None = None,
) -> dict[str, object]:
    """Build an AutoLB SIM while retaining non-AutoLB source properties."""
    result = copy.deepcopy(inherited or {})
    result.setdefault("WALLCLOCK", "02:00")
    result.setdefault("CHECK", "on_submission")
    result.setdefault("QUEUE", "gp_debug")
    result.setdefault("CUSTOM_DIRECTIVES", "#SBATCH --hint=nomultithread")
    # AutoLB must own the executable, dependency graph, allocation and AS4 job
    # cardinality. All other fields come from the copied SIM definition.
    result.update({
        "FILE": template,
        "DEPENDENCIES": dependencies,
        "RUNNING": "member",
        "PROCESSORS": processors,
    })
    return result


def post_job(sim_name: str, template: str) -> dict[str, object]:
    return {
        "FILE": template,
        "DEPENDENCIES": sim_name,
        "RUNNING": "member",
        "WALLCLOCK": "00:15",
        "CHECK": True,
        "PLATFORM": "LOCAL",
    }


def write_yaml(path: Path, value: object) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + ".tmp")
    with temporary.open("w", encoding="utf8") as stream:
        yaml.safe_dump(value, stream, sort_keys=False)
    temporary.replace(path)


def generate(root: Path, config_path: Path, output: Path, *, workspace: Path | None = None) -> tuple[Path, dict[str, object]]:
    config = ConfigManager.load_config(config_path, case="ece4-as4")
    expid, hpcarch = experiment_definition(root)
    baseline_path = root / "conf" / f"jobs_{expid}.yml"
    existing_jobs = load_baseline(baseline_path)
    jobs = {
        name: foundation_job(existing_jobs[name], name)
        for name in FOUNDATION_JOBS
    }
    jobs["REMOTE_SETUP"]["QUEUE"] = "gp_debug"
    synchronize_file = str(jobs["SYNCHRONIZE"]["FILE"])
    jobs["SYNCHRONIZE"]["FILE"] = synchronize_file.replace("platforms/%DEFAULT.HPCARCH%", f"platforms/{hpcarch.lower()}").replace("%DEFAULT.EXPID%_experiment.yml", "")
    output = output.resolve()
    jobs["SYNCHRONIZE"]["FILE"] = " ".join((synchronize_file.replace("platforms/%DEFAULT.HPCARCH%", f"platforms/{hpcarch.lower()}") + f" {expid}_experiment.yml").split())
    if config_path.resolve() != (output / "config.yml").resolve():
        ConfigManager.write_snapshot(config, output, name="config.yml")
    packing_dir = output / "packings"
    template_dir = output / "templates"
    scripts = runtime_scripts(workspace.resolve(), output.parent, "ece4-as4") if workspace else None
    base_sim_template = resource_path("scripts", "sim_autolb.tmpl.sh").read_text(encoding="utf8")
    base_post_template = (scripts / "post_lucia_as4.sh" if scripts else resource_path("scripts", "post_lucia_as4.sh")).read_text(encoding="utf8")
    manifest: dict[str, object] = {"version": 1, "config": str(config_path.resolve()), "instances": []}

    scalability_nodes = scalability_node_counts(
        config.scalability.min_nodes, config.scalability.max_nodes, config.scalability.members
    )
    post_names: list[str] = []
    for member, nodes in enumerate(scalability_nodes, start=1):
        task = f"SIM_SCALABILITY_{member}"
        packing = build_packing(config, nodes)
        packing_path = packing_dir / f"scalability_{member}.yml"
        write_packing(packing_path, packing)
        groups = yaml.safe_dump(packing.groups, default_flow_style=True).strip()
        encoded_groups = base64.b64encode(groups.encode()).decode()
        template_path = template_dir / f"{task.lower()}.tmpl.sh"
        template_path.parent.mkdir(parents=True, exist_ok=True)
        rendered = base_sim_template.replace('AUTOLB_GROUPS="%AUTOLB_GROUPS%"', f'AUTOLB_GROUPS="$(printf %s {encoded_groups} | base64 --decode)"').replace('%AUTOLB_OIFS_THREADS%', str(config.threads_for("oifs")))
        template_path.write_text(rendered, encoding="utf8")
        job_template = str(template_path) if workspace else f"../../auto_lb_workflow/out/autosubmit/templates/{task.lower()}.tmpl.sh"
        jobs[task] = merge_job(
            existing_jobs.get(task),
            sim_job(
                job_template,
                packing.allocated_cores,
                "CONFIG_SETUP REMOTE_SETUP",
                inherited_sim_job(existing_jobs, task),
            ),
        )
        post_name = f"POST_LUCIA_SCALABILITY_{member}"
        post_template = template_dir / f"{post_name.lower()}.tmpl.sh"
        post_template.write_text(base_post_template.replace("PACKING=%AUTOLB_PACKING%", f"PACKING=\"{packing_path}\""), encoding="utf8")
        jobs[post_name] = merge_job(
            existing_jobs.get(post_name),
            post_job(task, str(post_template) if workspace else f"../../auto_lb_workflow/out/autosubmit/templates/{post_name.lower()}.tmpl.sh"),
        )
        post_names.append(post_name)
        manifest["instances"].append({
            "task": task,
            "phase": "scalability",
            "iteration": 1,
            "member": member,
            "nodes": nodes,
            "packing": str(packing_path),
            "runtime": f"runtime_{task}",
            **packing.as_dict(),
        })

    load_balance_dependencies = " ".join(post_names)
    balancing_processors = config.scalability.max_nodes * config.platform.cores_per_node
    for iteration in range(1, config.balancing.iterations + 1):
        load_balance = f"LOAD_BALANCE_{iteration}"
        dependencies = load_balance_dependencies if iteration == 1 else " ".join(
            f"POST_LUCIA_BALANCING_{iteration - 1}_{member}" for member in range(1, config.balancing.members + 1)
        )
        jobs[load_balance] = merge_job(existing_jobs.get(load_balance), {
            "FILE": str(scripts / "load_balance_launch_as4.sh") if scripts else "../../auto_lb_workflow/scripts/load_balance_launch_as4.sh",
            "DEPENDENCIES": dependencies,
            "RUNNING": "once",
            "PLATFORM": "LOCAL",
        })
        for member in range(1, config.balancing.members + 1):
            task = f"SIM_BALANCING_{iteration}_{member}"
            packing_path = packing_dir / f"balancing_{iteration}_{member}.yml"
            template_path = template_dir / f"{task.lower()}.tmpl.sh"
            template_path.write_text(
                base_sim_template.replace("%AUTOLB_OIFS_THREADS%", str(config.threads_for("oifs"))),
                encoding="utf8",
            )
            jobs[task] = merge_job(
                existing_jobs.get(task),
                sim_job(
                    str(template_path) if workspace else f"../../auto_lb_workflow/out/autosubmit/templates/{task.lower()}.tmpl.sh",
                    balancing_processors,
                    load_balance,
                    inherited_sim_job(existing_jobs, task),
                ),
            )
            post_name = f"POST_LUCIA_BALANCING_{iteration}_{member}"
            post_template = template_dir / f"{post_name.lower()}.tmpl.sh"
            post_template.write_text(base_post_template.replace("PACKING=%AUTOLB_PACKING%", f"PACKING=\"{packing_path}\""), encoding="utf8")
            jobs[post_name] = merge_job(
                existing_jobs.get(post_name),
                post_job(task, str(post_template) if workspace else f"../../auto_lb_workflow/out/autosubmit/templates/{post_name.lower()}.tmpl.sh"),
            )
            manifest["instances"].append({
                "task": task,
                "phase": "balancing",
                "iteration": iteration,
                "member": member,
                "nodes": config.scalability.max_nodes,
                "packing": str(packing_path),
                "runtime": f"runtime_{task}",
                "status": "pending_load_balance",
            })

    final_dependencies = " ".join(
        f"POST_LUCIA_BALANCING_{config.balancing.iterations}_{member}"
        for member in range(1, config.balancing.members + 1)
    )
    jobs["FINAL_REPORT"] = merge_job(existing_jobs.get("FINAL_REPORT"), {
        "FILE": str(scripts / "final_report_as4.sh") if scripts else "../../auto_lb_workflow/scripts/final_report_as4.sh",
        "DEPENDENCIES": final_dependencies,
        "RUNNING": "once",
        "PLATFORM": "LOCAL",
    })
    write_yaml(output / "manifest.yml", manifest)
    generated = output / f"jobs_{expid}.yml"
    write_yaml(generated, {"JOBS": jobs})
    return generated, manifest


def main() -> None:
    args = parse_args()
    root = args.experiment_root.resolve()
    output = args.output_dir or root / "auto_lb_workflow" / "out" / "autosubmit"
    if args.workspace:
        output = (args.output_dir or args.workspace / "out") / "autosubmit"
    generated, manifest = generate(root, args.config.resolve(), output, workspace=args.workspace)
    if args.write:
        destination = root / "conf" / generated.name
        write_yaml(destination, yaml.safe_load(generated.read_text(encoding="utf8")))
        print(f"Wrote {destination}")
    else:
        print(f"Dry run wrote {generated}")
    print("Generated", len(manifest["instances"]), "AutoLB instances")


if __name__ == "__main__":
    main()
