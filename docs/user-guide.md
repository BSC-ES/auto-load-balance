# User Guide

## Install AutoLB

On the host where you will run AutoLB, use Git and Python 3.10 or later:

```bash
git clone --recurse-submodules https://github.com/BSC-ES/auto-load-balance.git
cd auto-load-balance
python -m venv .venv
source .venv/bin/activate
python -m pip install ./deps/lucia-lite .
```

AutoLB is not published on PyPI or conda-forge. Keep the environment active
for AutoLB commands. A runner may use a separate environment for the model.

(quickstart-without-hpc)=
## Quickstart

[Install AutoLB](#install-autolb), then [run the Toy Model](toy-model.md#run-locally).
It exercises the complete workflow with synthetic timings and no HPC access.
To inspect the optimizer without running simulations, use the sample CSV below.

### Analyze a sample CSV

From the AutoLB checkout, run on the bundled synthetic measurements:

```bash
autolb run --case balancer --config docs/quickstart-balancer.yml --dataset docs/quickstart-measurements.csv --output-dir quickstart-output
```

In `quickstart-output/analysis.yml`, the example's `best_measured` entry is
scalability member 2 (82 `comp1` ranks, 331 `comp2` ranks, 13.0 SYPD and 1,216.615
CHSY). `candidates` lists proposals, not measured results. This command neither
modifies the CSV nor submits jobs.

## Choose an execution mode

| Starting point | Case | What submits jobs? |
| --- | --- | --- |
| Synthetic validation without a compiled model | [`toy-model`](toy-model.md) | AutoLB locally or through Slurm |
| Compiled EC-Earth 4 project with ScriptEngine and Slurm | [`ece4-scriptengine`](#ec-earth-4-with-scriptengine) | AutoLB through ScriptEngine |
| Working EC-Earth 4 experiment with Autosubmit 4 | [`ece4-as4`](#ec-earth-with-autosubmit) | Autosubmit |
| Working EC-Earth 3 experiment with Autosubmit 3 | [`ece3-as3`](#ec-earth-with-autosubmit) | Autosubmit |
| Existing performance CSV | [`balancer`](#standalone-balancer) | Nothing |

These are the integrations shipped today. A new component list does not make
a different model runnable; see [Add an integration](developer-guide.md#add-an-integration).
A study tests up to `scalability.members + balancing.iterations × balancing.members`
layouts; the number of scheduler jobs depends on the integration and chunking.

(direct-scriptengine)=
## EC-Earth 4 with ScriptEngine

Start with a compiled EC-Earth 4 project and a working ScriptEngine platform.
For remote runs, you also need SSH access and Slurm submission permissions.
Create an isolated study:

```bash
autolb init ./my-study --case ece4-scriptengine
```

Edit `my-study/conf/autolb.yml`: replace the site placeholders, point to the
remote platform and experiment YAML, and verify the components, threads,
node capacity and Slurm settings against the actual experiment. See
[Configuration](configuration.md#direct-scriptengine-settings).

```bash
autolb run --workspace ./my-study --case ece4-scriptengine --initialize
autolb run --workspace ./my-study --case ece4-scriptengine
```

`--initialize` prepares the state and graph without submitting simulations.
Review them before running the second command. For a first integration check,
use `--stop-after SIM_SCALABILITY_1`. For status, add `--status` to the same
command. Resume with the same workspace and unchanged inputs; use a new state
for changed inputs. See [Reference](reference.md#direct-workflow-options).

### Run locally

For a project with a local ScriptEngine platform, omit SSH and Slurm settings
and use absolute project and environment paths. The workflow commands are
unchanged. If completion cannot be confirmed after an interruption, inspect
the local task log and receipt before retrying. For synthetic studies, use the separate [Toy Model case](toy-model.md#run-locally).

(autosubmit)=
## EC-Earth with Autosubmit

Start with a **copy of a working experiment**. AS4 needs its baseline
`SYNCHRONIZE`, `CONFIG_SETUP` and `REMOTE_SETUP` jobs. AS3 needs one experiment
member (`fc00`) and its local setup must have generated `ece-esm.sh`. The
site's Autosubmit jobs must be able to access the AutoLB files and environment.

Run `autolb init ./my-study --case ece4-as4`, then edit the profile to match
that experiment. For AS3, use `ece3-as3` throughout and set `fixed_processes`
to match the runtime's auxiliary ranks. Preview the generated graph:

```bash
autolb generate --workspace ./my-study --case ece4-as4 --experiment-root /path/to/experiment
```

Inspect the generated job definitions, packing and resource counts. When
satisfied, rerun with `--write` to replace the native job configuration.
Validate the copied experiment with Autosubmit, then submit and monitor it
through Autosubmit. Use the same AutoLB workspace and active environment.

## Standalone balancer

Use the [sample CSV command](#analyze-a-sample-csv) with your own AutoLB/Lucia
measurement CSV and a profile that describes your components and packing rules. The minimum columns are
`phase`, `iteration`, `member`, `chunk`, `component_name`, `nproc`, `sypd`, and
`chsy`. Each sample must include all balanced components and a `coupled` row.
Fitter requires at least three distinct measured rank counts per component.
See [Configuration](configuration.md#balancing-methods) for alternatives.

## Understanding results

| File | What to look for |
| --- | --- |
| `measurements.csv` | Per-component and coupled measurements, keyed by phase, iteration, member and chunk. |
| `candidates_<N>.yml` | Proposed ranks, node counts and any predictions for balancing round N. |
| `final_report.pdf` / `final_report.yml` | Diagnostic plots and the winning measured layout. |
| `final_load_distribution.yml` | The selected layout's resource groups. |
| `analysis.yml` | Standalone result: best input sample, new proposals and input digest. |

Direct workflows store results beside `state.json`, under `state/`. With
the installed command and default output this is `my-study/out/state/`.
Compare SYPD (higher is faster) and CHSY (lower uses fewer core-hours per
simulated year). Neither a proposed layout nor reporting-only EDP determines
the winner. See [Methodology](methodology.md#objectives-and-metrics).

## Troubleshooting

| Symptom | First check |
| --- | --- |
| SSH or preflight fails | Verify SSH access from the AutoLB host and the remote project, environment and experiment paths. |
| Lucia output is missing | Check the simulation logs and timing traces before retrying post-processing. |
| Monitoring stopped | Inspect the existing state with `--status`. Resume the same study; do not submit a duplicate job manually. |
| EDP is `N/A` | Energy may be unavailable or unattributable. This does not prevent selection using SYPD and CHSY. |
