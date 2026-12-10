# Reference

Commands and file details for running and inspecting AutoLB are listed here. See the [running guides](user-guide.md#choose-an-execution-mode) for procedures.

## Commands

| Command | Purpose |
| --- | --- |
| `autolb init ./toy-study --case toy-model` | Create the study and its configuration without running jobs. |
| `autolb run --workspace ./toy-study --case toy-model` | Start or resume a standalone synthetic study. |
| `autolb run --workspace ./study --case balancer --dataset measurements.csv` | Analyze a CSV without submitting jobs. |
| `autolb generate --workspace ./study --case ece4-as4 --experiment-root /path/to/experiment` | Preview Autosubmit jobs. Use `ece3-as3` for Autosubmit 3. Add `--write` only when ready to replace the native job file. |

Use `autolb --help` for the public entry points. For a direct workflow, keep
the workspace, configuration and output directory unchanged when resuming.

(direct-scriptengine-options)=
## Direct workflow options

These options apply to `toy-model` and `ece4-scriptengine`.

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

For a complete study with no early stop:

```text
S = scalability.members
B = balancing.members
I = balancing.iterations

maximum model layouts = S + B × I
Lucia post-processing jobs = one per model layout
load-balance jobs = I
final-report jobs = 1
```

The model schedule controls chunks within a layout. Direct workflows can run ready simulations concurrently; Autosubmit follows its generated graph and experiment configuration.

## Resource and packing rules

For node-packed layouts, each rank consumes its declared thread count in cores.
The packer accounts for `nodes × cores_per_node` as component cores or idle
cores and requires at least one rank of each balanced component per node.
`groups` describe node classes with the same per-node rank placement, not
independent simulations.

### EC-Earth 4

The launcher translates packing groups into ScriptEngine tasksets. The
thread count comes from the profile (typically more than one for OIFS).

### EC-Earth 3

The raw-MPI adapter requests whole nodes. It checks balanced ranks plus
`fixed_processes` against capacity and does not use taskset groups.

## Terms

| Term | Definition |
| --- | --- |
| **AutoLB member** | A numbered AutoLB layout within a phase/iteration. |
| **balancing iteration** | One round of proposing and evaluating candidate layouts. |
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

The standalone balancer records the input CSV digest. Direct workflows refuse to resume if the profile or tracked model inputs change: experiment YAML for ScriptEngine, model source and curves for the Toy Model. Autosubmit records the generated graph and packings while preserving non-AutoLB attributes from the copied experiment.

For detailed schemas and field meanings, see [Understanding results](user-guide.md#understanding-results).
