# Developer Guide

## Architecture

```text
CLI → configuration → execution adapter → measurements → optimizer → report
```

| Code | Responsibility |
| --- | --- |
| `src/cli/`, `src/config/` | Commands, case selection, validated profiles and provenance. |
| `src/balancers/` | Fitting, candidate search and measured transfers. |
| `src/packing/`, `src/allocation/` | Backend-specific node, rank, thread and core accounting. |
| `src/scriptengine/`, `scripts/` | Shared direct workflow state, scheduler interaction and Autosubmit job generation. |
| `src/scriptengine/toy_runner.py` | Standalone Toy Model runner; reuses direct execution state, Slurm polling and Lucia post-processing without invoking ScriptEngine. |
| `src/metrics/`, `src/plotters/` | Measurement validation, CSV accumulation and reports. |

Use `ConfigManager.load_config(path, case=...)` for consistent defaults and
validation. Keep proposed layouts distinct from measured winners. The direct
workflow reconciles scheduler state and submission receipts before a retry;
missing queue entries do not prove completion. Local post-processing can be
replayed without duplicating measurement rows.

## Add an integration

Start with a reference case in `src/integrations/`. The contract in
`src/integrations/contract.py` defines `validate`, `pack`, `run` and `collect`:
check prerequisites without submitting; account for the full allocation;
return explicit execution state; and emit canonical component and coupled
metrics. The adapter does not pick the winner. Test the packing and metrics
without a scheduler before validating against a representative live workload.

## Test changes

Install AutoLB as in the [User Guide](user-guide.md#install-autolb), then run:

```bash
python -m pip install pytest
python -m pytest -q tests
```

The suite covers packing, metrics, generated jobs, recovery and mocked
ScriptEngine execution without submitting jobs. Run
`python scripts/validate_standalone_balancer.py --output-dir /tmp/autolb-validation`
to reproduce the standalone edge-case checks. See [Methodology](methodology.md)
for the limits of fitted and measured results.

## Internal commands

Use `autolb` for normal operation. The `python -m src.cli.*` entry points are
for development and diagnosis from a source checkout, not user workflows.

```bash
python -m src.cli.list_integrations --json
```

The other internal entry points handle metric collection, candidate generation,
prediction validation, final reports and AS3 candidate recovery.

## Build the documentation

```bash
python -m pip install -r docs/requirements.txt
sphinx-build -b html -W docs /tmp/autolb-docs
```

Open `/tmp/autolb-docs/index.html`. Keep procedures in the User Guide,
parameter definitions in Configuration, and scientific assumptions in Methodology.
