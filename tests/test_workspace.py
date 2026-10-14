import os
from pathlib import Path
import subprocess
import sys

import pytest
import yaml

from src.cli.app import initialize, main
from src.config.config_manager import ConfigManager
from src.resources import lucia_command, resource_path, runtime_scripts

ROOT = Path(__file__).resolve().parents[1]


@pytest.mark.parametrize("case", ["ece3-as3", "ece4-as4", "ece4-scriptengine", "balancer"])
def test_init_is_offline_and_never_overwrites(tmp_path, monkeypatch, case):
    monkeypatch.setattr(subprocess, "run", lambda *a, **kw: pytest.fail("init must be offline"))
    config = initialize(tmp_path / "study", case)
    assert (config.parents[1] / "out").is_dir()
    values = ConfigManager.load_config(config, case=case)
    assert values.balancing.members == 3
    assert values.ets == .5
    before = config.read_bytes()
    with pytest.raises(FileExistsError):
        initialize(config.parents[1], case)
    assert config.read_bytes() == before
    if case == "ece4-scriptengine":
        text = config.read_text()
        assert "CHANGE_ME" in text and "bsc335617" not in text
        assert values.scriptengine.project_root == "/CHANGE_ME"


@pytest.mark.parametrize("directory,case", [
    (None, None),
    ("study", None),
    (None, "balancer"),
    ("study", "ece4-as4"),
])
def test_init_cli_defaults_and_overrides(tmp_path, monkeypatch, directory, case):
    home = tmp_path / "home"
    monkeypatch.setattr(Path, "home", classmethod(lambda cls: home))
    monkeypatch.chdir(tmp_path)
    arguments = ["autolb", "init"]
    if directory is not None:
        arguments.append(directory)
    if case is not None:
        arguments.extend(["--case", case])
    monkeypatch.setattr(sys, "argv", arguments)
    monkeypatch.setattr(subprocess, "run", lambda *a, **kw: pytest.fail("init must be offline"))

    main()

    workspace = tmp_path / directory if directory is not None else home
    config = workspace / "conf/autolb.yml"
    assert (workspace / "out").is_dir()
    values = ConfigManager.load_config(config, case=case or "ece4-scriptengine")
    assert (values.scriptengine is not None) == (case is None)
    before = config.read_bytes()
    with pytest.raises(SystemExit) as error:
        main()
    assert error.value.code == 2
    assert config.read_bytes() == before


def test_workspace_paths_and_version_provenance(tmp_path):
    config = initialize(tmp_path / "study", "balancer")
    values = ConfigManager.load_config(config, case="balancer")
    snapshot = ConfigManager.write_snapshot(values, tmp_path / "custom-out")
    meta = yaml.safe_load((snapshot.parent / "config.provenance.yml").read_text())
    assert meta["software_versions"]["auto-lb-workflow"] == "0.2.0"
    assert snapshot.parent != resource_path("config", "ecearth4-as4.yml").parent


def test_public_run_rejects_unfilled_site_inputs_before_ssh(tmp_path):
    initialize(tmp_path / "study", "ece4-scriptengine")
    env = {**os.environ, "PYTHONPATH": str(ROOT)}
    result = subprocess.run([sys.executable, "-m", "src.cli.app", "run", "--workspace", str(tmp_path / "study"),
                             "--case", "ece4-scriptengine"], cwd=tmp_path, env=env, capture_output=True, text=True)
    assert result.returncode != 0 and "CHANGE_ME" in result.stderr
    assert not (tmp_path / "study/out/state.json").exists()


def test_runtime_wrappers_have_explicit_paths_and_quoted_python(tmp_path):
    workspace = tmp_path / "space study"
    output = workspace / "custom out"
    directory = runtime_scripts(workspace, output, "ece4-as4")
    for path in directory.glob("*.sh"):
        result = subprocess.run(["bash", "-n", str(path)], capture_output=True)
        assert result.returncode == 0
        assert str(output) in path.read_text()
        assert "${ROOTDIR}/auto_lb_workflow" not in path.read_text()
    load = (directory / "load_balance_launch_as4.sh").read_text()
    assert "--workspace" in load and "--output-dir" in load
    assert (directory / "post_lucia_as4.sh").read_text().find("${AUTOLBWORKFLOWDIR}/deps/lucia-lite") == -1


def test_explicit_lucia_override_and_missing_script(tmp_path):
    path = tmp_path / "custom.py"
    path.write_text("")
    assert lucia_command(Path("custom.py"), tmp_path) == [sys.executable, str(path)]
    with pytest.raises(FileNotFoundError):
        lucia_command(Path("missing.py"), tmp_path)
