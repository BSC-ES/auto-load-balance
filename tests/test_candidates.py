import math
from pathlib import Path

import pytest

from src.cli.run_load_balancer_autosubmit import (
    candidate_ranks,
    full_physical_rank_bounds,
    minimum_packing,
    pack_rank_candidates,
    physical_boundary_allocations,
    select_candidates,
)
from src.config.config_manager import ConfigManager
from src.packing import PackingError, build_packing

ROOT = Path(__file__).resolve().parents[1]


def test_candidates_are_deterministic_and_packable():
    config = ConfigManager.load_config(ROOT / "config" / "ecearth4-as4.yml")
    models = {
        "oifs": ((100.0, 0.9, 1e-5), (1.0, 1e-4)),
        "nemo": ((100.0, 0.9, 1e-5), (1.0, 1e-4)),
    }
    first = candidate_ranks(config, models, 100)
    second = candidate_ranks(config, models, 100)
    assert first == second
    assert len(first) == config.balancing.members
    assert len({(candidate["oifs"], candidate["nemo"]) for candidate in first}) == len(first)
    assert all("nodes" not in candidate for candidate in first)
    assert all(candidate[component] % 2 == 0 for candidate in first for component in config.components.balanced)
    for candidate in pack_rank_candidates(config, first):
        assert all(candidate[component] % 2 == 0 for component in config.components.balanced)
        packing = build_packing(config, candidate["nodes"], {name: candidate[name] for name in config.components.balanced})
        assert packing.allocated_cores == candidate["nodes"] * config.platform.cores_per_node


def test_candidates_explore_physical_scriptengine_ranks_beyond_observations():
    config = ConfigManager.load_config(ROOT / "config" / "ecearth4-scriptengine.yml", case="ece4-scriptengine")
    bounds = full_physical_rank_bounds(config, "ece4-scriptengine")
    assert bounds["oifs"][0] == config.scalability.min_nodes
    assert bounds["nemo"][0] == config.scalability.min_nodes
    assert bounds["oifs"][1] > 109
    assert bounds["nemo"][1] > 443
    packed = pack_rank_candidates(
        config,
        [{"oifs": bounds["oifs"][1], "nemo": config.scalability.max_nodes}],
        case="ece4-scriptengine",
        upper_bounds={component: bound[1] for component, bound in bounds.items()},
    )
    assert "rank_extrapolation" not in packed[0]


@pytest.mark.parametrize(
    ("case", "profile"),
    [
        ("ece3-as3", "ecearth3-as3.yml"),
        ("ece4-as4", "ecearth4-as4.yml"),
        ("ece4-scriptengine", "ecearth4-scriptengine.yml"),
        ("balancer", "ecearth4-as4.yml"),
    ],
)
def test_global_candidate_search_uses_full_physical_domain_for_every_case(monkeypatch, case, profile):
    import src.balancers.function_fit as candidate_module

    config = ConfigManager.load_config(ROOT / "config" / profile)
    models = {
        "oifs": ((100.0, 0.9, 1e-5), (1.0, 1e-4)),
        "nemo": ((100.0, 0.9, 1e-5), (1.0, 1e-4)),
    }
    lower = 1 if case == "ece3-as3" else config.scalability.min_nodes
    observations = [
        {"component_name": component, "nproc": str(lower)}
        for component in config.components.balanced
    ]
    bounds = full_physical_rank_bounds(config, case)

    boundaries = physical_boundary_allocations(config, case, bounds)
    captured = []

    def capture(_config, _models, allocations, *_):
        captured.extend(allocations)
        return [(float(index), allocation) for index, allocation in enumerate(allocations)]

    monkeypatch.setattr(candidate_module, "score_rank_allocations", capture)
    candidate_ranks(config, models, samples=1, rows=observations, count=1, case=case)
    assert captured
    assert all(all(allocation[component] % 2 == 0 for component in config.components.balanced) for allocation in captured)
    assert all(
        bounds[component][0] <= allocation[component] <= bounds[component][1]
        for allocation in captured
        for component in config.components.balanced
    )

    for component in config.components.balanced:
        assert bounds[component][0] == lower
        assert bounds[component][1] > lower
        boundary = next(item for item in boundaries if item[component] == bounds[component][1])
        above = {**boundary, component: bounds[component][1] + 1}
        if case == "ece3-as3":
            required = sum(above.values()) + sum(config.fixed_processes.values())
            assert math.ceil(required / config.platform.cores_per_node) > config.scalability.max_nodes
        else:
            assert minimum_packing(config, boundary, case).nodes <= config.scalability.max_nodes
            with pytest.raises(PackingError):
                build_packing(config, config.scalability.max_nodes, above)


def test_selection_refills_the_global_sample_window(monkeypatch):
    import src.balancers.function_fit as candidate_module

    config = ConfigManager.load_config(ROOT / "config" / "ecearth4-as4.yml")
    config.balancing.members = 1
    config.balancing.optimizer_samples = 48
    config.balancing.balance_target_sypd_ratio = 0.0
    models = {
        "oifs": ((10.0, 0.5, 0.0), (1.0, 0.0)),
        "nemo": ((10.0, 0.5, 0.0), (1.0, 0.0)),
    }
    rows = [
        {"phase": "balancing", "iteration": "1", "member": "1", "chunk": "1", "component_name": component, "nproc": "100"}
        for component in ("oifs", "nemo")
    ]
    windows, draws = [], []

    def draw(_config, _models, samples, _rows, *, count, **kwargs):
        draws.append((samples, count))
        return [{"oifs": 100, "nemo": 100}] * count

    def ranked(_config, _models, _rows, _case, requested, _cache):
        windows.append(len(requested))
        historical = [(1.0, {"nodes": 8, "oifs": 100, "nemo": 100})]
        return historical if len(requested) == 12 else historical + [(0.9, {"nodes": 8, "oifs": 160, "nemo": 140})]

    monkeypatch.setattr(candidate_module, "candidate_ranks", draw)
    monkeypatch.setattr(candidate_module, "_rank_packed_window", ranked)

    selected = select_candidates(config, models, rows)

    assert draws == [(48, 48)]
    assert windows == [12, 24]
    assert (selected[0]["oifs"], selected[0]["nemo"]) == (160, 140)


def test_selection_excludes_measured_and_nearby_rank_layouts(monkeypatch):
    import src.balancers.function_fit as candidate_module

    config = ConfigManager.load_config(ROOT / "config" / "ecearth4-scriptengine.yml", case="ece4-scriptengine")
    config.balancing.members = 2
    config.balancing.balance_target_sypd_ratio = 0.0
    config.balancing.minimum_candidate_rank_distance = 0.05
    models = {
        "oifs": ((10.0, 0.5, 0.0), (1.0, 0.0)),
        "nemo": ((10.0, 0.5, 0.0), (1.0, 0.0)),
    }
    rows = [
        {"phase": "balancing", "iteration": "1", "member": "1", "chunk": "1", "component_name": component, "nproc": str(rank)}
        for component, rank in {"oifs": 196, "nemo": 95}.items()
    ]
    ranked = [
        (0.9, {"nodes": 8, "oifs": 196, "nemo": 95}),
        (0.8, {"nodes": 8, "oifs": 197, "nemo": 91}),
        (0.7, {"nodes": 8, "oifs": 175, "nemo": 120}),
        (0.6, {"nodes": 7, "oifs": 160, "nemo": 140}),
    ]
    monkeypatch.setattr(candidate_module, "candidate_ranks", lambda *args, **kwargs: [{}])
    monkeypatch.setattr(candidate_module, "_rank_packed_window", lambda *args: ranked)

    selected = select_candidates(config, models, rows, case="ece4-scriptengine")
    assert [(candidate["oifs"], candidate["nemo"]) for candidate in selected] == [(175, 120), (160, 140)]


def test_outlier_identity_is_qualified_by_phase_and_iteration():
    from src.cli.run_load_balancer_autosubmit import outlier_members, sample_key

    rows = []
    for member, oifs_sypd, nemo_sypd, oifs_chsy, nemo_chsy in (
        (1, 20, 40, 100, 100), (2, 30, 60, 90, 90), (3, 40, 80, 80, 80),
        (4, 10, 20, 200, 200),
    ):
        for component, sypd, chsy in (("oifs", oifs_sypd, oifs_chsy), ("nemo", nemo_sypd, nemo_chsy)):
            rows.append({"phase": "scalability", "iteration": "1", "member": str(member), "chunk": "1", "component_name": component, "sypd": str(sypd), "chsy": str(chsy)})
    # Balancing member 4 is a separate run, not the scaling outlier.
    for component in ("oifs", "nemo"):
        rows.append({"phase": "balancing", "iteration": "1", "member": "4", "chunk": "1", "component_name": component, "sypd": "50", "chsy": "50"})

    excluded = outlier_members(rows, ["oifs", "nemo"])
    assert sample_key(rows[6]) in excluded
    assert sample_key(rows[-1]) not in excluded


def test_predicted_ranks_use_the_minimum_feasible_node_count():
    config = ConfigManager.load_config(ROOT / "config" / "ecearth4-as4.yml")
    packing = minimum_packing(config, {"oifs": 202, "nemo": 152})
    assert packing.nodes == 9
    assert packing.ranks["oifs"] == 202
    assert packing.ranks["nemo"] == 152


def test_single_component_candidates_remain_rank_distinct_after_packing():
    config = ConfigManager.load_config(ROOT / "config" / "ecearth4-as4.yml")
    config.components.balanced = ["oifs"]
    models = {"oifs": ((100.0, 0.9, 1e-5), (1.0, 1e-4))}

    requested = candidate_ranks(config, models, 100, count=config.balancing.members)
    packed = pack_rank_candidates(config, requested)

    assert len(packed) == config.balancing.members
    assert len({(candidate["nodes"], candidate["oifs"]) for candidate in packed}) == len(packed)
