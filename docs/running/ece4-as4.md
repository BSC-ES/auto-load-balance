# EC-Earth 4 + Autosubmit 4

Use case `ece4-as4` when a copied EC-Earth 4 experiment is already managed by Autosubmit 4 and `auto-ecearth4`/ScriptEngine provides the model execution path.

## Prerequisites

- A working Autosubmit 4 EC-Earth 4 experiment, copied using your site's normal procedure.
- The copied experiment's `conf/` directory contains one `expdef_*.yml` and the matching `jobs_<EXPID>.yml`.
- The copied baseline has `SYNCHRONIZE`, `CONFIG_SETUP`, and `REMOTE_SETUP` jobs.
- AutoLB is cloned as `<EXPERIMENT_ROOT>/auto_lb_workflow`, including its submodules.
- The copied experiment's ScriptEngine and scheduler configuration match the node capacity and OpenMP setup in `config/ecearth4-as4.yml`.

Do not use the example experiment identifiers from development history as a production template. Start from an experiment that represents the model resolution, components, chunk schedule, and machine configuration you intend to study.

## Configure

Edit the AutoLB profile:

```bash
cd <EXPERIMENT_ROOT>/auto_lb_workflow
$EDITOR config/ecearth4-as4.yml
```

Check, in particular:

- OIFS threads in `configuration.oifs.omp_num_threads`;
- node capacity and fixed XIOS/RNFM placement;
- scalability node range and number of layouts;
- balancing members, iterations, TTS/ETS preference, and module list.

See [Configuration](../configuration.md) before changing the allocation model.

## Generate and review first

Run the generator **without** `--write`:

```bash
python scripts/generate_autosubmit_workflow.py \
  --experiment-root <EXPERIMENT_ROOT> \
  --config config/ecearth4-as4.yml
```

This creates reviewable artifacts below:

```text
<EXPERIMENT_ROOT>/auto_lb_workflow/out/autosubmit/
├── jobs_<EXPID>.yml
├── manifest.yml
├── packings/
└── templates/
```

It does not replace the experiment's Autosubmit job file without `--write`. Review:

- `jobs_<EXPID>.yml` for dependencies, resource requests, and templates;
- `manifest.yml` for every planned AutoLB layout;
- `packings/*.yml` for ranks, cores, nodes, and taskset groups.

The generator starts from the copied setup-job definitions and inherits non-AutoLB properties from the source `SIM` definition where possible, such as queue, wallclock, platform, notifications, scheduler directives, and memory settings. AutoLB owns the generated executable/template, dependency graph, execution mode, and `PROCESSORS` allocation. Review the resulting job file before continuing.

## Apply the generated graph

When the review is satisfactory, replace the AutoLB job configuration atomically:

```bash
python scripts/generate_autosubmit_workflow.py \
  --experiment-root <EXPERIMENT_ROOT> \
  --config config/ecearth4-as4.yml \
  --write
```

This writes:

```text
<EXPERIMENT_ROOT>/conf/jobs_<EXPID>.yml
```

Then use your normal Autosubmit validation/inspection procedure for the copied experiment before running it.

## Run and monitor

Start the Autosubmit experiment using the standard Autosubmit command for your installation:

```bash
autosubmit run <EXPID>
```

Monitor through the Autosubmit GUI or command-line monitor at your site. AutoLB jobs are named:

```text
SIM_SCALABILITY_<member>
POST_LUCIA_SCALABILITY_<member>
LOAD_BALANCE_<iteration>
SIM_BALANCING_<iteration>_<member>
POST_LUCIA_BALANCING_<iteration>_<member>
FINAL_REPORT
```

The shipped profile creates 5 scalability layouts and 3 balancing layouts in each of 2 iterations: 11 distinct layouts. The copied experiment's chunk schedule determines how many model chunks/legs each layout runs.

## Find results

AutoLB writes results in:

```text
<EXPERIMENT_ROOT>/auto_lb_workflow/out/
```

Start with:

- `final_report.yml` — selected measured layout and objective;
- `final_report.png` / `.svg` — dashboard of measured workflow performance;
- `final_load_distribution.yml` — selected taskset groups;
- `measurements.csv` — complete Lucia Lite data.

See [Understanding results](../results.md) for every artifact and field.

## After a failure

Use the normal Autosubmit recovery procedure for the failed job after inspecting its log and the generated packing. AutoLB itself does not silently resubmit an Autosubmit 4 job. If you change the profile or regenerate the graph, review the resulting jobs and packings again before reset/resubmission.
