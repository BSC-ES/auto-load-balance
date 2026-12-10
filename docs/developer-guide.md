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

If you already have measurements, start with the
[standalone balancer](user-guide.md#standalone-balancer). It needs a packing
profile and a canonical CSV, not a model launcher. For automated execution,
use `src/integrations/toy_model.py` and `src/scriptengine/toy_runner.py` as
references; see the EC-Earth cases for scheduler-specific adapters.

Implement the `validate`, `pack`, `run` and `collect` interface in
`src/integrations/contract.py`. The registry discovers modules that export
`INTEGRATION`, but discovery alone does not wire up end-to-end execution.
For a runnable case, connect the profile, launcher and post-processing to
the appropriate workflow entry point. In particular:

- **Allocation:** validate ranks, threads, node capacity and fixed resources.
  Translate the packed layout into the launcher's input and check the actual
  allocation against the request.
- **Execution:** isolate each run, distinguish submission from completion and
  preserve job IDs or receipts so a retry cannot launch a duplicate.
- **Measurements:** produce a compatible Lucia Lite timing trace or convert
  your timing output to the [measurement CSV](user-guide.md#standalone-balancer).
  Include each balanced component and the coupled result. Measured transfer
  methods also need useful execution time (`exec_time`) or attributed coupling
  cost (`cpl_cost`), depending on the method.

Test resource and metric validation without a scheduler first. Then complete
a small study on the target platform with representative timings and verify
that the report selects a measured layout.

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
