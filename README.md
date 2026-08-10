# Auto Load-Balance Workflow

The Auto Load-Balance Workflow (**AutoLB**) automatically finds and validates **optimal process allocations** for concurrently coupled EC-Earth components. It uses **measured performance data**, not only model predictions, to recommend a load distribution for your experiment.

## What it does

1. Create the workflow structure.
2. Runs a scalability set using valid process layouts.
3. Extracts SYPD, CHSY, and coupling cost with [Lucia Lite](https://gitlab.earth.bsc.es/ces/hpc-for-es-team/lucia-lite).
4. Fits component performance models and proposes load distributions.
5. Runs balancing simulations to validate those proposals.
6. Repeats the optimisation for the configured number of iterations.
7. Selects the best **measured** coupled configuration and produces diagnostics.

## Available integrations

| Integration | Workflow | Status | Case selection |
| --- | --- | --- | --- |
| EC-Earth 4 + Autosubmit 4 (`auto-ecearth4`) | Yes (Autosubmit) | Implemented | `ece4-as4` |
| EC-Earth 3 + Autosubmit 3 (`auto-ecearth3`) | Yes (Autosubmit) | Implemented | `ece3-as3` |
| EC-Earth 4 + ScriptEngine-only | Yes (Auto-LB) | Implemented | `ece4-scriptengine` |
| Balancer standalone | No | Implemented (read-only) | `balancer` |

In `ece4-as4` and `ece3-as3`, Autosubmit manages the workflow.

In `ece4-scriptengine`, Auto-LB manages the workflow through ScriptEngine jobs.

The `balancer` standalone reads an existing measurement table and writes a predicted, read-only balance analysis. It never submits simulations.

## Quick start

### EC-Earth 4 + Autosubmit 4

> **Reference experiment `EXPID`: `abdi`**
>
> `abdi` is a working Autosubmit 4 / auto-ecearth4 MN5 example to copy. It is a test template, not a production experiment.

On the Autosubmit host, create a test experiment by copying your original `EXPID` (e.g., `abdi`):

```bash
module load autosubmit
autosubmit expid --copy abdi --HPC marenostrum5 --description "AutoLB EC-Earth 4 test"
```

Save the returned experiment ID as `EXPID`.

Clone AutoLB into that experiment and initialise its dependencies:

```bash
cd /esarchive/autosubmit/$EXPID
git clone --recurse-submodules https://gitlab.earth.bsc.es/ces/hpc-for-es-team/auto_lb_workflow.git
cd auto_lb_workflow
```

Adapt `config/ecearth4-as4.yml` to the copied EC-Earth configuration, then generate and inspect the AutoLB graph:

```bash
python scripts/generate_autosubmit_workflow.py --write
```

Run it:

```bash
autosubmit run $EXPID
```

Autosubmit executes the graph autonomously. Monitor it with `autosubmit monitor $EXPID` or the Autosubmit GUI.

### EC-Earth 3 + Autosubmit 3

> **Reference experiment: `abfc`**

Copy `abfc`, clone AutoLB, and adapt `config/ecearth3-as3.yml`. Generate the graph and run it:

```bash
python scripts/generate_autosubmit3_workflow.py --experiment-root /esarchive/autosubmit/$EXPID --write
autosubmit run $EXPID
```

### EC-Earth 4 + ScriptEngine-only

Clone `auto_lb_workflow` on your local computer. Use a previously compiled EC-Earth project on the HPC host. Configure `config/ecearth4-scriptengine.yml`. Create the local workflow graph before submitting jobs:

```bash
python -m src.cli.run_ece4_scriptengine --case ece4-scriptengine --initialize
python -m src.cli.run_ece4_scriptengine --case ece4-scriptengine
# For a first integration test, add: --stop-after SIM_SCALABILITY_1
```

The local AutoLB process owns the workflow state; ScriptEngine submits and runs each independent simulation on the configured HPC host. AutoLB derives the run root and start date from the configured ScriptEngine experiment YAML and creates isolated task descendants. Without `--state`, direct state is stored under `scriptengine.output_local` (`.out/` in the shipped profile).

### Balancer standalone

Clone `auto_lb_workflow` on your local computer. Analyze an existing measurement table without modifying it or submitting work:

```bash
python -m src.cli.run_balancer --case balancer --config config/ecearth4-scriptengine.yml --dataset out/measurements.csv --output-dir out/
```

The analysis records a source checksum, measured component-SYPD balance, and feasible same-resource transfer candidates.

## Configuration

`config/*.yml` are the authoritative AutoLB profiles. Use the profile matching `--case`:

- All profiles define the components, platform, scalability, balancing, and environment settings.
- Autosubmit 4 uses `configuration` for OpenIFS threading and `packing_rules` for ScriptEngine placement.
- Autosubmit 3 uses `fixed_processes` and whole-node raw-MPI allocations; it does not use packing settings.
- `tts` weights time-to-solution and `ets` weights energy-to-solution (`ets = 1 - tts` when set to `auto`).
- Balance is `min(component SYPD) / max(component SYPD)`. Candidate proposals first target `balance_target_sypd_ratio`, then use TTS/ETS ordering; the final measured winner uses TTS/ETS because every shipped profile sets `balance_weight: 0.0`.
- Candidate search always spans the full physically packable rank domain, independently of observed component ranks. This is shared by `ece3-as3`, `ece4-as4`, `ece4-scriptengine`, and `balancer`; only each adapter's physical packing envelope differs. `minimum_candidate_rank_distance` prevents remeasuring identical or nearby rank layouts. Predictions never win: final selection ranks only Lucia-measured coupled samples.
- `optimizer_samples` controls internal candidate exploration; it does **not** submit that many simulations.

The Autosubmit graph generators preserve the copied experiment’s `SYNCHRONIZE`, `CONFIG_SETUP`, and `REMOTE_SETUP` jobs. In both Autosubmit 3 and 4, every generated AutoLB `SIM` inherits non-AutoLB properties from the copied experiment’s original `SIM` definition, including queue, wallclock, platform, checks, notifications, directives, and memory settings. AutoLB overrides only the executable file, dependency graph, execution mode, and processor allocation; defaults are added only when the source definition omits them.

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

## License

See [LICENSE.txt](LICENSE.txt).
