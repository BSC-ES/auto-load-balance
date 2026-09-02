"""Reference integration: read-only analysis of an existing measurement set."""
from __future__ import annotations

from .contract import IntegrationContext, IntegrationInfo, RankAllocation, RunRequest, RunResult
from .reference_common import collect_result, delegated_result, packed_from_layout, require_config


class BalancerIntegration:
    info = IntegrationInfo(
        id="balancer",
        label="AutoLB read-only balancer",
        workflow_model="existing Lucia measurement data without model execution",
        config_name=None,
        legacy_adapter="rank-only",
        capabilities=("read-only", "taskset", "measured-metrics"),
        assumptions=(
            "the input CSV already contains complete canonical or Lucia component rows",
            "the supplied EC-Earth 4 profile describes any proposed taskset layout",
        ),
        unsupported=(
            "workflow submission",
            "model execution and live metric collection",
        ),
        dependencies=("Python", "PyYAML", "deps/lucia-lite-compatible CSV data"),
        validation=(
            "tests/test_balance_policy.py",
            "tests/test_backend_regressions.py::test_case_resolver_selects_explicit_backend_profiles",
        ),
    )

    def validate(self, context: IntegrationContext) -> None:
        config = require_config(context)
        if config.packing_rules is None:
            raise ValueError("the read-only balancer needs a ScriptEngine-compatible packing profile")

    def pack(self, context: IntegrationContext, allocation: RankAllocation):
        config = require_config(context)
        from ..packing import build_packing

        layout = build_packing(config, allocation.nodes, dict(allocation.ranks))
        return packed_from_layout(
            layout,
            config,
            {"adapter": "read-only", "packing": "slurm-wrapper-taskset", "groups": layout.groups},
        )

    def run(self, context: IntegrationContext, request: RunRequest) -> RunResult:
        return delegated_result(request, "src/cli/run_balancer.py (read-only; no submission)")

    def collect(self, context: IntegrationContext, result: RunResult):
        return collect_result(context, result)


INTEGRATION = BalancerIntegration()
