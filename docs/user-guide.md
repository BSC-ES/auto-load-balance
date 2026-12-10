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
for AutoLB commands. ScriptEngine and the model run in a separate HPC environment.

(quickstart-without-hpc)=
## Quickstart

[Install AutoLB](#install-autolb), then choose a starting point:

- **Analyze a sample CSV** to see how AutoLB ranks existing measurements. No model or HPC access is needed.
- **Run the full workflow with the [Toy Model](toy-model.md)** to test new layouts with synthetic timings, either locally or with Slurm.
- **[Choose an execution mode](#choose-an-execution-mode)** if you already have an EC-Earth experiment or performance measurements.

### Analyze a sample CSV

From the AutoLB checkout, run on the bundled synthetic measurements:

```bash
autolb run --case balancer --config config/ecearth4-as4.yml --dataset docs/quickstart-measurements.csv --output-dir quickstart-output
```

In `quickstart-output/analysis.yml`, the example's `best_measured` entry is
scalability member 2 (82 OpenIFS ranks, 331 NEMO ranks, 13.0 SYPD and 1,216.615
CHSY). `candidates` lists proposals, not measured results. This command neither
modifies the CSV nor submits jobs.

## Choose an execution mode

| Starting point | Case | What submits jobs? |
| --- | --- | --- |
| Synthetic validation without a compiled model | [`toy-model`](toy-model.md) | AutoLB locally or through Slurm |
| Compiled EC-Earth 4 project with ScriptEngine and Slurm | [`ece4-scriptengine`](#direct-scriptengine) | AutoLB through ScriptEngine |
| Working EC-Earth 4 experiment with Autosubmit 4 | [`ece4-as4`](#autosubmit) | Autosubmit |
| Working EC-Earth 3 experiment with Autosubmit 3 | [`ece3-as3`](#autosubmit) | Autosubmit |
| Existing performance CSV | [`balancer`](#standalone-balancer) | Nothing |

A full study tests up to `scalability.members + balancing.iterations × balancing.members`
layouts. Model chunks can make this different from the number of scheduler jobs.

## Direct ScriptEngine

You need SSH access, a compiled EC-Earth 4 project, a remote environment with
ScriptEngine, and permission to submit Slurm jobs. Create an isolated study:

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
for changed inputs. See [Reference](reference.md#direct-scriptengine-options).

### Run locally

For a project with a local ScriptEngine platform, omit SSH and Slurm settings
and use absolute project and environment paths. The workflow commands are
unchanged. If completion cannot be confirmed after an interruption, inspect
the local task log and receipt before retrying. For synthetic studies, use the separate [Toy Model case](toy-model.md#run-locally).

## Autosubmit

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
measurement CSV and an EC-Earth 4 packing profile. The minimum columns are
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

Direct ScriptEngine stores results beside `state.json`, under `state/`. With
the installed command and default output this is `my-study/out/state/`.
Compare SYPD (higher is faster) and CHSY (lower uses fewer core-hours per
simulated year). Neither a proposed layout nor reporting-only EDP determines
the winner. See [Methodology](methodology.md#objectives-and-metrics).

## Troubleshooting

| Symptom | First check |
| --- | --- |
| SSH or preflight fails | Verify SSH access from the AutoLB host and the remote project, environment and experiment paths. |
| Lucia output is missing | Check the simulation logs and coupling traces before retrying post-processing. |
| Monitoring stopped | Inspect the existing state with `--status`. Resume the same study; do not submit a duplicate job manually. |
| EDP is `N/A` | Energy may be unavailable or unattributable. This does not prevent selection using SYPD and CHSY. |
