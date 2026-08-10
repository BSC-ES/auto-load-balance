# EC-Earth 3 + Autosubmit 3

Use case `ece3-as3` for an EC-Earth 3 experiment managed by Autosubmit 3 and `auto-ecearth3`.

## Prerequisites

- A working Autosubmit 3 EC-Earth 3 experiment copied using your site's normal procedure.
- One Autosubmit experiment member. The current generator requires the experiment's `MEMBERS` setting to contain only `fc00`.
- A completed local setup/create stage that has produced:

  ```text
  <EXPERIMENT_ROOT>/proj/auto-ecearth3/sources/runtime/autosubmit/ece-esm.sh
  ```

  The generator copies this resolved runtime script into its generated AutoLB simulation templates.
- AutoLB cloned at `<EXPERIMENT_ROOT>/auto_lb_workflow`, including submodules.
- A matching `conf/expdef_<EXPID>.conf` and `conf/jobs_<EXPID>.conf`.

## Configure

```bash
cd <EXPERIMENT_ROOT>/auto_lb_workflow
$EDITOR config/ecearth3-as3.yml
```

The EC-Earth 3 case uses raw MPI ranks rather than ScriptEngine taskset packing. Confirm:

- `platform.cores_per_node` matches the scheduler node capacity;
- `fixed_processes` matches the XIOS and RNFM ranks defined by the copied experiment;
- `min_nodes`, `max_nodes`, and `members` fit the intended allocation;
- OIFS and NEMO are the two balanced components;
- the module list can run AutoLB and Lucia Lite on the Autosubmit host.

Do not add EC-Earth 4 `configuration` or `packing_rules` to this profile. See [Configuration](../configuration.md#ec-earth-3-fixed-mpi-processes).

## Render and inspect the graph

Render the generated Autosubmit 3 job configuration first:

```bash
python scripts/generate_autosubmit3_workflow.py \
  --experiment-root <EXPERIMENT_ROOT> \
  --config config/ecearth3-as3.yml
```

Without `--write`, the generated `jobs` configuration is printed. The generator also creates AutoLB templates and packing files under:

```text
<EXPERIMENT_ROOT>/auto_lb_workflow/out/as3/
├── packings/
└── templates/
```

Review the rendered simulation sections, particularly the `PROCESSORS` value and the OIFS/NEMO rank exports in the generated templates.

For AutoLB `SIM` jobs, the generator inherits non-AutoLB attributes from the copied experiment's original `SIM` definition where possible: wallclock, platform, queue, checks, notifications, scheduler directives, memory, and additional custom fields. AutoLB replaces the generated file, dependencies, execution mode, and processor allocation. `RUNNING=chunk` is required by this adapter so that Lucia can process each chunk.

## Write the graph

When the output is correct:

```bash
python scripts/generate_autosubmit3_workflow.py \
  --experiment-root <EXPERIMENT_ROOT> \
  --config config/ecearth3-as3.yml \
  --write
```

This replaces:

```text
<EXPERIMENT_ROOT>/conf/jobs_<EXPID>.conf
```

The Autosubmit 3 generator creates the AutoLB foundation and analysis jobs as a static graph. Compare the written configuration with the copied experiment and use your site's normal Autosubmit validation before run submission.

## Run and monitor

```bash
autosubmit run <EXPID>
```

Monitor through the Autosubmit tools used at your site. The job sequence is:

```text
LOCAL_SETUP → SYNCHRONIZE → REMOTE_SETUP → INI
  → scalability SIM / Lucia post-processing
  → LOAD_BALANCE_1 → balancing SIM / Lucia post-processing
  → ... → FINAL_REPORT
```

The shipped profile creates 4 scalability layouts (`4, 6, 8, 10` nodes) and 3 balancing layouts in each of 2 iterations: 10 layouts. The copied experiment's `NUMCHUNKS` controls the model chunks processed for each layout.

## Find results

The main results are under:

```text
<EXPERIMENT_ROOT>/auto_lb_workflow/out/
```

Read `final_report.yml`, `final_report.png`, `final_load_distribution.yml`, and `measurements.csv` first. Generated raw-MPI allocation files are stored in `out/as3/packings/`.

If ELPiN changes the requested NEMO decomposition, AutoLB updates the recorded packing with the effective measured NEMO rank count and retains `requested_ranks` for provenance.

See [Understanding results](../results.md).

## Failed balancing candidate

The normal workflow does not automatically replace a failed Autosubmit 3 candidate. An advanced recovery command exists:

```bash
python -m src.cli.recover_failed_autosubmit3_candidate \
  --rootdir <EXPERIMENT_ROOT> \
  --case ece3-as3 \
  --iteration <N> \
  --member <N>
```

It records the failed layout as infeasible, generates a replacement, updates its packing and job resources, and writes `out/infeasible_layouts.yml`. Use it only after confirming the failure is a layout/model-initialization issue rather than a transient platform problem.
