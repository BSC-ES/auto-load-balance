# Developer Guide

The CLI selects an integration; the shared optimizer proposes rank layouts;
the execution adapter runs or materializes them; Lucia Lite measurements feed
validation and the measured recommendation. Start with the shared services
below, then use the integration contract for a new model or execution mode.

```{toctree}
:maxdepth: 1

integrations
```

## Runtime dependencies

AutoLB retains NumPy, SciPy, PyYAML and Pydantic v2. Performance diagnostics use
Matplotlib. Lucia Lite additionally uses pandas, xarray and a NetCDF reader:
SciPy can read its NetCDF3 fixtures; NetCDF4/HDF5 input needs a compatible
backend such as `netCDF4` or `h5netcdf`.

Use a prepared Python environment on the orchestration host. Autosubmit's
optional `env.modules` can augment that environment with site-specific modules;
it is empty by default. The shell loader itself needs Python and PyYAML.
ESMValTool and NCO are not AutoLB requirements. The Lucia submodule's historical
Conda export is not a minimal or portable AutoLB dependency list.

ScriptEngine, its task plugins, Slurm and the compiled model remain remote
prerequisites. OpenSSH handles remote execution and transfers. EAR's `eacct` is
optional for energy reporting. Autosubmit remains required only by its own
execution modes. [Installation and workspaces](installation.md) documents wheel
and conda builds, bundled resources and isolated installed-package tests.

The dependency graph uses only the Python standard library, with deterministic
layered layout, escaped XML, text/colour status indicators and atomic SVG output.
DOT is retained as an interchange file; Graphviz is not required or invoked.
The isolated runtime compatibility patch uses ScriptEngine's Python and stdin,
not `xxd`; it refuses to write through an external scriptlib directory.

## Shared services

| Module | Responsibility |
| --- | --- |
| `src/config/config_manager.py` | Case-aware typed resolution, work summaries and resolved/provenance snapshots. |
| `src/config/defaults.py` | Shared study controls and mode-policy defaults; no hardware/scientific/site inference. |
| `src/balancers/function_fit.py` | Existing fits, scores, rank search and packing policy. |
| `src/balancers/min_max.py` | Fit-free two-component coupling-wait transfers with step halving. |
| `src/balancers/pipeline.py` | Fit/filter/refit, explicit backend dispatch, candidate records and fit diagnostics. |
| `src/metrics/validation.py` | Finite metrics, canonical names, integer resource accounting, duplicates and sample completeness. |
| `src/metrics/dataset.py` | Shared metric fields/aliases and locked, idempotent CSV accumulation. |
| `src/plotters/function_fit.py` | Performance diagnostics, with Matplotlib loaded on demand. |
| `src/scriptengine/graph.py` | Standard-library workflow graph renderer. |

Current CLI module paths and arguments remain unchanged. Existing explicit
helper imports from the Autosubmit-named CLI are forwarded to the shared core;
new code and test patches should target the shared modules directly.
The historical `min_max` rule is restored as a simple shared proposal function,
not the obsolete mutable orchestrator class. Other unsupported legacy
balancer/orchestrator classes and experimental fitting scripts are retired. They had no callers in maintained execution modes.

Keep candidate generation separate from measured selection. Changes to fitting,
scoring or packing must not make an unmeasured candidate eligible for the final
recommendation. See [Methodology](methodology.md) for mode-specific policies.

One analysis owns its packing/bounds memoization scope. Keys include the
resource configuration; successes and infeasibility are reused without leaking
between analyses. The resulting bounds and candidate predictions are reused in
output metadata. Measurements are read and validated once for each analysis.

Configuration consumers must use `ConfigManager.load_config(path, case=...)`.
Shipped profiles expose `tts: 0.5` and `ets: auto`; omitted objective values
resolve to the same 50/50 weights in every mode. Partial balancing overrides
retain other defaults; explicit resource maps/lists
are not expanded with physical presets. Shell thread extraction uses the same
loader. The environment bootstrap shares its empty default through a
standard-library-only module, so optional site modules do not require Pydantic
before loading. See [Configuration](configuration.md#optional-overrides).

## Direct workflow monitoring

One orchestrator loop owns state transitions and batches Slurm queries. Only
local Lucia processing uses worker threads. A process lock prevents two workers
from owning the same state path. Submission preparation is sequential, while
submitted allocations can overlap under the existing member-derived limit.

A queue disappearance is not success: exact allocation accounting and expected
artifacts are required. Query failures preserve active allocations for later
polling; monitoring timeouts do not cancel or mark them retryable. A lost
submission reply stays `submitting` until receipt/Slurm reconciliation succeeds.
Interrupted local tasks are replayed through the idempotent processing pipeline.
Status and graph inspection read local snapshots without SSH. Resume still
checks scientific/profile input compatibility.

## Build the documentation

From the repository root, install the same dependencies as Read the Docs and
build HTML with warnings treated as errors:

```bash
python -m pip install -r docs/requirements.txt
sphinx-build -b html -W docs /tmp/autolb-docs
```

Open `/tmp/autolb-docs/index.html`. Keep examples in the User Guide, parameter
definitions in Configuration, and scientific assumptions in Methodology.

## Validation

From the repository root, in the prepared development environment:

```bash
python -m pytest -q tests
python scripts/validate_standalone_balancer.py --output-dir <VALIDATION_DIR>
git diff --check
```

Tests cover all four integrations, existing CLI behavior, scientific accounting,
SVG rendering without site packages, memoization, polling/recovery and a complete
fake ScriptEngine workflow. The standalone study independently checks packing
and fitted-model objectives. Neither gate submits HPC work; live scheduler and
model integration still require separately authorized validation.
