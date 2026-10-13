#!/usr/bin/env python3
"""Validate installed wheels without importing the checkout in child processes."""
import argparse
import ast
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]


def function_text(path, name):
    source = path.read_text()
    node = next(node for node in ast.parse(source).body if isinstance(node, ast.FunctionDef) and node.name == name)
    start = min([node.lineno, *(decorator.lineno for decorator in node.decorator_list)])
    return "\n".join(source.splitlines()[start - 1:node.end_lineno]) + "\n"


def validate(python, output):
    output = output.resolve()
    output.mkdir(parents=True, exist_ok=True)
    environment = {key: value for key, value in os.environ.items() if key != "PYTHONPATH"}

    def run(arguments):
        result = subprocess.run([str(python), *arguments], cwd=output, env=environment,
                                text=True, capture_output=True)
        if result.returncode:
            print(result.stdout, end="")
            print(result.stderr, end="", file=sys.stderr)
            result.check_returncode()
        return result.stdout

    print(run(["-I", "-c", "import autolb, lucia_lite; from importlib.util import find_spec; assert find_spec('src') is None; print(autolb.__file__, lucia_lite.__file__)"]))
    for case in ("ece3-as3", "ece4-as4", "ece4-scriptengine", "balancer"):
        if not (output / case / "conf/autolb.yml").exists():
            print(run(["-I", "-m", "autolb", "init", str(output / case), "--case", case]).strip())
    config_dir = output / "config"
    config_dir.mkdir(exist_ok=True)
    for name in ("ecearth3-as3.yml", "ecearth4-as4.yml", "ecearth4-scriptengine.yml"):
        # Test inputs only; no source modules are copied into the installed environment.
        shutil.copy2(ROOT / "config" / name, config_dir / name)
    preamble = '''from pathlib import Path
from types import SimpleNamespace
import configparser
import subprocess
import sys
import pytest
import yaml
from autolb.cli.app import initialize
from autolb.config.config_manager import ConfigManager
from autolb.scriptengine.configs import ExperimentLayout
from autolb.scriptengine.options import ScriptEngineOptions
from autolb.scriptengine.orchestrator import ScriptEngineOrchestrator
from autolb.scriptengine.runner import PollResult, Submission
ROOT = Path(__file__).parent
CONFIG = ROOT / "config/ecearth4-scriptengine.yml"
'''
    fake = function_text(ROOT / "tests/test_scriptengine_polling.py", "test_fake_complete_workflow_runs_all_phases_and_selects_measurements")
    payload = preamble + fake.replace("from src.", "from autolb.")
    for case, filename in (("ece4-as4", "test_generator.py"), ("ece3-as3", "test_generator_as3.py")):
        fixture = function_text(ROOT / "tests" / filename, "experiment_fixture")
        fixture = fixture.replace("experiment_fixture", "fixture_" + case.replace("-", "_"), 1)
        payload += "\n" + fixture
    payload += '''
@pytest.mark.parametrize("case", ["ece3-as3", "ece4-as4"])
def test_installed_autosubmit_workspace(tmp_path, case):
    experiment = (fixture_ece3_as3 if case == "ece3-as3" else fixture_ece4_as4)(tmp_path)
    workspace = tmp_path / "space study"
    initialize(workspace, case)
    output = tmp_path / "custom results"
    before = (experiment / "conf" / ("jobs_abfc.conf" if case == "ece3-as3" else "jobs_test.yml")).read_bytes()
    subprocess.run([sys.executable, "-I", "-m", "autolb", "generate", "--workspace", str(workspace),
                    "--case", case, "--output-dir", str(output), "--experiment-root", str(experiment)], check=True)
    assert (experiment / "conf" / ("jobs_abfc.conf" if case == "ece3-as3" else "jobs_test.yml")).read_bytes() == before
    assert not (experiment / "auto_lb_workflow").exists()
    mode = "as3" if case == "ece3-as3" else "autosubmit"
    meta = yaml.safe_load((output / mode / "config.provenance.yml").read_text())
    assert meta["software_versions"]["auto-lb-workflow"] == "0.2.0"
    assert meta["software_versions"]["lucia-lite"] == "0.1.0"
    assert meta["code_revision"] is None
    for script in output.rglob("*.sh"):
        subprocess.run(["bash", "-n", str(script)], check=True)
        if script.parent.name == "runtime-scripts":
            assert "src." not in script.read_text()
            assert "PYTHONPATH=" not in script.read_text()
    loader = output / "runtime-scripts/load_environment.sh"
    subprocess.run(["bash", "-c", 'source "$1" "$2"', "bash", str(loader), str(output / mode / "config.yml")], check=True)
    # Regenerate from the frozen profile and use the explicit native-write operation.
    subprocess.run([sys.executable, "-I", "-m", "autolb", "generate", "--workspace", str(workspace),
                    "--case", case, "--config", str(output / mode / "config.yml"),
                    "--output-dir", str(output), "--experiment-root", str(experiment), "--write"], check=True)
'''
    payload += """\nimport csv\nfrom autolb.allocation import raw_allocation, write_raw_allocation\nfrom autolb.packing import build_packing, write_packing\nfrom autolb.scriptengine.orchestrator import _generate_candidates\nPROFILES = {"ece3-as3": "ecearth3-as3.yml", "ece4-as4": "ecearth4-as4.yml", "ece4-scriptengine": "ecearth4-scriptengine.yml", "balancer": "ecearth4-as4.yml"}\n"""
    for name in ("setup", "measurements", "write_dataset", "test_min_max_proposals_work_through_each_adapter"):
        payload += "\n" + function_text(ROOT / "tests/test_min_max.py", name).replace("src.cli.", "autolb.cli.")
    payload += """\ndef test_installed_public_csv_command(tmp_path):
    workspace = tmp_path / "csv study"
    profile = initialize(workspace, "balancer")
    values = yaml.safe_load(profile.read_text())
    values["balancing"]["method"] = "min_max"
    profile.write_text(yaml.safe_dump(values))
    config = ConfigManager.load_config(profile, case="balancer")
    dataset = write_dataset(workspace / "measurements.csv", measurements(config, "balancer", workspace))
    before = dataset.read_bytes()
    subprocess.run([sys.executable, "-I", "-m", "autolb", "run", "--workspace", str(workspace), "--case", "balancer", "--dataset", "measurements.csv"], check=True)
    assert dataset.read_bytes() == before
    assert (workspace / "out/analysis.yml").is_file()
"""
    (output / "test_installed.py").write_text(payload)
    for directory in ("data_new_lucia_lite", "data_spoc_example"):
        shutil.copytree(ROOT / "deps/lucia-lite" / directory, output / directory, dirs_exist_ok=True)
    lucia_tests = (ROOT / "deps/lucia-lite/tests/test_thread_metadata.py").read_text()
    lucia_tests = lucia_tests.replace("from component_class", "from lucia_lite.component_class").replace("from config_class", "from lucia_lite.config_class")
    lucia_tests = lucia_tests.replace("Path(__file__).resolve().parents[1]", "Path(__file__).resolve().parent")
    (output / "test_installed_lucia.py").write_text(lucia_tests)
    print(run(["-I", "-m", "pytest", "-q", "test_installed.py", "test_installed_lucia.py"]))
    record = {"installed": True, "cases": 4, "tests": 12, "hpc_operations": False}
    (output / "summary.json").write_text(json.dumps(record, indent=2) + "\n")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--python", required=True, type=Path)
    parser.add_argument("--output-dir", required=True, type=Path)
    args = parser.parse_args()
    validate(args.python.absolute(), args.output_dir)
