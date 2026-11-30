# EC-Earth 4 + direct ScriptEngine

Use `ece4-scriptengine` for a compiled EC-Earth 4 project launched through ScriptEngine instead of Autosubmit.

AutoLB runs locally, connects to the configured host through SSH, and submits each simulation through ScriptEngine/Slurm. It keeps a durable local state file so a later invocation can reconcile and resume the workflow.

## Prerequisites

You need:

- a local host where AutoLB can run Python and reach the HPC host through SSH;
- a compiled EC-Earth 4 project on the remote host;
- a remote Conda or micromamba environment containing ScriptEngine's `se` command;
- a ScriptEngine platform YAML and an authoritative experiment YAML in that project;
- permission to create the configured remote output directory and submit to the configured Slurm account/QoS;
- a local Python environment with AutoLB dependencies and the `deps/lucia-lite` submodule available.

AutoLB reads the authoritative experiment YAML to determine its run root and start date. It creates isolated task runtimes and run descendants; it does not edit the compiled EC-Earth checkout.

## Configure the profile

Copy or edit `config/ecearth4-scriptengine.yml`. Replace site- and project-specific fields with your own values:

```yaml
scriptengine:
  remote_host: <hpc-host-or-ssh-alias>
  # ssh_known_hosts_file: <local-known-hosts-file>  # optional; strict verification remains enabled
  conda_prefix: <remote-conda-or-micromamba-environment>
  project_root: <compiled-ecearth4-project>
  platform_file: scripts/platforms/<platform>.yml
  experiment_config: scripts/runtime/<experiment>.yml
  slurm:
    account: <account>
    qos: <qos>
    wallclock_min: "120"
```

Keep component declarations, threads, node capacity, packing and `scalability.min_nodes/max_nodes` explicit. The profile also exposes `balancing.tts: 0.5` and `balancing.ets: auto`: these define the objective and resolve to TTS/ETS 50/50, matching code defaults in every mode. Other balancing, environment, development, sample-count and output-path options have code defaults; add only intentional [overrides](../configuration.md#optional-overrides). The shipped direct profile resolves to a 4–8-node study with 5 scaling layouts, 3 candidates over 2 balancing iterations and `.out` outputs.

Read [Configuration](../configuration.md#direct-scriptengine-settings) before starting. In particular, `wallclock_min` is a digits-only minute count, and `platform.cores_per_node` must agree with the remote allocation capacity.

## Initialize

For an isolated workflow, choose a new JSON state path:

```bash
python -m src.cli.run_ece4_scriptengine \
  --case ece4-scriptengine \
  --config config/ecearth4-scriptengine.yml \
  --state <LOCAL_OUTPUT>/first-study.json \
  --initialize
```

`--initialize` reads the authoritative experiment YAML and creates local state, scalability packings, the workflow graph, `config.resolved.yml` and `config.provenance.yml`. Its JSON summary shows the simulation count, node envelope and objective weights. It does not submit simulations. During a normal run, the first `MODEL_BUILT` step checks the remote project, ScriptEngine, platform and experiment files, executable, and output directory.

## Inspect the local workflow

Inspect the initialized state:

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

The graph is written beside the state, under `<LOCAL_OUTPUT>/first-study/` as `workflow.dot` and `workflow.svg`. SVG rendering uses only stock Python; Graphviz is not required. Circular jobs show explicit types (MODEL CHECK, SIM, POST LUCIA, LOAD BALANCE and FINAL REPORT), grouped under phase headings on a clean background. A prominent eight-state legend includes counts and symbols; job colours and status text identify states without relying on colour alone. Labels are centred, and node positions remain stable across status updates. Hover or focus a job for its full ID, Slurm ID and error details when available. Status and graph inspection do not contact the remote host.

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

This submits one ScriptEngine/Slurm simulation and leaves the state resumable.

## Run the workflow

Start or resume the same state:

```bash
python -m src.cli.run_ece4_scriptengine \
  --case ece4-scriptengine \
  --config config/ecearth4-scriptengine.yml \
  --state <LOCAL_OUTPUT>/first-study.json
```

The workflow performs:

```text
MODEL_BUILT
→ scalability simulations and Lucia processing
→ LOAD_BALANCE_1
→ balancing simulations and Lucia processing
→ remaining balancing iterations
→ FINAL_REPORT
```

By default, direct ScriptEngine with `balancing.method: function_fit` uses two stages:

1. Fitter proposes the first round using score bounds from measured scalability runs.
2. Later rounds probe proportional core transfers from the component with the
   shortest useful time to the one with the longest, without new predictions.
   Transfers preserve node and core counts and leave other components unchanged.
   If the best measured layout lacks enough feasible novel transfers, the search
   considers the next best measured layouts. AutoLB runs only the feasible
   proposals and records unused slots as cancelled with a skip reason.
   If no novel transfer remains, it goes directly to the measured final report
   without fitting again.

The recommendation uses observed metrics across all rounds. Set
`balancing.refinement: fit` to fit and search again in every round. Autosubmit,
standalone analysis and `min_max` keep their previous defaults. Fitter no longer
produces local-refinement candidates. Use a fresh state for the updated policy;
finish studies created before this change with their original AutoLB revision.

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

One process owns each state path. Remote simulations are monitored in batches; only local Lucia processing uses a thread pool. Interrupted local tasks are replayed idempotently. A monitoring timeout leaves allocations active and recoverable: rerun the same command to resume, not to resubmit. SSH polling failures are recorded without declaring simulations failed. No allocation is cancelled implicitly.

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

## CLI-only input

The command already runs the entire workflow autonomously, but currently reads
an AutoLB profile (the default file or `--config`). A future argument-only input
layer could construct the same validated configuration and save its resolved
snapshot, avoiding a user-written AutoLB YAML. That layer is not implemented
here. ScriptEngine still requires its platform, scientific experiment and task
YAML; generating those internally would not make the runtime YAML-free.

## Results

All outputs for a named state are under its state directory, for example:

```text
<LOCAL_OUTPUT>/first-study/
├── config.resolved.yml and config.provenance.yml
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
