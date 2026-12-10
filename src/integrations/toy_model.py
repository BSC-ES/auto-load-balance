"""Reference integration for virtual two-component timings."""
from .contract import IntegrationInfo
from .reference_common import collect_result, delegated_result, packed_from_layout, require_config


class ToyModelIntegration:
    info = IntegrationInfo(
        id="toy-model",
        label="Standalone AutoLB Toy Model",
        workflow_model="AutoLB direct local or Slurm orchestration of synthetic simulations",
        config_name="toy-model.yml",
        legacy_adapter="toy-model",
        capabilities=("local", "slurm", "durable-state", "synthetic-metrics"),
        assumptions=("Model source and Python dependencies are available on the execution host",),
        unsupported=("Physical performance or energy benchmarking",),
        dependencies=("autolb-toy-model", "deps/lucia-lite"),
        validation=("tests/test_toy_model.py",),
    )

    def validate(self, context):
        config = require_config(context)
        if config.toy_model is None or config.packing_rules is None:
            raise ValueError("toy-model requires toy_model and packing_rules")

    def pack(self, context, allocation):
        from ..packing import build_packing

        config = require_config(context)
        layout = build_packing(config, allocation.nodes, dict(allocation.ranks))
        return packed_from_layout(layout, config, {"adapter": "toy-model", "groups": layout.groups})

    def run(self, context, request):
        return delegated_result(request, "autolb run --case toy-model")

    def collect(self, context, result):
        return collect_result(context, result)


INTEGRATION = ToyModelIntegration()
