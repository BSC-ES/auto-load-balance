from pathlib import Path
from types import SimpleNamespace

import pytest
import yaml

from src.config.config_manager import ConfigManager
from src.core.exceptions import ConfigError
from src.scriptengine.local_runner import LocalScriptEngineRunner
from src.scriptengine.runner import SimulationError


PROFILE = Path(__file__).resolve().parents[1] / 'config/ecearth4-scriptengine.yml'


def local_config(tmp_path):
    data = yaml.safe_load(PROFILE.read_text())
    data['scriptengine'].pop('remote_host')
    data['scriptengine'].pop('slurm')
    data['scriptengine'].update(project_root=str(tmp_path), conda_prefix=str(tmp_path))
    return data


def test_local_recovery_does_not_repeat_launch(tmp_path):
    config_path = tmp_path / 'config.yml'
    config_path.write_text(yaml.safe_dump(local_config(tmp_path)))
    config = ConfigManager.load_config(config_path, case='ece4-scriptengine')
    bin_dir = tmp_path / 'bin'
    bin_dir.mkdir()
    executable = bin_dir / 'se'
    executable.write_text('#!/bin/sh\necho launch >> launches\n')
    executable.chmod(0o755)
    runtime = tmp_path / 'runtime'
    runtime.mkdir()
    log = tmp_path / 'log/001'
    log.mkdir(parents=True)
    for name in ('timing.log', 'load_balancing_info.txt', 'timeline_Test.nc'):
        (log / name).touch()
    task = SimpleNamespace(run_dir=str(tmp_path), name='SIM')
    first = LocalScriptEngineRunner(tmp_path, config, config.scriptengine)
    submission = first.submit_prepared(task, str(runtime))
    second = LocalScriptEngineRunner(tmp_path, config, config.scriptengine)
    assert second.recover(task, str(runtime)) == submission
    with pytest.raises(SimulationError, match='already reserved'):
        second.submit_prepared(task, str(runtime))
    first._processes[str(runtime)].wait(timeout=5)
    assert second.poll([submission])[submission.job_id].state == 'COMPLETED'
    assert (runtime / 'launches').read_text() == 'launch\n'


def test_local_profile_rejects_scheduler_settings(tmp_path):
    data = local_config(tmp_path)
    data['scriptengine']['slurm'] = yaml.safe_load(PROFILE.read_text())['scriptengine']['slurm']
    path = tmp_path / 'config.yml'
    path.write_text(yaml.safe_dump(data))
    with pytest.raises(ConfigError, match='does not use SSH or Slurm'):
        ConfigManager.load_config(path, case='ece4-scriptengine')
