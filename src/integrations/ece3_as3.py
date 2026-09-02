"""Reference integration: Autosubmit 3 + auto-ecearth3 + EC-Earth 3."""
from __future__ import annotations

from .contract import (
    IntegrationContext,
    IntegrationInfo,
    RankAllocation,
    RunRequest,
    RunResult,
)
from .reference_common import collect_result, delegated_result, packed_from_layout, require_config


class Ece3As3Integration:
    info = IntegrationInfo(
        id="ece3-as3",
        label="EC-Earth 3 + Autosubmit 3",
        workflow_model="Autosubmit 3 / auto-ecearth3 coupled to EC-Earth 3",
        config_name="ecearth3-as3.yml",
        legacy_adapter="raw-mpi",
        capabilities=("raw-mpi", "autosubmit3", "measured-metrics"),
        assumptions=(
            "Autosubmit owns a static graph and the EC-Earth 3 runtime exports raw MPI ranks",
            "OIFS and NEMO are balanced; fixed XIOS and RNFM ranks come from the profile",
        ),
        unsupported=(
            "ScriptEngine taskset groups",
            "automatic replacement of a failed candidate",
        ),
        dependencies=("Autosubmit 3", "auto-ecearth3", "Slurm", "deps/lucia-lite"),
        validation=(
            "tests/test_generator_as3.py",
            "tests/test_backend_regressions.py::test_as3_candidate_uses_raw_ranks_and_whole_nodes",
        ),
    )

    def validate(self, context: IntegrationContext) -> None:
        config = require_config(context)
        if config.packing_rules is not None:
            raise ValueError("ece3-as3 uses raw MPI and must not define packing_rules")
        if not config.fixed_processes:
            raise ValueError("ece3-as3 requires fixed_processes for the copied EC-Earth 3 experiment")

    def pack(self, context: IntegrationContext, allocation: RankAllocation):
        config = require_config(context)
        from ..allocation import raw_allocation

        layout = raw_allocation(config, allocation.nodes, dict(allocation.ranks))
        return packed_from_layout(
            layout,
            config,
            {"adapter": "raw-mpi", "packing": "whole-node", "groups": []},
        )

    def run(self, context: IntegrationContext, request: RunRequest) -> RunResult:
        return delegated_result(request, "scripts/generate_autosubmit3_workflow.py -> Autosubmit 3")

    def collect(self, context: IntegrationContext, result: RunResult):
        return collect_result(context, result)


INTEGRATION = Ece3As3Integration()
