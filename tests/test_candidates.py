from pathlib import Path

from src.cli.run_load_balancer_autosubmit import candidate_ranks, component_rank_bounds, local_refinement_candidates, minimum_packing, pack_rank_candidates, select_candidates
from src.config.config_manager import ConfigManager
from src.packing import build_packing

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
    for candidate in pack_rank_candidates(config, models, first):
        packing = build_packing(config, candidate["nodes"], {name: candidate[name] for name in config.components.balanced})
        assert packing.allocated_cores == candidate["nodes"] * config.platform.cores_per_node


def test_candidates_explore_physical_scriptengine_ranks_beyond_observations():
    config = ConfigManager.load_config(ROOT / "config" / "ecearth4-scriptengine.yml")
    models = {
        "oifs": ((100.0, 0.9, 1e-5), (1.0, 1e-4)),
        "nemo": ((100.0, 0.9, 1e-5), (1.0, 1e-4)),
    }
    rows = [
        {"component_name": component, "nproc": str(nproc), "sypd": "10", "chsy": "100"}
        for component, values in (("oifs", (54, 109)), ("nemo", (223, 443)))
        for nproc in values
    ]
    bounds = component_rank_bounds(config, rows, models, "ece4-scriptengine")
    assert bounds["oifs"][0] == config.scalability.min_nodes
    assert bounds["nemo"][0] == config.scalability.min_nodes
    assert bounds["oifs"][1] > 109
    assert bounds["nemo"][1] > 443
    packed = pack_rank_candidates(
        config,
        models,
        [{"oifs": bounds["oifs"][1], "nemo": config.scalability.max_nodes, "fixed_nodes": config.scalability.max_nodes}],
        case="ece4-scriptengine",
        upper_bounds={component: bound[1] for component, bound in bounds.items()},
        rows=rows,
    )
    assert "rank_extrapolation" not in packed[0]


def test_selection_excludes_measured_and_nearby_rank_layouts(monkeypatch):
    import src.cli.run_load_balancer_autosubmit as candidate_module

    config = ConfigManager.load_config(ROOT / "config" / "ecearth4-scriptengine.yml")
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
    monkeypatch.setattr(candidate_module, "ranked_candidates", lambda *args, **kwargs: ranked)

    selected = select_candidates(config, models, rows, set(), case="ece4-scriptengine")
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


def test_local_refinement_transfers_oifs_core_quanta_from_nemo(tmp_path):
    config = ConfigManager.load_config(ROOT / "config" / "ecearth4-as4.yml")
    packing_path = tmp_path / "incumbent.yml"
    from src.packing import write_packing
    write_packing(packing_path, build_packing(config, 9, {"oifs": 204, "nemo": 173}))
    rows = []
    for member, oifs_time, sypd, chsy in ((1, 170, 40, 600), (2, 153, 45, 527)):
        values = {"oifs": (204, oifs_time), "nemo": (173, 129), "coupled": (377, oifs_time)}
        for component, (nproc, exec_time) in values.items():
            component_sypd = sypd if component in {"oifs", "coupled"} else 2 * sypd
            rows.append({"phase": "balancing", "iteration": "2", "member": str(member), "chunk": "1", "component_name": component, "nproc": str(nproc), "exec_time": str(exec_time), "sypd": str(component_sypd), "chsy": str(chsy), "packing": str(packing_path)})
    models = {"oifs": ((100., .9, 1e-5), (1., 1e-4)), "nemo": ((200., .9, 1e-5), (1., 1e-4))}
    candidates = local_refinement_candidates(config, rows, models, set())
    assert candidates[0]["strategy"] == "local_refinement"
    assert "nodes" not in candidates[0]
    assert (candidates[0]["oifs"], candidates[0]["nemo"]) == (205, 169)
