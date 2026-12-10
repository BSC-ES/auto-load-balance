# Reference

Commands and file details for running and inspecting AutoLB are listed here. See the [running guides](user-guide.md#choose-an-execution-mode) for procedures.

## Commands

| Command | Purpose |
| --- | --- |
| `autolb init ./study --case ece4-scriptengine` | Create the study and its configuration without running jobs. |
| `autolb run --workspace ./study --case ece4-scriptengine` | Start or resume a direct ScriptEngine study. |
| `autolb run --workspace ./toy-study --case toy-model` | Start or resume a standalone synthetic study. |
| `autolb run --workspace ./study --case balancer --dataset measurements.csv` | Analyze a CSV without submitting jobs. |
| `autolb generate --workspace ./study --case ece4-as4 --experiment-root /path/to/experiment` | Preview Autosubmit jobs. Use `ece3-as3` for Autosubmit 3. Add `--write` only when ready to replace the native job file. |

Use `autolb --help` for the public entry points. For a direct workflow, keep
the workspace, configuration and output directory unchanged when resuming.

(direct-scriptengine-options)=
## Direct workflow options

These options apply to `ece4-scriptengine` and `toy-model`.

| Option | Default | Meaning |
| --- | ---: | --- |
| `--initialize` | — | Create local state, scalability packings, and graph; no model submission. |
| `--status` | — | Print persisted job states without remote access; compatibility is checked when initializing/resuming. |
| `--graph` | — | Render/update the graph from state and print its paths. |
| `--retry-failed` | — | Requeue recorded failed workflow jobs; simulation retries use a new isolated runtime. |
| `--stop-after <JOB_ID>` | — | Return after the named job completes; useful for a first `SIM_SCALABILITY_1` integration run. |
| `--poll-interval-seconds <N>` | `30.0` | Slurm polling interval in seconds; must be positive. |
| `--submission-timeout-seconds <N>` | `300.0` | Maximum time for a remote submission command; must be positive. |
| `--run-timeout-seconds <N>` | `86400.0` | Monitoring timeout for a submitted simulation; leaves it active for resume, never cancels it. Must be positive. |
| `--lucia-script <PATH>` | `deps/lucia-lite/lucia_lite_v2.py` | Local Lucia Lite script. |
| `--lucia-average A B C` | `30 30 128` | Lucia Lite averaging controls: ignored initial coupling steps, ignored final coupling steps, and detailed steps printed. All values must be non-negative integers. |

Common job IDs are `SIM_SCALABILITY_1`, `POST_LUCIA_SCALABILITY_1`, `LOAD_BALANCE_1`, `SIM_BALANCING_1_1`, `POST_LUCIA_BALANCING_1_1`, and `FINAL_REPORT`.


## Workflow size

AutoLB creates:

```text
S = scalability.members
B = balancing.members
I = balancing.iterations

model layouts = S + B × I
Lucia post-processing jobs = one per model layout
load-balance jobs = I
final-report jobs = 1
```

The copied EC-Earth schedule controls chunks/legs within a layout. For direct ScriptEngine, ready simulations can be submitted concurrently; for Autosubmit, scheduling follows the generated graph and Autosubmit configuration.

## Resource and packing rules

### EC-Earth 4

```text
OIFS cores = OIFS MPI ranks × OIFS OpenMP threads
other component cores = MPI ranks
allocated cores = nodes × cores_per_node
```

A valid packing accounts for every allocated core as a component core or `idle_cores`. It also requires at least one rank of each balanced component on every selected node. `groups` in an EC-Earth 4 packing are ScriptEngine taskset group descriptions, not a list of independent runs.

### EC-Earth 3

The raw-MPI adapter requests whole nodes. `fixed_processes` are added to balanced OIFS/NEMO ranks when checking capacity. There are no ScriptEngine taskset groups.

## Terms

| Term | Definition |
| --- | --- |
| **AutoLB member** | A numbered AutoLB layout within a phase/iteration. |
| **balancing iteration** | One model-fit, candidate-selection, and real-validation cycle. |
| **CHSY** | Core-hours per simulated year; lower is preferred by the ETS term. |
| **coupled row** | Lucia Lite summary row for the concurrently coupled model; used for final selection. |
| **ETS** | Energy-to-solution weight. In current AutoLB it weights inverse CHSY. |
| **layout** | A complete rank, node, and packing choice for an AutoLB simulation. |
| **MPI rank / process** | One MPI process, counted as `nproc`. |
| **packing** | Resource description containing nodes, ranks, cores, fixed resources, and taskset groups where relevant. |
| **SYPD** | Simulated years per day; higher is preferred by the TTS term. |
| **TTS** | Time-to-solution weight. In current AutoLB it weights coupled SYPD. |

## Provenance and reproducibility

For reproducibility, retain:

1. the profile YAML used for the run;
2. `measurements.csv` and its Lucia Lite raw artifacts where available;
3. `packings/` and `final_load_distribution.yml`;
4. `candidates_<N>.yml`, `lb_audit_<N>.yml`, and `prediction_validation_<N>.yml`;
5. `final_report.yml` and final diagnostics.

The standalone balancer writes a SHA-256 digest of the input CSV. The direct ScriptEngine state records a digest of the AutoLB profile and authoritative experiment YAML and refuses a resume when they differ. Autosubmit generators preserve the copied experiment's non-AutoLB SIM attributes while recording the AutoLB-generated graph and packing artifacts.

For detailed schemas and field meanings, see [Understanding results](user-guide.md#understanding-results).
