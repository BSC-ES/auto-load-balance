# Reference

Commands and file details for running and inspecting AutoLB are listed here. See the [running guides](user-guide.md#choose-an-execution-mode) for procedures.

## Primary commands

### Inspect integrations

```bash
python -m src.cli.list_integrations
python -m src.cli.list_integrations --json
```

The discovered modules and their combined workflow/model assumptions are described in [Adding an integration](developer-guide.md#add-an-integration).

### Autosubmit 4 graph generator

```bash
python scripts/generate_autosubmit_workflow.py \
  [--experiment-root <EXPERIMENT_ROOT>] \
  [--config <PROFILE>] \
  [--output-dir <OUTPUT_DIR>] \
  [--write]
```

- Defaults: experiment root is the parent of the repository; profile is `config/ecearth4-as4.yml`; output is `auto_lb_workflow/out/autosubmit/` beneath the experiment root.
- Without `--write`, it writes the generated artifacts to the output directory but does not replace `conf/jobs_<EXPID>.yml`.
- `--write` atomically replaces that Autosubmit job file.

The former `create_lb_jobs_mn5.py` and `create_scalability_jobs_mn5.py` aliases were removed. Use the generator command above.

### Autosubmit 3 graph generator

```bash
python scripts/generate_autosubmit3_workflow.py \
  [--experiment-root <EXPERIMENT_ROOT>] \
  [--config <PROFILE>] \
  [--write]
```

- Defaults: experiment root is the parent of the repository; profile is `config/ecearth3-as3.yml`.
- Without `--write`, the generated job configuration is printed. Templates and packings are still generated below `out/as3/`.
- `--write` writes `conf/jobs_<EXPID>.conf`.

### Direct ScriptEngine workflow

```bash
python -m src.cli.run_ece4_scriptengine \
  --case ece4-scriptengine \
  [--rootdir <AUTO_LB_ROOT>] \
  [--config <PROFILE>] \
  [--state <STATE.json>] \
  [--initialize | --status | --graph | --retry-failed] \
  [--stop-after <JOB_ID>]
```

Without an action flag, the command starts or resumes the workflow. Use the same `--config` and `--state` on every invocation when using non-default paths.

### Standalone balancer

```bash
python -m src.cli.run_balancer \
  --case balancer \
  --config <EC_EARTH4_PACKING_PROFILE> \
  --dataset <measurements.csv> \
  --output-dir <OUTPUT_DIR>
```

It writes `<OUTPUT_DIR>/analysis.yml` and never submits work.

## Direct ScriptEngine options

| Option | Default | Meaning |
| --- | ---: | --- |
| `--initialize` | — | Create local state, scalability packings, and graph; no model submission. |
| `--status` | — | Print persisted job states without remote access; compatibility is checked when initializing/resuming. |
| `--graph` | — | Render/update the graph from state and print its paths. |
| `--retry-failed` | — | Requeue recorded failed workflow jobs; simulation retries use a new isolated runtime. |
| `--stop-after <JOB_ID>` | — | Return after the named job completes; useful for a first `SIM_SCALABILITY_1` integration run. |
| `--poll-interval-seconds <N>` | `30.0` | Slurm polling interval in seconds; must be positive. |
| `--submission-timeout-seconds <N>` | `300.0` | Maximum time for a ScriptEngine submission command; must be positive. |
| `--run-timeout-seconds <N>` | `86400.0` | Monitoring timeout for a submitted simulation; leaves it active for resume, never cancels it. Must be positive. |
| `--lucia-script <PATH>` | `deps/lucia-lite/lucia_lite_v2.py` | Local Lucia Lite script. |
| `--lucia-average A B C` | `30 30 128` | Lucia Lite averaging controls: ignored initial coupling steps, ignored final coupling steps, and detailed steps printed. All values must be non-negative integers. |

Common job IDs are `SIM_SCALABILITY_1`, `POST_LUCIA_SCALABILITY_1`, `LOAD_BALANCE_1`, `SIM_BALANCING_1_1`, `POST_LUCIA_BALANCING_1_1`, and `FINAL_REPORT`.

## Workflow-internal commands

Generated jobs and the direct workflow use the following commands. Run them manually for diagnosis or post-processing.

| Command | Role |
| --- | --- |
| `python -m src.cli.collect_metrics_autosubmit` | Validate a Lucia table and upsert it into `measurements.csv`. Optional `--slurm-job-id`, `--slurm-host`, and `--slurm-user` collect coupled EDP from Slurm; failure records `N/A` without failing the workflow. |
| `python -m src.cli.run_load_balancer_autosubmit` | Fit models, generate/pack balancing candidates for one Autosubmit iteration, update pending job processor counts, and write candidates/audit artifacts. |
| `python -m src.cli.validate_predictions_autosubmit` | Compare a `candidates_<N>.yml` file with measured rows and write prediction validation YAML. |
| `python -m src.cli.final_report_autosubmit` | Select the final measured layout and write report, distribution, diagnostics, and validation summaries. |
| `python -m src.cli.recover_failed_autosubmit3_candidate` | Advanced EC-Earth 3-only replacement of one failed balancing layout. |

Use `--help` on any command to see the parser-supported arguments in the installed checkout.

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
