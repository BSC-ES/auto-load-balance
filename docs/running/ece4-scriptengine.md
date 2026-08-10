# EC-Earth 4 + direct ScriptEngine

Use case `ece4-scriptengine` when you have an already compiled EC-Earth 4 project on an HPC system and want AutoLB to run the complete scaling and balancing workflow through ScriptEngine, without Autosubmit.

AutoLB runs locally, connects to the configured host through SSH, and submits each simulation through ScriptEngine/Slurm. It keeps a durable local state file so a later invocation can reconcile and resume the workflow.

## Prerequisites

You need:

- a local host where AutoLB can run Python and reach the HPC host through SSH;
- a compiled EC-Earth 4 project on the remote host;
- a remote Conda environment containing ScriptEngine's `se` command;
- a ScriptEngine platform YAML and an authoritative experiment YAML in that project;
- permission to create the configured remote output directory and submit to the configured Slurm account/QoS;
- a local Python environment with AutoLB dependencies and the `deps/lucia-lite` submodule available.

AutoLB reads the authoritative experiment YAML to determine its run root and start date. It creates isolated task runtimes and run descendants; it does not edit the compiled EC-Earth checkout.

## Configure the profile

Copy or edit `config/ecearth4-scriptengine.yml`. Replace site- and project-specific fields with your own values:

```yaml
scriptengine:
  remote_host: <hpc-host-or-ssh-alias>
  conda_prefix: <remote-conda-environment>
  project_root: <compiled-ecearth4-project>
  platform_file: scripts/platforms/<platform>.yml
  experiment_config: scripts/runtime/<experiment>.yml
  output_local: .out
  output_remote: .out
  slurm:
    account: <account>
    qos: <qos>
    wallclock_min: "120"
```

Also configure the shared component, threading, node-packing, scalability, and balancing sections. The shipped direct profile is a 4–8-node study with 5 scaling layouts and 3 candidates over 2 balancing iterations.

Read [Configuration](../configuration.md#direct-scriptengine-settings) before starting. In particular, `wallclock_min` is a digits-only minute count, and `platform.cores_per_node` must agree with the remote allocation capacity.

## Preflight: no model submission

Run a remote prerequisite check:

```bash
python -m src.cli.run_ece4_scriptengine \
  --case ece4-scriptengine \
  --config config/ecearth4-scriptengine.yml \
  --preflight
```

It checks the remote project, ScriptEngine runtime, platform file, experiment YAML, `se` executable, and write access to `output_remote`; it also resolves the experiment run root and start date. It does not submit a Slurm model simulation. It may create the configured remote output directory to verify write access.

A normal workflow run performs the same check as its first `MODEL_BUILT` step, so `--preflight` is recommended for early diagnosis rather than a separate mandatory state transition.

Fix all reported errors before initialization.

## Initialize and inspect the local workflow

For a named, isolated workflow state, choose a new JSON path before the first run:

```bash
python -m src.cli.run_ece4_scriptengine \
  --case ece4-scriptengine \
  --config config/ecearth4-scriptengine.yml \
  --state <LOCAL_OUTPUT>/first-study.json \
  --initialize
```

`--initialize` creates the state, initial scalability packings, and workflow graph without submitting simulations. It reads the remote authoritative experiment YAML to create a compatible state.

Inspect it:

```bash
python -m src.cli.run_ece4_scriptengine \
  --case ece4-scriptengine \
  --config config/ecearth4-scriptengine.yml \
  --state <LOCAL_OUTPUT>/first-study.json \
  --status

python -m src.cli.run_ece4_scriptengine \
  --case ece4-scriptengine \
  --config config/ecearth4-scriptengine.yml \
  --state <LOCAL_OUTPUT>/first-study.json \
  --graph
```

The graph is written beside the state, under `<LOCAL_OUTPUT>/first-study/` as `workflow.dot` and, when Graphviz is available, `workflow.svg`.

Without `--state`, the shipped profile uses `.out/scriptengine/state.json` and its artifacts live in `.out/scriptengine/state/`.

## First integration run

To stop after the first completed smallest scalability simulation:

```bash
python -m src.cli.run_ece4_scriptengine \
  --case ece4-scriptengine \
  --config config/ecearth4-scriptengine.yml \
  --state <LOCAL_OUTPUT>/first-study.json \
  --stop-after SIM_SCALABILITY_1
```

This is a real ScriptEngine/Slurm submission. It is useful for verifying the platform, runtime, and Lucia inputs before the complete study. The state remains resumable.

## Run the complete workflow

After review, run or resume the same state:

```bash
python -m src.cli.run_ece4_scriptengine \
  --case ece4-scriptengine \
  --config config/ecearth4-scriptengine.yml \
  --state <LOCAL_OUTPUT>/first-study.json
```

The workflow performs:

```text
MODEL_BUILT preflight
→ scalability simulations and Lucia processing
→ LOAD_BALANCE_1
→ balancing simulations and Lucia processing
→ remaining balancing iterations
→ FINAL_REPORT
```

With the shipped direct profile, this means 11 distinct layouts. The authoritative ScriptEngine experiment schedule determines the number of chunks used to measure each layout.

## Monitor and resume

Use the state-aware commands while the local process is running or after it stops:

```bash
python -m src.cli.run_ece4_scriptengine \
  --case ece4-scriptengine \
  --config config/ecearth4-scriptengine.yml \
  --state <LOCAL_OUTPUT>/first-study.json \
  --status

python -m src.cli.run_ece4_scriptengine \
  --case ece4-scriptengine \
  --config config/ecearth4-scriptengine.yml \
  --state <LOCAL_OUTPUT>/first-study.json \
  --graph
```

For scheduler-level information, use the normal Slurm tools on the configured host. `SIM_*` jobs have persisted Slurm IDs in the state file; `POST_LUCIA_*`, load-balance, and final-report steps run locally through AutoLB.

If a recorded job fails and you have diagnosed the cause, retry failed workflow jobs:

```bash
python -m src.cli.run_ece4_scriptengine \
  --case ece4-scriptengine \
  --config config/ecearth4-scriptengine.yml \
  --state <LOCAL_OUTPUT>/first-study.json \
  --retry-failed
```

A simulation retry receives a new isolated runtime. Do not change the AutoLB profile or authoritative experiment YAML and then reuse an existing state: input-digest validation will reject the resume to prevent mixed measurements. Use a new state path instead.

Advanced timing controls are available as CLI overrides:

```text
--poll-interval-seconds <seconds>
--submission-timeout-seconds <seconds>
--run-timeout-seconds <seconds>
--lucia-script <path>
--lucia-average <ignore-start> <ignore-end> <printed-steps>
```

Their defaults are documented in [Reference](../reference.md#direct-scriptengine-options).

## Find results

All outputs for a named state are under its state directory, for example:

```text
<LOCAL_OUTPUT>/first-study/
├── measurements.csv
├── candidates_<iteration>.yml
├── packings/
├── diagnostics_<iteration>.png and .svg
├── prediction_validation_<iteration>.yml
├── final_report.yml and final_report.png/.svg
├── final_load_distribution.yml
├── workflow.dot and workflow.svg
└── artifacts/
```

See [Understanding results](../results.md) for how to interpret the data and recommendation.
