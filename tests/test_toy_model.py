import json
from pathlib import Path
import sys

import pytest
import yaml

from src.config.config_manager import ConfigManager
from src.core.exceptions import ConfigError
from src.packing import build_packing
from src.scriptengine.configs import ScriptEngineTask
from src.scriptengine.toy_runner import LocalToyModelRunner, ToyModelRunner


PROFILE = Path(__file__).resolve().parents[1] / "config/toy-model.yml"


def test_virtual_distribution_is_shared_by_local_and_slurm(tmp_path):
    config = ConfigManager.load_config(PROFILE, case="toy-model")
    contract = config.toy_model
    contract.project_root = str(tmp_path)
    contract.python = sys.executable
    packing = build_packing(config, 4)
    task = ScriptEngineTask("SIM_SCALABILITY_1", "scalability", 1, 1, 4, packing, str(tmp_path / "run"), "")
    local = LocalToyModelRunner(tmp_path, config, contract)
    runtime, run_dir = local.prepare_task("study", task, tmp_path / "inputs")
    payload = json.loads((Path(runtime) / "distribution.json").read_text())
    assert payload["nodes"] == 4 and payload["ranks"] == packing.ranks
    assert payload["groups"] == packing.groups
    assert run_dir == task.run_dir
    assert local._local_command(task, runtime)[0] == sys.executable

    remote_config = contract.model_dump()
    remote_config.update(remote_host="cluster", slurm={"account": "test", "qos": "debug", "wallclock_min": "5"})
    slurm = ToyModelRunner(tmp_path, config, type(contract).model_validate(remote_config))
    command = slurm._submission_command(task, runtime)
    assert "--nodes=1 --ntasks=1 --cpus-per-task=1" in command
    assert ".autolb-submission" in command
    assert slurm._job_token(task, runtime) != slurm._job_token(task, runtime + "-retry")


def test_curves_must_match_components(tmp_path):
    profile = yaml.safe_load(PROFILE.read_text())
    del profile["toy_model"]["curves"]["comp2"]
    path = tmp_path / "invalid.yml"
    path.write_text(yaml.safe_dump(profile))
    with pytest.raises(ConfigError, match="matching curves"):
        ConfigManager.load_config(path, case="toy-model")
