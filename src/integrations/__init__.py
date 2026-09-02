"""AutoLB's coupled workflow/model integration extension point."""

from .contract import (
    CONTRACT_VERSION,
    Integration,
    IntegrationContract,
    IntegrationContext,
    IntegrationError,
    IntegrationInfo,
    MetricRow,
    PackedAllocation,
    RankAllocation,
    RunRequest,
    RunResult,
    assert_conformant,
    canonical_metric_component,
    contract_errors,
    read_metric_table,
    validate_metric_rows,
)
from .registry import all_integrations, get_integration, integration_infos, integration_names

__all__ = [
    "CONTRACT_VERSION",
    "Integration",
    "IntegrationContract",
    "IntegrationContext",
    "IntegrationError",
    "IntegrationInfo",
    "MetricRow",
    "PackedAllocation",
    "RankAllocation",
    "RunRequest",
    "RunResult",
    "all_integrations",
    "assert_conformant",
    "canonical_metric_component",
    "contract_errors",
    "get_integration",
    "integration_infos",
    "integration_names",
    "read_metric_table",
    "validate_metric_rows",
]
