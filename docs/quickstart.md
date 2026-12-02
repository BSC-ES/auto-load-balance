# Quickstart

AutoLB optimizes how CPU cores are shared among the components of a coupled Earth system model. Use it to analyze existing performance measurements or to run a study that tests new layouts.

This example runs the standalone balancer on synthetic measurements. You need Git and Python 3.10 or later, but no HPC access, Autosubmit, or EC-Earth build.

## Install AutoLB

```bash
git clone --recurse-submodules https://github.com/BSC-ES/auto-load-balance.git
cd auto-load-balance
python -m venv .venv
source .venv/bin/activate
python -m pip install ./deps/lucia-lite .
```

## Run the example

From the repository root, run:

```bash
python -m autolb.cli.run_balancer --case balancer --config config/ecearth4-as4.yml --dataset docs/quickstart-measurements.csv --output-dir quickstart-output
```

## Read the result

Open `quickstart-output/analysis.yml`:

- `best_measured` identifies the best layout already present in the input CSV under the configured trade-off between simulation speed and core-hour cost.
- `candidates` lists new layouts proposed for testing. They are not measured results.

The command does not change the input CSV or submit jobs. The example is synthetic; it does not measure real EC-Earth or HPC performance.

## Next steps

- Analyze your own CSV with the [standalone balancer](running/balancer.md).
- Run a complete study with [ScriptEngine](running/ece4-scriptengine.md) or [Autosubmit](index.md#choose-an-execution-mode).
- Try the [ToyModel Slurm quickstart](https://github.com/BSC-ES/ece4-toy-model#remote-hpc-slurm) for a complete synthetic workflow.
- See [Understanding results](results.md) or ask for help in [GitHub Issues](https://github.com/BSC-ES/auto-load-balance/issues).
