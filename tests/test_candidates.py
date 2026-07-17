from pathlib import Path

from src.cli.run_load_balancer_autosubmit import candidate_ranks
from src.config.config_manager import ConfigManager
from src.packing import build_packing

ROOT = Path(__file__).resolve().parents[1]


def test_candidates_are_deterministic_and_packable():
    config = ConfigManager.load_config(ROOT / "config.yml")
    models = {
        "oifs": ((100.0, 0.9, 1e-5), (1.0, 1e-4)),
        "nemo": ((100.0, 0.9, 1e-5), (1.0, 1e-4)),
    }
    first = candidate_ranks(config, models, 100)
    second = candidate_ranks(config, models, 100)
    assert first == second
    assert len(first) == config.balancing.members
    for ranks in first:
        packing = build_packing(config, config.scalability.max_nodes, ranks)
        assert packing.allocated_cores == config.scalability.max_nodes * 112
