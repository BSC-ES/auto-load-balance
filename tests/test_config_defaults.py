from pathlib import Path
import subprocess
import sys

import pytest
import yaml

from src.config.config_manager import ConfigManager
from src.core.exceptions import ConfigError
from src.scriptengine.configs import ExperimentLayout, workflow_digest
from src.scriptengine.orchestrator import OrchestrationError, ScriptEngineOrchestrator

ROOT = Path(__file__).resolve().parents[1]
PROFILES = {"ece3-as3": "ecearth3-as3.yml", "ece4-as4": "ecearth4-as4.yml",
            "ece4-scriptengine": "ecearth4-scriptengine.yml", "balancer": "ecearth4-as4.yml"}


def profile_data(case):
    return yaml.safe_load((ROOT / "config" / PROFILES[case]).read_text())


def write_profile(tmp_path, data):
    path = tmp_path / "input.yml"
    path.write_text(yaml.safe_dump(data))
    return path


@pytest.mark.parametrize("case", PROFILES)
def test_shipped_profiles_expose_objective_and_have_validated_defaults(tmp_path, case):
    data = profile_data(case)
    assert data["balancing"] == {"tts": .5, "ets": "auto"}
    assert not {"env", "dev"}.intersection(data)
    assert "members" not in data["scalability"]
    config = ConfigManager.load_config(write_profile(tmp_path, data), case=case)
    assert config.scalability.members == 5
    assert config.balancing.tts == .5
    assert config.ets == .5
    assert config.balancing.members == 3
    assert config.balancing.iterations == 2
    assert config.balancing.method == "function_fit"
    assert config.balancing.optimizer_samples == 15000
    assert config.balancing.optimizer_random_seed == 42
    assert config.env.modules == ""
    assert "dev" not in config.model_dump()
    if case == "ece4-scriptengine":
        assert config.scriptengine.output_local == ".out"
        assert config.scriptengine.output_remote == ".out"
        assert config.scriptengine.runtime_dir == "scripts/runtime"


@pytest.mark.parametrize("case", PROFILES)
def test_shipped_objective_is_recorded_as_explicit_input(tmp_path, case):
    config = ConfigManager.load_config(write_profile(tmp_path, profile_data(case)), case=case)
    path = ConfigManager.write_snapshot(config, tmp_path / "output")
    meta = yaml.safe_load((path.parent / "config.provenance.yml").read_text())
    assert meta["origins"]["balancing.tts"] == "user"
    assert meta["origins"]["balancing.ets"] == "derived from balancing.tts"
    assert meta["study"]["tts"] == meta["study"]["ets"] == .5


@pytest.mark.parametrize("case", PROFILES)
@pytest.mark.parametrize("balancing", [None, {}, {"ets": "auto"}, {"optimizer_samples": 101}])
def test_omitted_objective_uses_shared_code_defaults(tmp_path, case, balancing):
    data = profile_data(case)
    if balancing is None:
        data.pop("balancing")
    else:
        data["balancing"] = balancing
    config = ConfigManager.load_config(write_profile(tmp_path, data), case=case)
    assert config.balancing.tts == .5
    assert config.ets == .5


@pytest.mark.parametrize("case", PROFILES)
def test_legacy_explicit_objective_weights_are_preserved(tmp_path, case):
    data = profile_data(case)
    data["balancing"] = {"tts": .75, "ets": .25}
    config = ConfigManager.load_config(write_profile(tmp_path, data), case=case)
    assert config.balancing.tts == .75
    assert config.ets == .25


@pytest.mark.parametrize("case", PROFILES)
def test_explicit_work_size_overrides_are_preserved_in_every_mode(tmp_path, case):
    data = profile_data(case)
    data["scalability"]["members"] = 4
    data["balancing"] = {"members": 2, "iterations": 1}
    config = ConfigManager.load_config(write_profile(tmp_path, data), case=case)
    assert config.scalability.members == 4
    assert config.balancing.members == 2
    assert config.balancing.iterations == 1


@pytest.mark.parametrize("case", PROFILES)
def test_full_profiles_roundtrip_without_changing_values(tmp_path, case):
    expected = ConfigManager.load_config(write_profile(tmp_path, profile_data(case)), case=case)
    full = expected.model_dump(mode="json")
    actual = ConfigManager.load_config(write_profile(tmp_path, full), case=case)
    assert actual.model_dump(mode="json") == full


@pytest.mark.parametrize("case", PROFILES)
def test_partial_balancing_and_environment_overrides(tmp_path, case):
    data = profile_data(case)
    data["balancing"] = {"tts": .25, "iterations": 1, "optimizer_random_seed": 99}
    data["env"] = {"modules": "python scientific"}
    config = ConfigManager.load_config(write_profile(tmp_path, data), case=case)
    assert config.balancing.tts == .25
    assert config.ets == .75
    assert config.balancing.iterations == 1
    assert config.balancing.optimizer_random_seed == 99
    assert config.balancing.members == 3
    assert config.balancing.optimizer_samples == 15000
    assert config.env.modules == "python scientific"


@pytest.mark.parametrize("overrides,match", [({"tts": 2}, "tts"), ({"ets": .2}, "ets"),
    ({"optimizer_samples": 0}, "optimizer_samples"), ({"members": 0}, "members"),
    ({"iterations": -1}, "iterations"), ({"unknown_option": 1}, "unknown_option")])
def test_invalid_optional_overrides_are_not_ignored(tmp_path, overrides, match):
    data = profile_data("ece4-as4")
    data["balancing"] = overrides
    with pytest.raises(ConfigError, match=match):
        ConfigManager.load_config(write_profile(tmp_path, data), case="ece4-as4")


@pytest.mark.parametrize("field", ["components", "platform", "scalability", "packing_rules"])
def test_resource_inputs_are_still_required(tmp_path, field):
    data = profile_data("ece4-as4")
    data.pop(field)
    with pytest.raises(ConfigError, match=field):
        ConfigManager.load_config(write_profile(tmp_path, data), case="ece4-as4")


@pytest.mark.parametrize("field", ["remote_host", "project_root", "conda_prefix", "platform_file", "experiment_config", "slurm"])
def test_remote_inputs_are_not_inferred(tmp_path, field):
    data = profile_data("ece4-scriptengine")
    data["scriptengine"].pop(field)
    with pytest.raises(ConfigError, match=field):
        ConfigManager.load_config(write_profile(tmp_path, data), case="ece4-scriptengine")


@pytest.mark.parametrize("field", ["account", "qos", "wallclock_min"])
def test_slurm_inputs_are_not_inferred(tmp_path, field):
    data = profile_data("ece4-scriptengine")
    data["scriptengine"]["slurm"].pop(field)
    with pytest.raises(ConfigError, match=field):
        ConfigManager.load_config(write_profile(tmp_path, data), case="ece4-scriptengine")


def test_default_scalability_count_is_bounded_and_explicit_override_is_preserved(tmp_path):
    data = profile_data("ece4-as4")
    data["scalability"] = {"min_nodes": 4, "max_nodes": 6}
    assert ConfigManager.load_config(write_profile(tmp_path, data), case="ece4-as4").scalability.members == 3
    data["scalability"]["members"] = 2
    assert ConfigManager.load_config(write_profile(tmp_path, data), case="ece4-as4").scalability.members == 2
    data["scalability"]["members"] = 4
    with pytest.raises(ConfigError, match="distinct node counts"):
        ConfigManager.load_config(write_profile(tmp_path, data), case="ece4-as4")


def test_too_small_implicit_live_study_fails_before_submission(tmp_path):
    data = profile_data("ece4-as4")
    data["scalability"] = {"min_nodes": 1, "max_nodes": 2}
    with pytest.raises(ConfigError, match="at least three"):
        ConfigManager.load_config(write_profile(tmp_path, data), case="ece4-as4")
    assert ConfigManager.load_config(write_profile(tmp_path, data), case="balancer").scalability.members == 2


def test_explicit_resource_maps_replace_without_injecting_missing_components(tmp_path):
    data = profile_data("ece4-as4")
    data["packing_rules"]["once"] = {}
    data["components"]["unbalanced"] = ["xios"]
    config = ConfigManager.load_config(write_profile(tmp_path, data), case="ece4-as4")
    assert config.packing_rules.once == {}
    assert config.components.unbalanced == ["xios"]


def test_snapshot_records_sources_and_does_not_replace_input(tmp_path):
    data = profile_data("ece4-scriptengine")
    data["balancing"] = {"optimizer_samples": 101}
    source = write_profile(tmp_path, data)
    before = source.read_bytes()
    config = ConfigManager.load_config(source, case="ece4-scriptengine")
    path = ConfigManager.write_snapshot(config, tmp_path / "output")
    assert yaml.safe_load(path.read_text()) == config.model_dump(mode="json")
    meta = yaml.safe_load((path.parent / "config.provenance.yml").read_text())
    assert meta["origins"]["balancing.optimizer_samples"] == "user"
    assert meta["origins"]["balancing.tts"] == "default"
    assert meta["origins"]["balancing.ets"] == "derived from balancing.tts"
    assert meta["effective_component_nthreads"]["oifs"] == 4
    assert meta["study"]["total_simulations"] == 11
    assert meta["code_revision"]
    assert source.read_bytes() == before
    with pytest.raises(ConfigError, match="must not replace"):
        ConfigManager.write_snapshot(config, tmp_path, name="input.yml")


def test_resume_keeps_frozen_defaults_and_rejects_snapshot_tampering(tmp_path):
    source = write_profile(tmp_path, profile_data("ece4-scriptengine"))
    orchestrator = ScriptEngineOrchestrator(ROOT, source, tmp_path / "state.json")
    orchestrator._experiment_layout = ExperimentLayout("/fake/run", "19900101", "fake-science")
    orchestrator.initialize()
    before = orchestrator.resolved_path.read_bytes()
    orchestrator.initialize()
    assert orchestrator.resolved_path.read_bytes() == before
    frozen = yaml.safe_load(before)
    frozen["balancing"].update(tts=.75, ets=.25)
    orchestrator.resolved_path.write_text(yaml.safe_dump(frozen))
    with pytest.raises(OrchestrationError, match="differs from study inputs"):
        orchestrator.initialize()


def test_full_and_sparse_inputs_keep_current_raw_digest_guard(tmp_path):
    source = write_profile(tmp_path, profile_data("ece4-as4"))
    config = ConfigManager.load_config(source, case="ece4-as4")
    old = workflow_digest(source, config)
    source.write_text(yaml.safe_dump(config.model_dump(mode="json")))
    full = ConfigManager.load_config(source, case="ece4-as4")
    assert config.model_dump(mode="json") == full.model_dump(mode="json")
    assert workflow_digest(source, full) != old


def test_bootstrap_defaults_import_without_third_party_packages():
    subprocess.run([sys.executable, "-S", "-c", "from src.config.defaults import ENV_MODULES; assert ENV_MODULES == ''"], cwd=ROOT, check=True)
