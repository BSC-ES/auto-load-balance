import csv
from dataclasses import replace
from pathlib import Path

import pytest

from src.config.cases import CASE_NAMES, CASE_SPECS, resolve_case
from src.config.config_manager import ConfigManager
from src.integrations import (
    CONTRACT_VERSION,
    IntegrationContext,
    RankAllocation,
    RunRequest,
    RunResult,
    assert_conformant,
    contract_errors,
    get_integration,
    integration_names,
    validate_metric_rows,
)
from src.packing import build_packing


ROOT = Path(__file__).resolve().parents[1]
PROFILES = {
    "ece3-as3": ROOT / "config" / "ecearth3-as3.yml",
    "ece4-as4": ROOT / "config" / "ecearth4-as4.yml",
    "ece4-scriptengine": ROOT / "config" / "ecearth4-scriptengine.yml",
    "balancer": ROOT / "config" / "ecearth4-as4.yml",
}


def context_for(name: str, output_dir: Path) -> IntegrationContext:
    path = PROFILES[name]
    return IntegrationContext(ROOT, path, ConfigManager.load_config(path), output_dir)


def test_integrations_are_discovered_without_a_case_registry_edit():
    assert set(PROFILES) <= set(integration_names())
    assert set(PROFILES) <= set(CASE_NAMES)
    for name in integration_names():
        integration = get_integration(name)
        assert CASE_SPECS[name].integration is integration
        assert CASE_SPECS[name].name == integration.info.id
        assert integration.info.workflow_model
        assert integration.info.contract_version == CONTRACT_VERSION


def test_discovered_integrations_are_structurally_conformant():
    for name in integration_names():
        integration = get_integration(name)
        assert contract_errors(integration) == []
        assert_conformant(integration)


def test_contract_checker_reports_missing_surface():
    class Incomplete:
        info = object()

    errors = contract_errors(Incomplete())
    assert "info must be an IntegrationInfo" in errors
    assert any(error.startswith("pack must be callable") for error in errors)
    with pytest.raises(TypeError, match="invalid AutoLB integration"):
        assert_conformant(Incomplete())


@pytest.mark.parametrize("name", sorted(PROFILES))
def test_reference_lifecycle_maps_layouts_and_metrics(tmp_path, name):
    context = context_for(name, tmp_path)
    integration = get_integration(name)
    integration.validate(context)

    nodes = context.config.scalability.min_nodes
    requested = RankAllocation(nodes, {component: nodes for component in context.config.components.balanced})
    packed = integration.pack(context, requested)
    assert packed.nodes == nodes
    assert packed.allocated_cores == sum(packed.cores.values()) + packed.idle_cores
    assert all(packed.cores[name] == packed.ranks[name] * packed.threads[name] for name in packed.ranks)

    request = RunRequest(f"SIM_SCALABILITY_{name}", "scalability", 1, 1, packed)
    delegated = integration.run(context, request)
    assert delegated.task_id == request.task_id
    assert delegated.status == "delegated"

    table = tmp_path / "metrics.csv"
    rows = []
    for component in context.config.components.balanced:
        rows.append({
            "component_name": component,
            "nproc": packed.ranks[component],
            "nthreads": packed.threads[component],
            "ncores": packed.cores[component],
            "sypd": "1.0",
            "chsy": "1.0",
            "cpl_cost": "0.0",
        })
    rows.append({
        "component_name": "coupled",
        "nproc": sum(packed.ranks.values()),
        "nthreads": 1,
        "ncores": sum(packed.cores.values()),
        "sypd": "1.0",
        "chsy": "1.0",
        "cpl_cost": "0.0",
    })
    with table.open("w", newline="", encoding="utf8") as stream:
        writer = csv.DictWriter(stream, fieldnames=rows[0])
        writer.writeheader()
        writer.writerows(rows)

    completed = replace(delegated, status="completed", artifacts={"metrics": str(table)})
    collected = integration.collect(context, completed)
    assert {row["component_name"] for row in collected} >= {*context.config.components.balanced, "coupled"}
    validate_metric_rows(collected, context.config.components.balanced)


def test_metric_contract_canonicalizes_known_lucia_names():
    rows = [
        {"component_name": "OpenIFS", "nproc": "2", "nthreads": "4", "ncores": "8", "sypd": "1", "chsy": "2", "cpl_cost": "0"},
        {"component_name": "oceanx", "nproc": "2", "nthreads": "1", "ncores": "2", "sypd": "1", "chsy": "2", "cpl_cost": "0"},
        {"component_name": "Coupled", "nproc": "4", "nthreads": "1", "ncores": "4", "sypd": "1", "chsy": "4", "cpl_cost": "0"},
    ]
    normalized = validate_metric_rows(rows, ["oifs", "nemo"])
    assert [row["component_name"] for row in normalized] == ["oifs", "nemo", "coupled"]


def test_packed_allocation_rejects_bad_core_accounting():
    with pytest.raises(ValueError, match="does not conserve cores"):
        from src.integrations import PackedAllocation

        PackedAllocation(1, {"model": 1}, {"model": 2}, {"model": 2}, 3, 0)
