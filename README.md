# Auto Load-Balance Workflow (AutoLB)

AutoLB finds practical MPI-rank allocations for concurrently coupled EC-Earth components. It starts from measured model performance, proposes feasible resource layouts, validates them with real simulations, and recommends the best **measured** configuration.

```text
Scalability → Measure → Optimize → Validate → Recommend
```

AutoLB is intended for EC-Earth scientists and HPC practitioners who want to reduce component imbalance while making an explicit time-to-solution / core-hour trade-off.

## What AutoLB does

1. Runs a configured scalability study.
2. Uses Lucia Lite to derive SYPD, CHSY, and coupling-cost measurements.
3. Fits component performance models and searches physically packable layouts.
4. Runs selected candidate layouts on the real model.
5. Repeats validation for the configured number of balancing iterations.
6. Selects the final recommendation from measured coupled simulations only.

Predictions guide which layouts to test; they never become the final winner by themselves.

## Supported ways to run it

| Your situation | AutoLB case | Guide |
| --- | --- | --- |
| EC-Earth 4 managed by Autosubmit 4 | `ece4-as4` | [EC-Earth 4 + Autosubmit 4](docs/running/ece4-as4.md) |
| EC-Earth 3 managed by Autosubmit 3 | `ece3-as3` | [EC-Earth 3 + Autosubmit 3](docs/running/ece3-as3.md) |
| A compiled EC-Earth 4 project launched directly with ScriptEngine | `ece4-scriptengine` | [EC-Earth 4 + ScriptEngine](docs/running/ece4-scriptengine.md) |
| Existing AutoLB/Lucia measurement data, without new simulations | `balancer` | [Standalone balancer](docs/running/balancer.md) |

The shipped profiles target OIFS and NEMO on MareNostrum 5-style CPU nodes. Review and adapt the appropriate profile before submitting work.

## Quick start

### EC-Earth 4 + Autosubmit 4

> **Reference experiment `EXPID`: `abdi`**
>
> `abdi` is a working Autosubmit 4 / auto-ecearth4 MN5 example to copy. It is a test template, not a production experiment.

On the Autosubmit host, create a test experiment by copying your original `EXPID` (e.g., `abdi`):

```bash
module load autosubmit
autosubmit expid --copy abdi --HPC marenostrum5 --description "AutoLB EC-Earth 4 test"
```

Save the returned experiment ID as `EXPID`.

Clone AutoLB into that experiment and initialise its dependencies:

```bash
cd /esarchive/autosubmit/$EXPID
git clone --recurse-submodules https://gitlab.earth.bsc.es/ces/hpc-for-es-team/auto_lb_workflow.git
cd auto_lb_workflow
```

Adapt `config/ecearth4-as4.yml` to the copied EC-Earth configuration, then generate and inspect the AutoLB graph:

```bash
python scripts/generate_autosubmit_workflow.py --write
```

Run it:

```bash
autosubmit run $EXPID
```

Autosubmit executes the graph autonomously. Monitor it with `autosubmit monitor $EXPID` or the Autosubmit GUI.

See [EC-Earth 4 + Autosubmit 4](docs/running/ece4-as4.md).

### EC-Earth 3 + Autosubmit 3

> **Reference experiment: `abfc`**

Copy `abfc`, clone AutoLB, and adapt `config/ecearth3-as3.yml`. Generate the graph and run it:

```bash
python scripts/generate_autosubmit3_workflow.py --experiment-root /esarchive/autosubmit/$EXPID --write
autosubmit run $EXPID
```

See [EC-Earth 3 + Autosubmit 3](docs/running/ece3-as3.md).

### EC-Earth 4 + ScriptEngine-only

Clone `auto_lb_workflow` on your local computer. Use a previously compiled EC-Earth project on the HPC host. Configure `config/ecearth4-scriptengine.yml`. Create the local workflow graph before submitting jobs:

```bash
python -m src.cli.run_ece4_scriptengine --case ece4-scriptengine --initialize
python -m src.cli.run_ece4_scriptengine --case ece4-scriptengine
# For a first integration test, add: --stop-after SIM_SCALABILITY_1
```

The local AutoLB process owns the workflow state; ScriptEngine submits and runs each independent simulation on the configured HPC host. AutoLB derives the run root and start date from the configured ScriptEngine experiment YAML and creates isolated task descendants. Without `--state`, direct state is stored under `scriptengine.output_local` (`.out/` in the shipped profile).

See [EC-Earth 4 + ScriptEngine](docs/running/ece4-scriptengine.md).

### Balancer standalone

Clone `auto_lb_workflow` on your local computer. Analyze an existing measurement table without modifying it or submitting work:

```bash
python -m src.cli.run_balancer --case balancer --config config/ecearth4-scriptengine.yml --dataset out/measurements.csv --output-dir out/
```

The analysis records a source checksum, measured component-SYPD balance, and feasible same-resource transfer candidates.

See [Standalone balancer](docs/running/balancer.md).

## Documentation

The complete user documentation is in [`docs/`](docs/index.md):

- [Getting started](docs/getting-started.md)
- [Configuration](docs/configuration.md)
- [Running AutoLB](docs/index.md#choose-an-execution-mode)
- [Understanding results](docs/results.md)
- [Methodology](docs/methodology.md)
- [Adding a new integration](docs/integrations.md)
- [Command and terminology reference](docs/reference.md)

## License

A project-level AutoLB license file is not currently included. The licensing terms must be confirmed before public redistribution or reuse.
