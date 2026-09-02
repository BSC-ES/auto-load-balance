"""Reference integration: direct ScriptEngine + EC-Earth 4."""
from __future__ import annotations

from .contract import IntegrationContext, IntegrationInfo, RankAllocation, RunRequest, RunResult
from .reference_common import collect_result, delegated_result, packed_from_layout, require_config


class Ece4ScriptEngineIntegration:
    info = IntegrationInfo(
        id="ece4-scriptengine",
        label="EC-Earth 4 + direct ScriptEngine",
        workflow_model="AutoLB direct orchestration coupled to EC-Earth 4 through ScriptEngine",
        config_name="ecearth4-scriptengine.yml",
        legacy_adapter="scriptengine",
        capabilities=("scriptengine", "slurm", "taskset", "durable-state", "measured-metrics"),
        assumptions=(
            "AutoLB owns the local workflow state while ScriptEngine and Slurm own each remote simulation",
            "the configured project is already compiled and AutoLB writes only isolated runtime descendants",
        ),
        unsupported=(
            "Autosubmit job-list mutation",
            "model build or scientific configuration changes",
        ),
        dependencies=("ScriptEngine", "Slurm", "SSH", "deps/lucia-lite"),
        validation=(
            "tests/test_scriptengine.py",
            "tests/test_backend_regressions.py::test_case_resolver_selects_explicit_backend_profiles",
        ),
    )

    def validate(self, context: IntegrationContext) -> None:
        config = require_config(context)
        if config.packing_rules is None:
            raise ValueError("ece4-scriptengine requires ScriptEngine packing_rules")
        if config.scriptengine is None:
            raise ValueError("ece4-scriptengine requires the scriptengine section")

    def pack(self, context: IntegrationContext, allocation: RankAllocation):
        config = require_config(context)
        from ..packing import build_packing

        layout = build_packing(config, allocation.nodes, dict(allocation.ranks))
        return packed_from_layout(
            layout,
            config,
            {"adapter": "scriptengine", "packing": "slurm-wrapper-taskset", "groups": layout.groups},
        )

    def run(self, context: IntegrationContext, request: RunRequest) -> RunResult:
        return delegated_result(request, "src/cli/run_ece4_scriptengine.py")

    def collect(self, context: IntegrationContext, result: RunResult):
        return collect_result(context, result)


INTEGRATION = Ece4ScriptEngineIntegration()
