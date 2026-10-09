import configparser
from pathlib import Path

from scripts.generate_autosubmit3_workflow import generate
from src.config.config_manager import ConfigManager

ROOT = Path(__file__).resolve().parents[1]
CONFIG_PATH = ROOT / "config" / "ecearth3-as3.yml"
CONFIG = ConfigManager.load_config(CONFIG_PATH, case="ece3-as3")


def experiment_fixture(tmp_path: Path) -> Path:
    experiment = tmp_path / "abfc"
    conf = experiment / "conf"
    conf.mkdir(parents=True)
    (conf / "expdef_abfc.conf").write_text(
        "[DEFAULT]\nEXPID = abfc\nHPCARCH = marenostrum5\n\n"
        "[experiment]\nMEMBERS = fc00\nNUMCHUNKS = 1\n",
        encoding="utf8",
    )
    (conf / "jobs_abfc.conf").write_text(
        "[SIM]\n"
        "FILE = templates/original_sim.tmpl.sh\n"
        "DEPENDENCIES = REMOTE_SETUP\n"
        "RUNNING = member\n"
        "WALLCLOCK = 07:30\n"
        "PLATFORM = MN5_CUSTOM\n"
        "QUEUE = custom_queue\n"
        "CHECK = custom_check\n"
        "NOTIFY_ON = FAILED\n"
        "CUSTOM_DIRECTIVES = #SBATCH --exclusive\n"
        "MEMORY = custom_memory\n",
        encoding="utf8",
    )
    runtime = experiment / "proj" / "auto-ecearth3" / "sources" / "runtime" / "autosubmit"
    runtime.mkdir(parents=True)
    (runtime / "ece-esm.sh").write_text(
        "source ./ecconf.cfg\n\nconfigure\n",
        encoding="utf8",
    )
    localsetup = experiment / "proj" / "auto-ecearth3" / "templates"
    localsetup.mkdir(parents=True)
    (localsetup / "localsetup.tmpl.sh").write_text(
        "function config_validator() {\n  echo original\n}\n",
        encoding="utf8",
    )
    return experiment


def test_as3_generator_preserves_original_sim_attributes(tmp_path):
    experiment = experiment_fixture(tmp_path)
    rendered = generate(experiment, CONFIG_PATH)
    jobs = configparser.RawConfigParser()
    jobs.optionxform = str
    jobs.read_string(rendered)
    expected_simulations = {f"SIM_SCALABILITY_{member}" for member in range(1, 6)} | {
        f"SIM_BALANCING_{iteration}_{member}" for iteration in range(1, 3) for member in range(1, 4)
    }
    assert {name for name in jobs.sections() if name.startswith("SIM_")} == expected_simulations
    assert len(expected_simulations) == 11

    for name in ("SIM_SCALABILITY_1", "SIM_BALANCING_1_1"):
        assert jobs.get(name, "WALLCLOCK") == "07:30"
        assert jobs.get(name, "PLATFORM") == "MN5_CUSTOM"
        assert jobs.get(name, "QUEUE") == "custom_queue"
        assert jobs.get(name, "CHECK") == "custom_check"
        assert jobs.get(name, "NOTIFY_ON") == "FAILED"
        assert jobs.get(name, "CUSTOM_DIRECTIVES") == "#SBATCH --exclusive"
        assert jobs.get(name, "MEMORY") == "custom_memory"
        assert jobs.get(name, "RUNNING") == "chunk"
        assert jobs.get(name, "FILE") != "templates/original_sim.tmpl.sh"

    assert jobs.get("SIM_SCALABILITY_1", "DEPENDENCIES") == "INI SIM_SCALABILITY_1-1"
    assert jobs.getint("SIM_SCALABILITY_1", "PROCESSORS") == 4 * CONFIG.platform.cores_per_node
    assert jobs.get("SIM_BALANCING_1_1", "DEPENDENCIES") == "INI LOAD_BALANCE_1 SIM_BALANCING_1_1-1"
    assert jobs.getint("SIM_BALANCING_1_1", "PROCESSORS") == 10 * CONFIG.platform.cores_per_node
    template = experiment / "auto_lb_workflow" / "out" / "as3" / "templates" / "SIM_SCALABILITY_1.tmpl.sh"
    assert "autolb-slurm-accounting" in template.read_text(encoding="utf8")


def test_as3_replay_uses_frozen_profile_without_overwriting_provenance(tmp_path):
    experiment = experiment_fixture(tmp_path)
    first = generate(experiment, CONFIG_PATH)
    output = experiment / "auto_lb_workflow" / "out" / "as3"
    frozen = output / "config.yml"
    before = frozen.read_bytes()
    provenance = (output / "config.provenance.yml").read_bytes()
    assert generate(experiment, frozen) == first
    assert frozen.read_bytes() == before
    assert (output / "config.provenance.yml").read_bytes() == provenance
    setup = (output / "templates" / "localsetup_as3.tmpl.sh").read_text()
    assert '--config "${ROOTDIR}/auto_lb_workflow/out/as3/config.yml"' in setup
