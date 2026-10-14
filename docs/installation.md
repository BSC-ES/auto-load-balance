# Installation and workspaces

AutoLB can be installed without cloning its source. The application and bundled
templates are read-only; each study owns its configuration and outputs.

## Release status

The current distribution is **0.2.0**, the locally tested workspace-based version.
It is not yet published on PyPI or conda-forge. AutoLB's project licence must be
approved before public redistribution. Lucia Lite retains its existing
GPL-3.0-or-later licence. Package names and channel publication need maintainer
approval; the commands below do not imply a public release.

Git tag `v0.1.0` identifies Sergi Palomas’ original Master’s-thesis
implementation, formerly tagged `v1.0.0`. Tag `v0.2.0` identifies the current
implementation with installable packages and workspaces.

## Install version 0.2.0

With both built wheels in a local directory:

```bash
python -m venv ~/.venvs/autolb
source ~/.venvs/autolb/bin/activate
python -m pip install --find-links /path/to/wheels 'auto-lb-workflow==0.2.0'
autolb --version
```

Lucia Lite is a normal dependency, not a required checkout/submodule for users.
SSH, rsync for Autosubmit post-processing, Autosubmit/auto-ecearth where used,
and remote ScriptEngine, Slurm and compiled model dependencies remain external.
AutoLB does not install or redistribute EC-Earth binaries.

## Create a study offline

```bash
autolb init
```

With no arguments, `init` uses `ece4-scriptengine` and the user's home directory,
creating `~/conf/autolb.yml` and `~/out/`. Override either default explicitly:

```bash
autolb init ~/studies/my-study
autolb init ~/studies/as-study --case ece4-as4
```

Relative directories resolve from the current directory, not from home.

This exports the case profile into `conf/autolb.yml` and creates `out/`.
It does not contact remote hosts or submit jobs and never overwrites an existing
profile. Review all example component, threading and capacity declarations.
Replace every `CHANGE_ME` site input before running.

```text
my-study/
├── conf/autolb.yml
└── out/
```

For `init`, case selection defaults to `ece4-scriptengine`; `run` and `generate`
still require `--case`. Available cases are `ece3-as3`, `ece4-as4`,
`ece4-scriptengine` and `balancer`. The standalone example uses EC-Earth 4
packing; it does not infer resources from a CSV.

## Direct ScriptEngine

Edit the SSH host, compiled project and Conda paths, authoritative platform
and scientific experiment paths, and Slurm account/QoS. Remote relative paths
refer to the remote project, not the local workspace.

```bash
autolb run --workspace ~/studies/my-study --case ece4-scriptengine --preflight
autolb run --workspace ~/studies/my-study --case ece4-scriptengine --initialize
autolb run --workspace ~/studies/my-study --case ece4-scriptengine
autolb run --workspace ~/studies/my-study --case ece4-scriptengine --status
autolb run --workspace ~/studies/my-study --case ece4-scriptengine --graph
```

Workspace creation is offline. ScriptEngine preflight/initialization read remote
scientific inputs. Normal direct execution submits simulations; status/graph inspect local
state only. Native monitoring/retry options can follow the public command.

State defaults to `out/state.json`, with per-study artifacts under `out/state/`.
Resolved configuration, package versions, measurements, graphs and reports
remain with the study. Resume and frozen-input checks are unchanged.

## Existing CSV

```bash
autolb init ~/studies/analysis --case balancer
autolb run --workspace ~/studies/analysis --case balancer --dataset measurements.csv
```

Relative dataset paths resolve inside the workspace. The CSV is read-only.
Both `function_fit` and the two-component `min_max` method remain supported.

## Autosubmit 3 and 4

Keep the native experiment and its scientific/platform configuration. The
workspace need not be inside the experiment or contain a source checkout:

```bash
autolb init ~/studies/as-study --case ece4-as4
autolb generate --workspace ~/studies/as-study --case ece4-as4 \
  --experiment-root /path/to/experiment
```

Inspect generated files under `out/autosubmit/`. For AS3 use `ece3-as3`;
its files are under `out/as3/`. AS3 still requires the Auto-EC-Earth3 runtime
and LOCAL_SETUP template. Custom native job attributes and resource accounting
remain preserved.

Generation alone does not submit jobs or replace the experiment job file.
After inspection, explicitly write the native job file, then run Autosubmit:

```bash
autolb generate --workspace ~/studies/as-study --case ece4-as4 \
  --experiment-root /path/to/experiment --write
autosubmit run EXPID
```

Generated local job wrappers use the installed Python interpreter, explicit
workspace/output paths and frozen configuration. Keep that environment
available on the Autosubmit host throughout the study.

## Override directories

`--config` and `--output-dir` override the workspace defaults. Relative paths
resolve inside the workspace; absolute paths are used directly:

```bash
autolb run --workspace ~/studies/analysis --case balancer \
  --config conf/custom.yml --output-dir /scratch/my-results --dataset measurements.csv
```

Never edit installed templates inside `site-packages`. Copy/configure a study
instead. Existing source-checkout scripts and `python -m src.cli.*` remain
supported for developers.

## Build and validate distributions

Developers require the Lucia submodule only to build its separate distribution:

```bash
python -m pip install build
python -m build deps/lucia-lite --outdir dist
python -m build --outdir dist
```

Install those wheels into a fresh environment, install pytest there, and run:

```bash
python scripts/validate_installed_package.py \
  --python /path/to/clean-env/bin/python --output-dir /tmp/autolb-installed-check
```

Child checks remove PYTHONPATH and import only installed modules. They exercise
all four modes, complete fake direct workflows with both methods, installed
Lucia accounting, native generators/wrappers and input-preserving CSV analysis.
No HPC resources are used.

Local conda recipes are under `packaging/conda/`. On small builders, use
`CONDA_REPODATA_FNS=current_repodata.json` to avoid loading the entire historical
conda-forge index (remove it if an older dependency is needed). Build Lucia first, then
AutoLB against the resulting local channel, with automatic upload disabled:

```bash
conda build --override-channels -c conda-forge --no-anaconda-upload \
  --output-folder /path/to/channel packaging/conda/lucia-lite
conda build --override-channels -c /path/to/channel -c conda-forge \
  --no-anaconda-upload --output-folder /path/to/channel packaging/conda/auto-lb-workflow
```

The AutoLB recipe's licence identifier is an explicit **pending/private-build
placeholder**, not a licence grant or a publishable conda-forge recipe.
