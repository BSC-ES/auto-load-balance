from pathlib import Path

import yaml

from scripts.generate_autosubmit_workflow import generate
from src.config.config_manager import ConfigManager

ROOT = Path(__file__).resolve().parents[1]
CONFIG_PATH = ROOT / "config" / "ecearth4-as4.yml"
CONFIG = ConfigManager.load_config(CONFIG_PATH)


def experiment_fixture(tmp_path: Path, unmanaged: bool = False) -> Path:
    experiment = tmp_path / "experiment"
    conf = experiment / "conf"
    conf.mkdir(parents=True)
    (conf / "expdef_test.yml").write_text(
        "DEFAULT:\n  EXPID: test\n  HPCARCH: MN5\n"
    )
    jobs = {
        "JOBS": {
            "SYNCHRONIZE": {"FILE": "templates/synchronize.tmpl.sh"},
            "CONFIG_SETUP": {"FILE": "templates/config_setup.tmpl.sh"},
            "REMOTE_SETUP": {"FILE": "sources/runtime/compilation.sh"},
            "SIM": {
                "FILE": "templates/original_sim.tmpl.sh",
                "DEPENDENCIES": "REMOTE_SETUP",
                "RUNNING": "member",
                "WALLCLOCK": "07:30",
                "PLATFORM": "MN5_CUSTOM",
                "QUEUE": "custom_queue",
                "CHECK": "custom_check",
                "NOTIFY_ON": "FAILED",
                "CUSTOM_DIRECTIVES": "#SBATCH --exclusive",
                "MEMORY": "custom_memory",
            },
        }
    }
    if unmanaged:
        jobs["JOBS"]["SIM_SCALABILITY_1"] = {"ABC": "def"}
    (conf / "jobs_test.yml").write_text(yaml.safe_dump(jobs, sort_keys=False))
    return experiment


def test_generator_writes_static_graph_and_scalability_packings(tmp_path):
    experiment = experiment_fixture(tmp_path)
    output, manifest = generate(experiment, CONFIG_PATH, tmp_path / "output")
    jobs = yaml.safe_load(output.read_text())["JOBS"]
    assert jobs["SIM_SCALABILITY_1"]["PROCESSORS"] == 4 * CONFIG.platform.cores_per_node
    assert jobs["SIM_SCALABILITY_5"]["PROCESSORS"] == 20 * CONFIG.platform.cores_per_node
    assert jobs["SIM_BALANCING_1_1"]["PROCESSORS"] == 20 * CONFIG.platform.cores_per_node
    assert jobs["SIM_BALANCING_1_1"]["DEPENDENCIES"] == "LOAD_BALANCE_1"
    assert jobs["FINAL_REPORT"]["DEPENDENCIES"] == "POST_LUCIA_BALANCING_2_1 POST_LUCIA_BALANCING_2_2 POST_LUCIA_BALANCING_2_3"
    assert len(manifest["instances"]) == 11
    assert yaml.safe_load((output.parent / "config.yml").read_text()) == CONFIG.model_dump(mode="json")
    assert (output.parent / "config.provenance.yml").exists()

    post_template = (output.parent / "templates" / "post_lucia_scalability_1.tmpl.sh").read_text()
    assert "component_nthreads" in post_template
    assert "--component-nthreads" in post_template
    assert not any(name.startswith("SIM_SCALABILITY_0") or name.startswith("SIM_BALANCING_0_") for name in jobs)
    for instance in manifest["instances"][:5]:
        packing = yaml.safe_load(Path(instance["packing"]).read_text())
        assert packing["allocated_cores"] == packing["nodes"] * CONFIG.platform.cores_per_node


def test_as4_replay_uses_frozen_profile_without_overwriting_provenance(tmp_path):
    experiment = experiment_fixture(tmp_path)
    output, _ = generate(experiment, CONFIG_PATH, tmp_path / "output")
    before = output.read_bytes()
    frozen = output.parent / "config.yml"
    snapshot = frozen.read_bytes()
    provenance = (output.parent / "config.provenance.yml").read_bytes()
    generate(experiment, frozen, output.parent)
    assert output.read_bytes() == before
    assert frozen.read_bytes() == snapshot
    assert (output.parent / "config.provenance.yml").read_bytes() == provenance


def test_scalability_templates_embed_groups_and_threads(tmp_path):
    experiment = experiment_fixture(tmp_path)
    generate(experiment, CONFIG_PATH, tmp_path / "output")
    template = (tmp_path / "output" / "templates" / "sim_scalability_1.tmpl.sh").read_text()
    assert "%AUTOLB_GROUPS%" not in template
    assert "%AUTOLB_OIFS_THREADS%" not in template
    assert "base64 --decode" in template
    assert "autolb-slurm-accounting" in template
    assert "autolb-simulation-status" in template
    assert "lpjg: 1" in template
    assert "SIM_SCALABILITY_" in template
    assert 'SOURCES_BRANCH="${SOURCES_BRANCH:-%GIT.SOURCES_BRANCH%}"' in template
    assert 'SE_ENV_VERSION="${SOURCES_BRANCH}_${PLATFORM_COMPILERS#*+}"' in template
    assert "simulation_status=0" in template
    assert 'exit "${simulation_status}"' in template
    assert 'saveic:\\n        activate: true' in template


def test_generator_preserves_original_sim_attributes(tmp_path):
    experiment = experiment_fixture(tmp_path)
    output, _ = generate(experiment, CONFIG_PATH, tmp_path / "output")
    jobs = yaml.safe_load(output.read_text())["JOBS"]

    for name in ("SIM_SCALABILITY_1", "SIM_BALANCING_1_1"):
        job = jobs[name]
        assert job["WALLCLOCK"] == "07:30"
        assert job["PLATFORM"] == "MN5_CUSTOM"
        assert job["QUEUE"] == "custom_queue"
        assert job["CHECK"] == "custom_check"
        assert job["NOTIFY_ON"] == "FAILED"
        assert job["CUSTOM_DIRECTIVES"] == "#SBATCH --exclusive"
        assert job["MEMORY"] == "custom_memory"
        assert job["RUNNING"] == "member"
        assert job["FILE"] != "templates/original_sim.tmpl.sh"

    assert jobs["SIM_SCALABILITY_1"]["DEPENDENCIES"] == "CONFIG_SETUP REMOTE_SETUP"
    assert jobs["SIM_SCALABILITY_1"]["PROCESSORS"] == 4 * CONFIG.platform.cores_per_node
    assert jobs["SIM_BALANCING_1_1"]["DEPENDENCIES"] == "LOAD_BALANCE_1"
    assert jobs["SIM_BALANCING_1_1"]["PROCESSORS"] == 20 * CONFIG.platform.cores_per_node


def test_generator_preserves_unmanaged_job_attributes(tmp_path):
    experiment = experiment_fixture(tmp_path, unmanaged=True)
    output, _ = generate(experiment, CONFIG_PATH, tmp_path / "output")
    jobs = yaml.safe_load(output.read_text())["JOBS"]
    assert jobs["SIM_SCALABILITY_1"]["ABC"] == "def"
    assert jobs["SIM_SCALABILITY_1"]["PROCESSORS"] == 4 * CONFIG.platform.cores_per_node
