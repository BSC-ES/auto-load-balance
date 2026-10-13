#!/usr/bin/env python3
"""Generate the static Autosubmit 3 AutoLB dependency graph for EC-Earth3."""
from __future__ import annotations

import argparse
import configparser
import copy
import re
import sys
import shlex
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
if __package__ and __package__.startswith("autolb."):
    from ..allocation import raw_allocation, write_raw_allocation
    from ..config.config_manager import ConfigManager
    from ..packing import scalability_node_counts
    from ..resources import PACKAGE, resource_path, runtime_scripts
else:
    from src.allocation import raw_allocation, write_raw_allocation
    from src.config.config_manager import ConfigManager
    from src.packing import scalability_node_counts
    from src.resources import PACKAGE, resource_path, runtime_scripts


def args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--experiment-root", type=Path, default=ROOT.parent)
    parser.add_argument("--config", type=Path, default=ROOT / "config" / "ecearth3-as3.yml")
    parser.add_argument("--write", action="store_true")
    parser.add_argument("--workspace", type=Path)
    parser.add_argument("--output-dir", type=Path)
    return parser.parse_args()


def section(lines: list[str], name: str, **values: object) -> None:
    lines.extend((f"[{name}]", *(f"{key} = {value}" for key, value in values.items()), ""))


def inherited_sim_values(parser: configparser.RawConfigParser, task: str) -> dict[str, str]:
    """Return the copied experiment's SIM properties for an AutoLB SIM."""
    phase_names = (
        ["SIM_SCALABILITY_1", "SIM_SCALABILITY", "SIM"]
        if task.startswith("SIM_SCALABILITY_")
        else ["SIM_BALANCING_1_1", "SIM_BALANCING_1", "SIM_BALANCING", "SIM"]
    )
    names = [task, *phase_names]
    names.extend(
        name for name in parser.sections()
        if name.startswith("SIM") and not name.startswith("POST_") and name not in names
    )
    for name in names:
        if parser.has_section(name):
            return {key: value for key, value in parser.items(name)}
    return {}


def sim_section(
    lines: list[str],
    name: str,
    inherited: dict[str, str],
    *,
    file: str,
    dependencies: str,
    processors: int,
) -> None:
    """Emit an AS3 SIM with AutoLB-owned fields overlaid on source properties."""
    values = copy.deepcopy(inherited)
    values.setdefault("WALLCLOCK", "02:00")
    values.setdefault("CHECK", "on_submission")
    values.setdefault("QUEUE", "gp_debug")
    # AS3 requires chunk execution for Lucia's per-chunk accounting.
    values.update({
        "FILE": file,
        "DEPENDENCIES": dependencies,
        "RUNNING": "chunk",
        "PROCESSORS": processors,
    })
    section(lines, name, **values)


def sim_values(nodes: int, config) -> tuple[int, int, int]:
    """EC-Earth3 baseline: half a node for IFS, remainder for NEMO, fixed ranks."""
    total = nodes * config.platform.cores_per_node
    fixed = sum(config.fixed_processes.values())
    ifs = total // 2
    nemo = total - ifs - fixed
    if min(ifs, nemo) <= 0:
        raise ValueError("invalid EC-Earth3 raw allocation")
    return ifs, nemo, total


def generate(root: Path, config_path: Path, *, workspace: Path | None = None, output_dir: Path | None = None) -> str:
    config = ConfigManager.load_config(config_path, case="ece3-as3")
    expdef = configparser.ConfigParser(); expdef.optionxform = str
    expdef.read(root / "conf" / f"expdef_{root.name}.conf")
    expid = expdef["DEFAULT"]["EXPID"]
    baseline = configparser.RawConfigParser()
    baseline.optionxform = str
    baseline.read(root / "conf" / f"jobs_{expid}.conf")
    members = expdef["experiment"]["MEMBERS"].split()
    nchunks = int(expdef["experiment"]["NUMCHUNKS"])
    if nchunks < 1:
        raise ValueError("NUMCHUNKS must be positive")
    if len(members) != 1:
        raise ValueError("AutoLB AS3 requires one Autosubmit member; set MEMBERS = fc00")
    runtime_script = root / "proj" / "auto-ecearth3" / "sources/runtime/autosubmit/ece-esm.sh"
    if not runtime_script.exists():
        raise FileNotFoundError("LOCAL_SETUP must generate Auto-EC-Earth3 ece-esm.sh before AutoLB SIM templates")
    # Copy the resolved Auto-EC-Earth3 script into the outer AS template so
    # Autosubmit expands its remaining %...% job placeholders on submission.
    template_body = runtime_script.read_text(encoding="utf8")

    def sim_body(member: int, task: str) -> str:
        replacement = (
            "source ./ecconf.cfg\n\nconfigure\n"
            f"export run_dir=\"${{CURRENT_ROOTDIR}}/${{run_start_date_as}}/${{member}}/runtime_{task}\"\n"
            "mkdir -p \"${run_dir}\"\n"
            "printf 'job_id=%s\\n' \"${SLURM_JOB_ID:-}\" > \"${run_dir}/autolb-slurm-accounting\""
        )
        return template_body.replace("source ./ecconf.cfg\n\nconfigure", replacement, 1)

    output_dir = output_dir or root / "auto_lb_workflow" / "out" / "as3"
    scripts = runtime_scripts(workspace.resolve(), output_dir.parent, "ece3-as3") if workspace else None
    if config_path.resolve() != (output_dir / "config.yml").resolve():
        ConfigManager.write_snapshot(config, output_dir, name="config.yml")
    template_dir = output_dir / "templates"; template_dir.mkdir(parents=True, exist_ok=True)
    packing_dir = output_dir / "packings"; packing_dir.mkdir(parents=True, exist_ok=True)
    post_template = template_dir / "post_lucia_as3.tmpl.sh"
    post_template.write_text((scripts / "post_lucia_as3.sh" if scripts else resource_path("scripts", "post_lucia_as3.sh")).read_text(encoding="utf8").replace("NCHUNKS=%EXPERIMENT.NUMCHUNKS%", f"NCHUNKS={nchunks}"), encoding="utf8")
    local_setup_source = root / "proj" / "auto-ecearth3" / "templates/localsetup.tmpl.sh"
    local_setup = template_dir / "localsetup_as3.tmpl.sh"
    body = local_setup_source.read_text(encoding="utf8")
    replacement = """function config_validator() {
  set +xuve
  echo "Skipping config validator for AutoLB Autosubmit 3 integration"
  source "${ROOTDIR}/auto_lb_workflow/scripts/load_environment.sh" "${ROOTDIR}/auto_lb_workflow/out/as3/config.yml"
  python "${ROOTDIR}/auto_lb_workflow/scripts/generate_autosubmit3_workflow.py" --experiment-root "${ROOTDIR}" --config "${ROOTDIR}/auto_lb_workflow/out/as3/config.yml" --write
  set -xuve
}"""
    if workspace:
        prefix = f"{PACKAGE}.generators" if PACKAGE == "autolb" else "scripts"
        replacement = ("function config_validator() {\n  set +xuve\n  source "
                       + shlex.quote(str(scripts / "load_environment.sh")) + " " + shlex.quote(str(output_dir / "config.yml"))
                       + "\n  " + shlex.quote(sys.executable) + f" -m {prefix}.generate_autosubmit3_workflow"
                       + ' --experiment-root "${ROOTDIR}" --workspace ' + shlex.quote(str(workspace.resolve()))
                       + " --output-dir " + shlex.quote(str(output_dir.parent))
                       + " --config " + shlex.quote(str(output_dir / "config.yml")) + " --write\n  set -xuve\n}")
    body, substitutions = re.subn(r"function config_validator\(\) \{.*?^\}", replacement, body, count=1, flags=re.MULTILINE | re.DOTALL)
    if substitutions != 1:
        raise ValueError("could not replace Auto-EC-Earth3 config_validator function")
    local_setup.write_text(body, encoding="utf8")
    lines: list[str] = ["# Generated by generate_autosubmit3_workflow.py; do not edit AutoLB sections manually.", ""]
    section(lines, "LOCAL_SETUP", FILE=str(local_setup), PLATFORM="LOCAL", CHECK="true", NOTIFY_ON="FAILED")
    section(lines, "SYNCHRONIZE", FILE="templates/synchronize.tmpl.sh", PLATFORM="mn5_transfer_node", DEPENDENCIES="LOCAL_SETUP", CHECK="true", NOTIFY_ON="FAILED", WALLCLOCK="0:30")
    section(lines, "REMOTE_SETUP", FILE="sources/runtime/autosubmit/compilation.sh", DEPENDENCIES="SYNCHRONIZE", WALLCLOCK="2:00", PROCESSORS="48", QUEUE="gp_debug", CHECK="true", NOTIFY_ON="FAILED")
    section(lines, "INI", FILE="templates/ini.tmpl.sh", DEPENDENCIES="REMOTE_SETUP", RUNNING="member", WALLCLOCK="00:30", QUEUE="gp_debug", CHECK="true", NOTIFY_ON="FAILED")
    post_scalability=[]
    for member, nodes in enumerate(scalability_node_counts(config.scalability.min_nodes, config.scalability.max_nodes, config.scalability.members), 1):
        ifs, nemo, processors = sim_values(nodes, config)
        sim=f"SIM_SCALABILITY_{member}"; post=f"POST_LUCIA_SCALABILITY_{member}"
        template = template_dir / f"{sim}.tmpl.sh"
        body = sim_body(member, sim)
        template.write_text(f"export MY_IFS_NPROC={ifs}\nexport MY_NEM_NPROC={nemo}\n" + body, encoding="utf8")
        allocation = raw_allocation(config, nodes, {"oifs": ifs, "nemo": nemo})
        write_raw_allocation(packing_dir / f"scalability_{member}.yml", allocation)
        sim_section(
            lines,
            sim,
            inherited_sim_values(baseline, sim),
            file=str(template),
            dependencies=f"INI {sim}-1",
            processors=processors,
        )
        section(lines, post, FILE=str(post_template), PLATFORM="LOCAL", DEPENDENCIES=sim, RUNNING="member", WALLCLOCK="00:15", CHECK="true")
        post_scalability.append(post)
    previous=" ".join(post_scalability)
    max_processors=config.scalability.max_nodes * config.platform.cores_per_node
    for iteration in range(1, config.balancing.iterations + 1):
        load=f"LOAD_BALANCE_{iteration}"
        section(lines, load, FILE=str(scripts / "load_balance_launch_as3.sh" if scripts else root / "auto_lb_workflow/scripts/load_balance_launch_as3.sh"), PLATFORM="LOCAL", DEPENDENCIES=previous, RUNNING="once", WALLCLOCK="00:15", CHECK="true")
        posts=[]
        for member in range(1, config.balancing.members + 1):
            sim=f"SIM_BALANCING_{iteration}_{member}"; post=f"POST_LUCIA_BALANCING_{iteration}_{member}"
            template = template_dir / f"{sim}.tmpl.sh"
            body = sim_body(member, sim)
            template.write_text("export MY_IFS_NPROC=1\nexport MY_NEM_NPROC=1\n" + body, encoding="utf8")
            sim_section(
                lines,
                sim,
                inherited_sim_values(baseline, sim),
                file=str(template),
                dependencies=f"INI {load} {sim}-1",
                processors=max_processors,
            )
            section(lines, post, FILE=str(post_template), PLATFORM="LOCAL", DEPENDENCIES=sim, RUNNING="member", WALLCLOCK="00:15", CHECK="true")
            posts.append(post)
        previous=" ".join(posts)
    section(lines, "FINAL_REPORT", FILE=str(scripts / "final_report_as3.sh" if scripts else root / "auto_lb_workflow/scripts/final_report_as3.sh"), PLATFORM="LOCAL", DEPENDENCIES=previous, RUNNING="once", WALLCLOCK="00:15", CHECK="true")
    return "\n".join(lines)


def main() -> None:
    parsed=args(); root=parsed.experiment_root.resolve()
    output_dir = ((parsed.output_dir or parsed.workspace / "out") / "as3") if parsed.workspace else parsed.output_dir
    rendered=generate(root, parsed.config.resolve(), workspace=parsed.workspace, output_dir=output_dir)
    output=root / "conf" / f"jobs_{root.name}.conf"
    if parsed.write:
        output.write_text(rendered, encoding="utf8"); print(f"Wrote {output}")
    else:
        if parsed.workspace:
            generated = output_dir / f"jobs_{root.name}.conf"
            generated.write_text(rendered, encoding="utf8")
            print(f"Dry run wrote {generated}")
        else:
            print(rendered)

if __name__ == "__main__": main()
