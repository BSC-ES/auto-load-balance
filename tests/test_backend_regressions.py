from pathlib import Path

import pytest
import yaml

from src.cli.collect_metrics_autosubmit import validate_table
from src.cli.run_load_balancer_autosubmit import pack_rank_candidates, update_balancing_processors
from src.config.config_manager import ConfigManager
from src.packing import build_packing

ROOT = Path(__file__).resolve().parents[1]
AS4_CONFIG_PATH = ROOT / "config" / "ecearth4-as4.yml"
AS3_CONFIG_PATH = ROOT / "config" / "ecearth3-as3.yml"


def test_case_profiles_are_explicit_and_backend_specific():
    as4 = ConfigManager.load_config(AS4_CONFIG_PATH)
    as3 = ConfigManager.load_config(AS3_CONFIG_PATH)

    assert as4.execution.backend == "scriptengine"
    assert as4.configuration.oifs.omp_num_threads == 4
    assert as4.packing_rules.layout == "heterogeneous"
    assert as4.scalability.members == 5

    assert as3.execution.backend == "autosubmit3"
    assert as3.configuration.oifs.omp_num_threads == 1
    assert as3.packing_rules.layout == "homogeneous"
    assert as3.execution.fixed_processes == {"xios": 10}
    assert as3.scalability.members == 4


def test_case_entrypoints_select_the_matching_profile():
    for name, profile in (
        ("load_balance_launch_as4.sh", "ecearth4-as4"),
        ("post_lucia_as4.sh", "ecearth4-as4"),
        ("final_report_as4.sh", "ecearth4-as4"),
        ("load_balance_launch_as3.sh", "ecearth3-as3"),
        ("post_lucia_as3.sh", "ecearth3-as3"),
        ("final_report_as3.sh", "ecearth3-as3"),
    ):
        text = (ROOT / "scripts" / name).read_text()
        assert f"config/{profile}.yml" in text
        assert "config.yml" not in text


def test_as4_candidate_keeps_scriptengine_packing():
    config = ConfigManager.load_config(AS4_CONFIG_PATH)
    models = {
        "oifs": ((100.0, 0.9, 1e-5), (1.0, 1e-4)),
        "nemo": ((100.0, 0.9, 1e-5), (1.0, 1e-4)),
    }
    packed = pack_rank_candidates(config, models, [{"oifs": 202, "nemo": 152}])
    assert len(packed) == 1
    candidate = packed[0]
    assert candidate["nodes"] == 9

    packing = build_packing(config, candidate["nodes"], {
        name: candidate[name] for name in config.components.balanced
    })
    assert packing.ranks["oifs"] * 4 == packing.cores["oifs"]
    assert packing.ranks["xios"] == candidate["nodes"]
    assert packing.ranks["rnfm"] == 1
    assert packing.allocated_cores == candidate["nodes"] * config.platform.cores_per_node


def test_as3_candidate_uses_raw_ranks_and_whole_nodes():
    config = ConfigManager.load_config(AS3_CONFIG_PATH)
    models = {
        "oifs": ((100.0, 0.9, 1e-5), (1.0, 1e-4)),
        "nemo": ((100.0, 0.9, 1e-5), (1.0, 1e-4)),
    }
    packed = pack_rank_candidates(config, models, [{"oifs": 448, "nemo": 437}])
    assert packed == [{
        "nodes": 8,
        "oifs": 448,
        "nemo": 437,
        "strategy": "global_search",
        "refinement_source": None,
    }]


def test_elpin_rank_reconciliation_is_as3_only(tmp_path):
    packing_data = {
        "ranks": {"oifs": 448, "nemo": 437},
        "cores": {"oifs": 448, "nemo": 437},
        "allocated_cores": 896,
        "idle_cores": 11,
    }
    packing_path = tmp_path / "packing.yml"
    packing_path.write_text(yaml.safe_dump(packing_data, sort_keys=False))
    table = tmp_path / "table.csv"
    table.write_text(
        "component_name,nproc,nthreads,ncores\n"
        "openifs,448,1,448\n"
        "oceanx,433,1,433\n"
    )

    validate_table(table, packing_path, AS3_CONFIG_PATH)
    reconciled = yaml.safe_load(packing_path.read_text())
    assert reconciled["requested_ranks"]["nemo"] == 437
    assert reconciled["ranks"]["nemo"] == 433

    packing_path.write_text(yaml.safe_dump(packing_data, sort_keys=False))
    with pytest.raises(ValueError, match="accounting mismatch"):
        validate_table(table, packing_path, AS4_CONFIG_PATH)


def test_as3_processor_update_writes_raw_rank_templates(tmp_path):
    root = tmp_path / "abfc"
    jobs_dir = root / "conf"
    jobs_dir.mkdir(parents=True)
    (jobs_dir / "jobs_abfc.conf").write_text(
        "[SIM_BALANCING_1_1]\nFILE = old-1\nPROCESSORS = 112\n\n"
        "[SIM_BALANCING_1_2]\nFILE = old-2\nPROCESSORS = 112\n"
    )
    runtime = root / "proj" / "auto-ecearth3" / "sources" / "runtime" / "autosubmit"
    runtime.mkdir(parents=True)
    (runtime / "ece-esm.sh").write_text("source ./ecconf.cfg\n\nconfigure\n")

    config = ConfigManager.load_config(AS3_CONFIG_PATH)
    jobs_path = update_balancing_processors(root, 1, [
        {"nodes": 5, "oifs": 370, "nemo": 126},
        {"nodes": 6, "oifs": 448, "nemo": 137},
    ], config)

    parser = __import__("configparser").ConfigParser()
    parser.read(jobs_path)
    assert parser.get("SIM_BALANCING_1_1", "PROCESSORS") == "560"
    assert parser.get("SIM_BALANCING_1_2", "PROCESSORS") == "672"
    template = root / "auto_lb_workflow" / "out" / "as3" / "templates" / "SIM_BALANCING_1_1.tmpl.sh"
    text = template.read_text()
    assert "export MY_IFS_NPROC=370" in text
    assert "export MY_NEM_NPROC=126" in text
    assert "runtime_SIM_BALANCING_1_1" in text
