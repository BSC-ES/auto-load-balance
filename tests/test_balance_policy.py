from pathlib import Path

import pytest

import src.balancers.function_fit as candidate_module
from src.cli.run_load_balancer_autosubmit import (
    balance_transfer_candidates,
    component_sypd_balance,
    measured_component_balance,
    measured_objective,
    write_diagnostics,
)
from src.config.config_manager import ConfigManager
from src.packing import build_packing, write_packing

ROOT = Path(__file__).resolve().parents[1]


def test_component_sypd_balance_is_an_absolute_ratio():
    assert component_sypd_balance({"oifs": 20.0, "nemo": 20.0}) == 1.0
    assert component_sypd_balance({"oifs": 20.0, "nemo": 50.0}) == pytest.approx(0.4)


def test_measured_objective_defaults_to_tts_ets_not_component_balance():
    config = ConfigManager.load_config(ROOT / "config" / "ecearth4-scriptengine.yml", case="ece4-scriptengine")
    rows = []
    for member, component_sypd, coupled_sypd, coupled_chsy in (
        ("1", {"oifs": 24.0, "nemo": 60.0}, 24.0, 120.0),
        ("2", {"oifs": 20.0, "nemo": 20.0}, 20.0, 100.0),
        ("3", {"oifs": 12.0, "nemo": 12.0}, 12.0, 300.0),
    ):
        for component, sypd in component_sypd.items():
            rows.append({"phase": "balancing", "iteration": "1", "member": member, "chunk": "1", "component_name": component, "sypd": str(sypd), "chsy": "10"})
        rows.append({"phase": "balancing", "iteration": "1", "member": member, "chunk": "1", "component_name": "coupled", "sypd": str(coupled_sypd), "chsy": str(coupled_chsy)})
    coupled = [row for row in rows if row["component_name"] == "coupled"]
    balance = measured_component_balance(rows, config.components.balanced)
    scores = measured_objective(config, coupled, rows)
    assert config.balancing.balance_weight == 0.0
    assert balance[("balancing", "1", "1", "1")] == pytest.approx(0.4)
    assert balance[("balancing", "1", "2", "1")] == 1.0
    assert scores[("balancing", "1", "1", "1")] > scores[("balancing", "1", "2", "1")]


@pytest.mark.parametrize("name", ["ecearth3-as3.yml", "ecearth4-as4.yml", "ecearth4-scriptengine.yml"])
def test_shipped_profiles_use_performance_only_selection(name):
    config = ConfigManager.load_config(ROOT / "config" / name)
    assert config.balancing.balance_weight == 0.0
    assert config.balancing.minimum_candidate_rank_distance > 0


@pytest.mark.parametrize("model, expected", [("coupling_aware", (10, 1)), ("ideal_bottleneck", (1, 1))])
def test_useful_balance_does_not_override_coupled_objective(monkeypatch, model, expected):
    config = ConfigManager.load_config(ROOT / "config" / "ecearth4-scriptengine.yml", case="ece4-scriptengine")
    config.balancing.balance_weight = 0.0
    config.balancing.prediction_model = model
    models = {
        "oifs": ((10.0, 0.5, 0.0), (1.0, 0.0)),
        "nemo": ((10.0, 0.5, 0.0), (1.0, 0.0)),
    }
    ranked = [
        (0.9, {"nodes": 5, "oifs": 10, "nemo": 1}),
        (0.8, {"nodes": 5, "oifs": 1, "nemo": 1}),
        (0.7, {"nodes": 5, "oifs": 2, "nemo": 2}),
    ]
    monkeypatch.setattr(candidate_module, "ranked_candidates", lambda *args, **kwargs: ranked)
    selected = candidate_module.select_candidates(config, models, [], set(), case="balancer")
    assert (selected[0]["oifs"], selected[0]["nemo"]) == expected
    assert selected[0]["balance_target_met"] == (model == "ideal_bottleneck")


def test_final_diagnostic_marks_an_earlier_winner(tmp_path):
    config = ConfigManager.load_config(ROOT / "config" / "ecearth4-scriptengine.yml", case="ece4-scriptengine")
    selected_packing = tmp_path / "selected.yml"
    final_packing = tmp_path / "final.yml"
    write_packing(selected_packing, build_packing(config, 4, {"oifs": 60, "nemo": 167}))
    write_packing(final_packing, build_packing(config, 4, {"oifs": 64, "nemo": 160}))
    rows = []
    for iteration, ranks, packing, component_sypd, coupled_sypd, coupled_chsy in (
        ("0", {"oifs": 60, "nemo": 167}, selected_packing, {"oifs": 24.0, "nemo": 60.0}, 24.0, 120.0),
        ("1", {"oifs": 64, "nemo": 160}, final_packing, {"oifs": 20.0, "nemo": 20.0}, 20.0, 100.0),
    ):
        for component, sypd in component_sypd.items():
            rows.append({"phase": "balancing", "iteration": iteration, "member": "1", "chunk": "1", "component_name": component, "nproc": str(ranks[component]), "sypd": str(sypd), "chsy": "50", "cpl_cost": "1", "packing": str(packing)})
        rows.append({"phase": "balancing", "iteration": iteration, "member": "1", "chunk": "1", "component_name": "coupled", "nproc": str(sum(ranks.values())), "sypd": str(coupled_sypd), "chsy": str(coupled_chsy), "cpl_cost": "1", "packing": str(packing)})
    models = {
        "oifs": ((30.0, 0.9, 1e-5), (1.0, 1e-4)),
        "nemo": ((70.0, 0.9, 1e-5), (1.0, 1e-4)),
    }
    write_diagnostics(
        tmp_path, rows, [], models, [], set(), 1, config,
        selected=("balancing", "0", "1", "1"), show_candidates=False,
        output_stem="winner", output_dir=tmp_path, candidate_dir=tmp_path,
    )
    svg = (tmp_path / "winner.svg").read_text(encoding="utf8")
    assert "SIM_BALANCING_0_1" in svg
    assert "SELECTED WINNER" not in svg
    assert "WINNER" in svg
    assert "Selection policy: TTS 50%" in svg
    assert "ETS 50%" in svg
    assert "EDP reporting only" in svg
    assert "EDP N/A" in svg



def test_single_oifs_diagnostics_render(tmp_path):
    config = ConfigManager.load_config(ROOT / "config" / "ecearth4-as4.yml")
    config.components.balanced = ["oifs"]
    rows = []
    for member, nodes, ranks, sypd, chsy in ((1, 4, 80, 10.0, 300.0), (2, 6, 120, 14.0, 400.0), (3, 8, 160, 16.0, 550.0)):
        packing = tmp_path / f"packing_{member}.yml"
        write_packing(packing, build_packing(config, nodes, {"oifs": ranks}))
        for component, nproc in (("oifs", ranks), ("coupled", ranks + nodes + 1)):
            rows.append({"phase": "scalability", "iteration": "1", "member": str(member), "chunk": "1", "component_name": component, "nproc": str(nproc), "sypd": str(sypd), "chsy": str(chsy), "cpl_cost": "1", "packing": str(packing)})
    models = {"oifs": ((100.0, 0.9, 1e-5), (1.0, 1e-4))}
    write_diagnostics(
        tmp_path, rows, [{"nodes": 4, "oifs": 100, "strategy": "global_search"}], models,
        [({"nodes": 4, "oifs": 80}, 10.0, 300.0)], set(), 1, config,
        output_dir=tmp_path, candidate_dir=tmp_path,
    )
    assert "OIFS 80" in (tmp_path / "diagnostics_1.svg").read_text(encoding="utf8")


def test_balance_transfer_keeps_the_same_packing_budget(tmp_path):
    config = ConfigManager.load_config(ROOT / "config" / "ecearth4-scriptengine.yml", case="ece4-scriptengine")
    ranks = {"oifs": 104, "nemo": 133}
    packing = build_packing(config, 5, ranks)
    packing_path = tmp_path / "incumbent.yml"
    write_packing(packing_path, packing)
    rows = []
    for component, nproc, sypd in (("oifs", 104, 20.685), ("nemo", 133, 49.134), ("coupled", 237, 20.649)):
        rows.append({
            "phase": "balancing", "iteration": "2", "member": "1", "chunk": "1",
            "component_name": component, "nproc": str(nproc), "sypd": str(sypd),
            "chsy": "600", "exec_time": "333", "packing": str(packing_path),
        })
    models = {
        "oifs": ((0.285568897922316, 0.9965816126614704, 1e-5), (331.7478601329501, 0.0037635303067272054)),
        "nemo": ((0.40458964572629447, 0.9993503169026878, 4.535271182707305e-08), (59.90862973721249, 0.0005663173456738514)),
    }
    candidates = balance_transfer_candidates(config, rows, models, set(), "balancer")
    assert candidates
    target = max(candidates, key=lambda candidate: candidate["balance_step"])
    assert target["oifs"] > ranks["oifs"]
    assert target["nemo"] < ranks["nemo"]
    assert "allow_balance_extrapolation" not in target
    target_packing = build_packing(config, 5, {name: target[name] for name in ranks})
    assert target_packing.idle_cores == packing.idle_cores
    assert 4 * target["oifs"] + target["nemo"] == 4 * ranks["oifs"] + ranks["nemo"]
