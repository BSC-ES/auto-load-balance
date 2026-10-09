from pathlib import Path

import pytest
import yaml

from src.config.config_manager import ConfigManager
from src.core.exceptions import ConfigError
from src.packing import PackingError, build_packing, scalability_node_counts

ROOT = Path(__file__).resolve().parents[1]


def test_current_configuration_derives_ets_and_node_counts():
    config = ConfigManager.load_config(ROOT / "config" / "ecearth4-as4.yml")
    assert config.ets == pytest.approx(0.5)
    assert scalability_node_counts(4, 20, 5) == [4, 8, 12, 16, 20]


@pytest.mark.parametrize("nodes", [4, 8, 12, 16, 20])
def test_scalability_packings_conserve_all_node_cores(nodes):
    config = ConfigManager.load_config(ROOT / "config" / "ecearth4-as4.yml")
    packing = build_packing(config, nodes)
    assert packing.allocated_cores == nodes * config.platform.cores_per_node
    assert packing.ranks["oifs"] * 4 == packing.cores["oifs"]
    assert packing.ranks["nemo"] == packing.cores["nemo"]
    assert packing.ranks["rnfm"] == 1
    assert packing.ranks["xios"] == nodes
    assert packing.idle_cores >= nodes
    layouts = [
        {component: ranks for component, ranks in group.items() if component != "nodes"}
        for group in packing.groups
        for _ in range(group["nodes"])
    ]
    assert all(layout["oifs"] > 0 and layout["nemo"] > 0 for layout in layouts)
    assert max(layout["oifs"] for layout in layouts) - min(layout["oifs"] for layout in layouts) <= 1


def test_rejects_non_balanced_candidate_change():
    config = ConfigManager.load_config(ROOT / "config" / "ecearth4-as4.yml")
    with pytest.raises(PackingError, match="only balanced"):
        build_packing(config, 4, {"oifs": 50, "nemo": 100, "xios": 2})


def test_component_threads_use_declared_names_and_reject_legacy_block(tmp_path):
    data = yaml.safe_load((ROOT / "config" / "ecearth4-as4.yml").read_text())

    data["component_nthreads"] = {"OpenIFS": 4}
    path = tmp_path / "external-name.yml"
    path.write_text(yaml.safe_dump(data, sort_keys=False))
    with pytest.raises(ConfigError, match="component_nthreads"):
        ConfigManager.load_config(path)

    data["component_nthreads"] = {"oifs": 4}
    data["configuration"] = {"oifs": {"omp_num_threads": 4}}
    path = tmp_path / "legacy-thread-block.yml"
    path.write_text(yaml.safe_dump(data, sort_keys=False))
    with pytest.raises(ConfigError, match="configuration"):
        ConfigManager.load_config(path)


def test_rejects_inconsistent_ets(tmp_path):
    invalid = yaml.safe_load((ROOT / "config" / "ecearth4-as4.yml").read_text())
    invalid["balancing"] = {"ets": 0.4}
    path = tmp_path / "config.yml"
    path.write_text(yaml.safe_dump(invalid))
    with pytest.raises(ConfigError, match="ets"):
        ConfigManager.load_config(path)


def test_packing_groups_are_written_in_compact_taskset_format(tmp_path):
    from src.packing import write_packing
    config = ConfigManager.load_config(ROOT / "config" / "ecearth4-as4.yml")
    output = tmp_path / "packing.yml"
    write_packing(output, build_packing(config, 9, {"oifs": 202, "nemo": 152}))
    text = output.read_text()
    assert "groups:\n  - {nodes:" in text
    assert yaml.safe_load(text)["nodes"] == 9



def test_single_oifs_packing_uses_each_node_capacity():
    config = ConfigManager.load_config(ROOT / "config" / "ecearth4-as4.yml")
    config.components.balanced = ["oifs"]

    packing = build_packing(config, 6)

    assert packing.ranks["oifs"] > 0
    assert packing.allocated_cores == 6 * config.platform.cores_per_node
    layouts = [
        {name: value for name, value in group.items() if name != "nodes"}
        for group in packing.groups
        for _ in range(group["nodes"])
    ]
    assert all(layout["oifs"] > 0 for layout in layouts)
