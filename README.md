# AutoLB

**AutoLB** automatically finds and validates process allocations for concurrently coupled EC-Earth components. It uses measured performance data—not only model predictions—to recommend a load distribution.

The supported integrations are **EC-Earth 4 + auto-ecearth4 + Autosubmit 4** and **EC-Earth 3 + auto-ecearth3 + Autosubmit 3** on MareNostrum 5.

## What it does

1. Runs a scalability set using valid MN5 process layouts.
2. Extracts SYPD, CHSY, and coupling cost with [Lucia Lite](https://earth.bsc.es/gitlab/ces/hpc-for-es-team/lucia-alternative).
3. Fits component performance models and proposes load distributions.
4. Runs balancing simulations to validate those proposals.
5. Repeats the optimisation for the configured number of iterations.
6. Selects the best **measured** coupled configuration and produces diagnostics.

Only components listed under `components.balanced` in `config/ecearth4-as4.yml` or `config/ecearth3-as3.yml` are optimised. AutoLB accounts for OpenIFS threads, fixed auxiliary ranks, reserved cores, and node boundaries when generating layouts.

## Quick start: Autosubmit 4 test

> **Reference experiment: `abdi`**
>
> `abdi` is the working Autosubmit 4 / auto-ecearth4 MN5 example to copy. It is a test template, not a production experiment.

On the Autosubmit host, create a test experiment by copying `abdi`:

```bash
module load autosubmit/4.1.16-conda
autosubmit expid --copy abdi --HPC marenostrum5 --description "AutoLB EC-Earth 4 test"
# Save the returned experiment ID as EXPID.
```

Clone AutoLB into that experiment and initialise its dependencies:

```bash
cd /esarchive/autosubmit/$EXPID
git clone --recurse-submodules --branch dev/auto-ecearth4-integration https://earth.bsc.es/gitlab/ces/hpc-for-es-team/auto_lb_workflow.git
cd auto_lb_workflow
```

Adapt `config/ecearth4-as4.yml` or `config/ecearth3-as3.yml` to the copied EC-Earth configuration, then generate and inspect the AutoLB graph:

```bash
python scripts/generate_autosubmit_workflow.py --write
autosubmit inspect -f $EXPID
```

Run it:

```bash
autosubmit run $EXPID
```

Autosubmit executes the graph autonomously. Monitor it with `autosubmit monitor $EXPID` or the Autosubmit GUI.

## Case selection

Execution semantics are selected explicitly at the CLI, not inferred from YAML:

```bash
--case ece3-as3       # raw MPI ranks, Autosubmit 3
--case ece4-as4       # ScriptEngine packing, Autosubmit 4
--case ece4-scriptengine  # reserved; not implemented yet
--case balancer       # reserved; not implemented yet
```

The first two cases resolve `config/ecearth3-as3.yml` and `config/ecearth4-as4.yml`, respectively.

## Configuration

`config/ecearth4-as4.yml` or `config/ecearth3-as3.yml` is the authoritative AutoLB configuration. At minimum, review:

```yaml
components:
  balanced: [oifs, nemo]
  unbalanced: [rnfm, xios]

configuration:
  oifs:
    omp_num_threads: 4

platform:
  cores_per_node: 112

packing_rules:
  layout: heterogeneous
  per_node: {xios: 1, idle: 1}
  once: {rnfm: 1}

scalability:
  members: 5
  min_nodes: 4
  max_nodes: 20

balancing:
  members: 3
  iterations: 2
  method: function_fit
  tts: 0.75
  ets: auto
```

`tts` weights time-to-solution and `ets` weights energy-to-solution (`ets = 1 - tts` when set to `auto`). `optimizer_samples` controls internal candidate exploration; it does **not** submit that many simulations.

The Autosubmit graph generator preserves the copied experiment’s `SYNCHRONIZE`, `CONFIG_SETUP`, and `REMOTE_SETUP` jobs and adds only AutoLB-managed jobs.

## Results

All generated results are under `out/`:

| Path | Contents |
| --- | --- |
| `measurements.csv` | Unified Lucia Lite measurements for every simulation and component. |
| `candidates_<N>.yml` | Predicted allocations proposed at balancing iteration `N`. |
| `lb_audit_<N>.yml` | Fit parameters, outlier decisions, candidates, and predicted coupled metrics. |
| `diagnostics_<N>.png` / `.svg` | Scalability, fitting, Pareto, allocation, and workflow diagnostics. |
| `final_report.yml` | Best measured configuration and final report provenance. |

The final report also creates the last `diagnostics_<N>` image. It includes all real scalability and balancing observations; each workflow box reports MPI ranks, SYPD, CHSY, coupling cost, and objective score. The selected allocation is marked **WINNER**.

## Metrics

Lucia Lite is the source of performance accounting. Each post-processing job analyses the simulation timelines and appends component and coupled rows to `out/measurements.csv`.

The current Autosubmit 4 invocation uses:

```text
average 30 30 128
```

That is, it excludes 30 coupling steps at the beginning and end of each chunk and prints 128 individual steps. See `scripts/post_lucia_as4.sh` to change this policy deliberately.

## Execution modes

| Mode | Status | Notes |
| --- | --- | --- |
| Autosubmit 4 + auto-ecearth4 | Implemented | MN5 integration; the supported production path. |
| Autosubmit 3 + auto-ecearth3 | Placeholder | EC-Earth 3 orchestration integration. |
| ScriptEngine | Placeholder | Direct EC-Earth 4 orchestration without Autosubmit. |
| Balancer standalone | Placeholder | Optimise an existing metrics CSV without orchestration. |

All modes will share the same optimisation and metric-processing core.

## Development

Run the test suite from the repository root in an environment that provides the configured Python dependencies:

```bash
pytest -q
```

Do not modify auto-ecearth4, EC-Earth sources, ScriptEngine installations, or compiled model binaries from this repository. Implement orchestration changes through AutoLB configuration, templates, and source code.

## Project layout

```text
config/        Case-specific authoritative workflow configurations
scripts/     Autosubmit graph generation and job entrypoints
src/         Shared configuration, packing, metrics, and optimisation code
deps/        Versioned external dependencies, including lucia-lite
tests/       Unit and integration-oriented tests
out/         Generated measurements, audits, candidates, reports, and figures
```

## License

See [LICENSE.txt](LICENSE.txt).
