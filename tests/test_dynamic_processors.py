from pathlib import Path

import yaml

from src.cli.run_load_balancer_autosubmit import update_balancing_processors
from src.config.config_manager import ConfigManager

ROOT = Path(__file__).resolve().parents[1]


def test_updates_balancing_jobs_with_whole_mn5_nodes(tmp_path):
    config = ConfigManager.load_config(ROOT / "config" / "ecearth4-as4.yml")
    conf = tmp_path / "conf"
    conf.mkdir()
    (conf / "expdef_test.yml").write_text("DEFAULT:\n  EXPID: test\n")
    (conf / "jobs_test.yml").write_text(yaml.safe_dump({"JOBS": {
        "SIM_BALANCING_1_1": {"PROCESSORS": 2240},
        "SIM_BALANCING_1_2": {"PROCESSORS": 2240},
    }}))
    path = update_balancing_processors(tmp_path, 1, [
        {"nodes": 8, "oifs": 150, "nemo": 223},
        {"nodes": 10, "oifs": 200, "nemo": 223},
    ], config)
    jobs = yaml.safe_load(path.read_text())["JOBS"]
    assert jobs["SIM_BALANCING_1_1"]["PROCESSORS"] == 8 * config.platform.cores_per_node
    assert jobs["SIM_BALANCING_1_2"]["PROCESSORS"] == 10 * config.platform.cores_per_node
