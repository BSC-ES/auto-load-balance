"""Installed AutoLB command: code is read-only; studies live in workspaces."""
from __future__ import annotations

import argparse
import importlib
import os
from pathlib import Path
import sys

import yaml

from .._version import __version__
from ..config.cases import CASE_NAMES, CASE_SPECS
from ..config.config_manager import ConfigManager
from ..resources import PACKAGE, resource_path


def initialize(workspace: Path, case: str) -> Path:
    """Export a case profile offline, without overwriting user configuration."""
    workspace = workspace.resolve()
    if workspace.is_relative_to(Path(__file__).resolve().parents[1]):
        raise ValueError("workspace must be outside the application package")
    destination = workspace / "conf/autolb.yml"
    profile = "ecearth4-as4.yml" if case == "balancer" else CASE_SPECS[case].config_name
    source = resource_path("config", profile)
    data = yaml.safe_load(source.read_text(encoding="utf8"))
    if case == "ece4-scriptengine":
        contract = data["scriptengine"]
        contract.update(remote_host="CHANGE_ME", conda_prefix="/CHANGE_ME",
                        project_root="/CHANGE_ME", platform_file="CHANGE_ME",
                        experiment_config="CHANGE_ME")
        contract["slurm"].update(account="CHANGE_ME", qos="CHANGE_ME")
    destination.parent.mkdir(parents=True, exist_ok=True)
    with destination.open("x", encoding="utf8") as stream:
        stream.write("# Example resource declarations: review for your model and platform.\n")
        stream.write("# Fill all CHANGE_ME values before execution. No jobs are submitted by init.\n")
        yaml.safe_dump(data, stream, sort_keys=False)
    (workspace / "out").mkdir(exist_ok=True)
    return destination


def call(module: str, arguments: list[str], workspace: Path) -> None:
    original, previous = sys.argv, Path.cwd()
    try:
        os.chdir(workspace)
        sys.argv = ["autolb", *arguments]
        importlib.import_module(module).main()
    finally:
        sys.argv = original
        os.chdir(previous)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--version", action="version", version=f"AutoLB {__version__}")
    commands = parser.add_subparsers(dest="command", required=True)
    init = commands.add_parser("init", help="Create conf/autolb.yml and out/ offline")
    init.add_argument("directory", type=Path, nargs="?", default=Path.home(),
                      help="Local study directory (default: user home directory)")
    init.add_argument("--case", choices=CASE_NAMES, default="ece4-scriptengine",
                      help="Integration case (default: ece4-scriptengine)")
    for name in ("run", "generate"):
        command = commands.add_parser(name, help="Run direct/CSV analysis" if name == "run" else "Prepare Autosubmit jobs without submission")
        command.add_argument("--workspace", type=Path, default=Path.cwd())
        command.add_argument("--case", choices=CASE_NAMES, required=True)
        command.add_argument("--config", type=Path)
        command.add_argument("--output-dir", type=Path)
        if name == "generate":
            command.add_argument("--experiment-root", type=Path, required=True)
            command.add_argument("--write", action="store_true", help="Replace the native experiment job file")
    args, extra = parser.parse_known_args()
    if args.command == "init":
        if extra:
            parser.error("unexpected arguments: " + " ".join(extra))
        try:
            print(initialize(args.directory, args.case))
        except FileExistsError:
            parser.error("conf/autolb.yml already exists; init never overwrites it")
        return
    workspace = args.workspace.resolve()
    code = Path(__file__).resolve().parents[1]
    if workspace.is_relative_to(code):
        parser.error("workspace must be outside the application package")
    config = args.config or Path("conf/autolb.yml")
    config = (workspace / config).resolve() if not config.is_absolute() else config.resolve()
    output = args.output_dir or Path("out")
    output = (workspace / output).resolve() if not output.is_absolute() else output.resolve()
    if output.is_relative_to(code):
        parser.error("output must be outside the application package")
    ConfigManager.load_config(config, case=args.case)
    if args.command == "generate":
        if extra:
            parser.error("unexpected arguments: " + " ".join(extra))
        if args.case not in {"ece3-as3", "ece4-as4"}:
            parser.error("generate requires an Autosubmit case")
        if "%" in str(workspace) or "%" in str(output):
            parser.error("Autosubmit workspace/output paths must not contain % placeholders")
        module = "generate_autosubmit3_workflow" if args.case == "ece3-as3" else "generate_autosubmit_workflow"
        prefix = f"{PACKAGE}.generators" if PACKAGE == "autolb" else "scripts"
        call(f"{prefix}.{module}", ["--experiment-root", str(args.experiment_root.resolve()),
             "--config", str(config), "--workspace", str(workspace), "--output-dir", str(output),
             *(["--write"] if args.write else [])], workspace)
    elif args.case == "balancer":
        call(f"{PACKAGE}.cli.run_balancer", ["--case", args.case, "--config", str(config),
             "--output-dir", str(output), *extra], workspace)
    elif args.case in {"ece4-scriptengine", "toy-model"}:
        if "CHANGE_ME" in config.read_text():
            parser.error("edit the CHANGE_ME site inputs before running")
        module = "scriptengine.orchestrator" if args.case == "toy-model" else "cli.run_ece4_scriptengine"
        call(f"{PACKAGE}.{module}", ["--case", args.case, "--rootdir", str(workspace),
             "--config", str(config), "--state", str(output / "state.json"), *extra], workspace)
    else:
        parser.error("use autolb generate for Autosubmit, then autosubmit run EXPID")


if __name__ == "__main__":
    main()
