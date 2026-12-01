# Auto Load-Balance Workflow (AutoLB)

AutoLB finds practical MPI-rank allocations for concurrently coupled EC-Earth components. It starts from measured model performance, proposes feasible resource layouts, validates them with real simulations, and recommends the best **measured** configuration.

```text
Scalability → Measure → Optimize → Validate → Recommend
```

AutoLB is intended for EC-Earth scientists and HPC practitioners who want to reduce component imbalance while making an explicit time-to-solution / core-hour trade-off.

## What AutoLB does

1. **Measure scalability.** Run the model at several node counts and use Lucia Lite to measure throughput (SYPD) and core-hour cost (CHSY).
2. **Propose and test layouts.** Fitter uses those measurements to predict performance and select feasible candidates for the first balancing round.
3. **Refine and recommend.** By default, direct ScriptEngine uses measured useful times in later rounds to transfer cores from the faster component to the slower one without changing the node count or making new predictions. The final recommendation uses only measured results, weighted by the configured TTS/ETS preference.

Autosubmit runs Fitter's global search in each balancing round by default. To do the same with direct ScriptEngine, set `balancing.refinement: fit`.

## Coupling-aware performance prediction

`function_fit` now uses `balancing.prediction_model: coupling_aware` by default,
shared by Autosubmit 3/4, direct ScriptEngine, and standalone analysis. Component
**useful-work** rates remain Amdahl+contention fits; they are not coupled model
throughput. The old `min(component SYPD)` prediction assumed ideal overlap and
missed recurring coupling delays. Summing independently fitted useful CHSY also
omitted the cores charged while components wait.

The new prediction has three steps:

1. From **previous measurements only**, estimate each component's historical
   minimum of `waiting_time + interpo_time + sending_time`, normalized to seconds
   per simulated day. Infer the monitored interval from component useful
   `exec_time × SYPD × 365 / 86400`, not from the nominal job duration. Excluded
   fit outliers do not calibrate these floors.
2. Convert predicted useful SYPD into useful seconds per simulated day, then
   predict elapsed time as the **maximum of useful time plus that component's
   overhead floor**. Do not sum component delays or add all historical waiting:
   observed waiting also includes imbalance, already represented by the maximum.
3. Derive coupled SYPD and CHSY from that **same elapsed interval**:

   ```text
   useful_i = 86400 / (365 × useful_SYPD_i)
   elapsed  = max_i(useful_i + overhead_floor_i)
   SYPD     = 86400 / (365 × elapsed)
   CHSY     = sum_i(MPI_ranks_i × threads_i) × 24 / SYPD
   ```

CHSY covers **balanced component cores only**, matching the current Lucia CSV;
auxiliary, reserved-idle and full allocation costs are not silently substituted.
Predicted `cpl_cost` is the core-time-weighted non-useful fraction of this same
interval, including imbalance. It is neither network bandwidth nor energy.
Component CHSY is derived from useful speed and cores. Exponential CHSY fits
remain available for residual/outlier checks, but do not determine the new cost
prediction. Scoring, candidate files, the random-search cloud and diagnostic
plots all call the same coupled predictor.

With `balance_weight: 0`, useful-rate equality no longer has priority over the
coupled TTS/ETS objective. The useful-rate ratio and target flag remain diagnostics
and can still guide local-transfer proposal generation. An explicit positive
`balance_weight` remains an opt-in preference. Final recommendations still come
**only from measured coupled results**, including the scalability incumbent.
`min_max` remains fit-free and does not acquire performance predictions.

Candidate records retain the model, normalized floors, calibration sample IDs,
support counts and core scope. CSVs lacking complete timing use an explicitly
**uncalibrated zero-overhead limit** (not a measured zero coupling cost); CHSY is
still consistent with predicted elapsed time. For historical reproduction only,
`prediction_model: ideal_bottleneck` restores the previous minimum-rate,
independent-CHSY and useful-balance-priority behavior.

These floors are empirical lower-envelope estimates, not identified physical
communication constants. They can retain synchronization/imbalance or
allocation-dependent I/O effects. Linear duration normalization does not establish
transferability across schedules, coupling frequencies, model configurations or
platforms. The model form was motivated by retrospective HPC2020 analysis;
accounting consistency and retrospective error improvements are **not independent
predictive validation**. Freeze the model and compare saved predictions with new
coupled runs before claiming better optimization. Missing energy remains N/A.

## Supported ways to run it

| Your situation | AutoLB case | Guide |
| --- | --- | --- |
| EC-Earth 4 managed by Autosubmit 4 | `ece4-as4` | [EC-Earth 4 + Autosubmit 4](docs/running/ece4-as4.md) |
| EC-Earth 3 managed by Autosubmit 3 | `ece3-as3` | [EC-Earth 3 + Autosubmit 3](docs/running/ece3-as3.md) |
| A compiled EC-Earth 4 project launched directly with ScriptEngine | `ece4-scriptengine` | [EC-Earth 4 + ScriptEngine](docs/running/ece4-scriptengine.md) |
| Existing AutoLB/Lucia measurement data, without new simulations | `balancer` | [Standalone balancer](docs/running/balancer.md) |

The shipped profiles target OIFS and NEMO on MareNostrum 5-style CPU nodes. Keep resource and site inputs explicit. Every profile exposes the objective weights, `tts: 0.5` and `ets: auto` (50/50), matching code defaults in every mode. Other balancing, environment and study-control settings use code defaults unless overridden. AutoLB saves the resolved configuration and provenance with the results. Review the [defaults and overrides](docs/configuration.md#optional-overrides) before submitting work.

## Installable application

An installable `0.2.0` version now separates application code from study
workspaces. `autolb init` exports YAML templates offline; users do not need a
source checkout. See [Installation and workspaces](docs/installation.md) for
local wheel/conda builds, all four modes and clean-install validation.
Public PyPI/conda publication is still pending licence approval.

## Source-checkout quick start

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

See [EC-Earth 4 + Autosubmit 4](docs/running/ece4-as4.md).

### EC-Earth 3 + Autosubmit 3

> **Reference experiment: `abfc`**

Copy `abfc`, clone AutoLB, and adapt `config/ecearth3-as3.yml`. Generate the graph and run it:

```bash
python scripts/generate_autosubmit3_workflow.py --experiment-root /esarchive/autosubmit/$EXPID --write
autosubmit run $EXPID
```

See [EC-Earth 3 + Autosubmit 3](docs/running/ece3-as3.md).

### EC-Earth 4 + ScriptEngine-only

Clone `auto_lb_workflow` on an orchestration host, such as a VPS, with direct SSH access to the HPC host. Use a previously compiled EC-Earth project there. Configure `config/ecearth4-scriptengine.yml`. Create the local workflow graph before submitting jobs:

```bash
python -m src.cli.run_ece4_scriptengine --case ece4-scriptengine --initialize
python -m src.cli.run_ece4_scriptengine --case ece4-scriptengine
# For a first integration test, add: --stop-after SIM_SCALABILITY_1
```

The local AutoLB process owns the workflow state; ScriptEngine submits and runs each independent simulation on the configured HPC host. AutoLB derives the run root and start date from the configured ScriptEngine experiment YAML and creates isolated task descendants. Without `--state`, direct state is stored under `scriptengine.output_local` (`.out/` in the shipped profile).

Direct ScriptEngine uses Fitter on scalability measurements for the first balancing round, then refines measured layouts with proportional core transfers at fixed node counts. To fit again in every round, set `balancing.refinement: fit`. See [EC-Earth 4 + ScriptEngine](docs/running/ece4-scriptengine.md#run-the-workflow).

### Balancer standalone

Clone `auto_lb_workflow` on your analysis host. Analyze an existing measurement table without modifying it or submitting work:

```bash
python -m src.cli.run_balancer --case balancer --config config/ecearth4-scriptengine.yml --dataset out/measurements.csv --output-dir out/
```

The analysis records a source checksum, measured component-SYPD balance, and feasible same-resource transfer candidates.

See [Standalone balancer](docs/running/balancer.md).

## Energy-delay product (EDP)

EDP is **reporting-only**; it never selects candidates or the final winner.
For energy $E$ (joules), elapsed time $T$ (seconds), and simulated duration
$Y$ (365-day simulated years), AutoLB reports:

$$ EDP = E T, \qquad EDP_{\mathrm{specific}} = \frac{E}{Y}\frac{T}{Y} = \frac{E T}{Y^2}. $$

The reported unit is **J s / simulated year²**; lower is better. $Y$ comes
from the configured simulation interval, not from job runtime or SYPD.
For several separately accounted chunks, AutoLB uses total energy, total
time and total simulated duration before computing the specific EDP.

On MareNostrum 5, energy comes from **EAR's node-energy accounting database**:

```bash
module load ear/ear
eacct -j JOB_ID -m -c no_file
```

AutoLB reads `ENERGY(J)` and `TIME(s)` from the aggregate `JOB_ID-sb` record.
Energy is already summed over nodes; numbered application steps overlap the
batch record and are **not added**. `TIME(s)` is EAR's average monitored node
runtime. The record includes allocated-node idle/overhead energy, but not
unreported facility/cooling energy or per-component attribution. Use exclusive
nodes for meaningful job comparisons. The site's sensor/estimator configuration
is not user-readable, so this is EAR-accounted energy, not independently
calibrated device measurement. Source, scope, node count, simulated work and raw
query evidence are retained with the measurements.

Missing/invalid EAR records, incomplete node coverage, unknown simulated
duration, or one job spanning multiple Lucia chunks produce **N/A**, not a
Slurm-energy fallback or a core-hour estimate. Existing Slurm-derived records
remain readable and labelled as historical data. CHSY is a resource-cost proxy,
not measured electrical energy. Compare EDP only for equivalent scientific
workloads and accounting boundaries. See [Methodology](docs/methodology.md).

## Documentation

The complete user documentation is in [`docs/`](docs/index.md):

- [Getting started](docs/getting-started.md)
- [Configuration](docs/configuration.md)
- [Running AutoLB](docs/index.md#choose-an-execution-mode)
- [Understanding results](docs/results.md)
- [Methodology](docs/methodology.md)
- [Adding a new integration](docs/integrations.md)
- [Command and terminology reference](docs/reference.md)
- [Development and portability](docs/development.md)

## License

A project-level AutoLB license file is not currently included. The licensing terms must be confirmed before public redistribution or reuse.
