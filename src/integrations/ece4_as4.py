"""Reference integration: Autosubmit 4 + auto-ecearth4 + EC-Earth 4."""
from __future__ import annotations

from .contract import IntegrationContext, IntegrationInfo, RankAllocation, RunRequest, RunResult
from .reference_common import collect_result, delegated_result, packed_from_layout, require_config


class Ece4As4Integration:
    info = IntegrationInfo(
        id="ece4-as4",
        label="EC-Earth 4 + Autosubmit 4",
        workflow_model="Autosubmit 4 / auto-ecearth4 coupled to EC-Earth 4",
        config_name="ecearth4-as4.yml",
        legacy_adapter="scriptengine",
        capabilities=("scriptengine", "autosubmit4", "taskset", "measured-metrics"),
        assumptions=(
            "Autosubmit owns the graph and ScriptEngine launches slurm-wrapper-taskset jobs",
            "OIFS uses the declared OpenMP threads and fixed XIOS/RNFM resources are packed explicitly",
        ),
        unsupported=(
            "raw MPI launch semantics",
            "scientific validation of the EC-Earth configuration",
        ),
        dependencies=("Autosubmit 4", "auto-ecearth4", "ScriptEngine", "Slurm", "deps/lucia-lite"),
        validation=(
            "tests/test_generator.py",
            "tests/test_backend_regressions.py::test_as4_candidate_keeps_scriptengine_packing",
        ),
    )

    def validate(self, context: IntegrationContext) -> None:
        config = require_config(context)
        if config.packing_rules is None:
            raise ValueError("ece4-as4 requires ScriptEngine packing_rules")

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
        return delegated_result(request, "scripts/generate_autosubmit_workflow.py -> Autosubmit 4")

    def collect(self, context: IntegrationContext, result: RunResult):
        return collect_result(context, result)


INTEGRATION = Ece4As4Integration()
