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
autolb run --case balancer --config config/ecearth4-as4.yml --dataset docs/quickstart-measurements.csv --output-dir quickstart-output
```

## Read the result

Open `quickstart-output/analysis.yml`:

- `best_measured` identifies the best layout already present in the input CSV under the configured trade-off between simulation speed and core-hour cost.
- `candidates` lists new layouts proposed for testing. They are not measured results.

For this CSV and profile, the winner is scalability member 2: 82 OpenIFS ranks
and 331 NEMO ranks, with 13.0 SYPD and 1,216.615 CHSY. The command does not
change the CSV or submit jobs. These are synthetic inputs, not measured
EC-Earth or HPC performance.

## Try the full workflow with the ToyModel

The independent [EC-Earth 4 ToyModel](https://github.com/BSC-ES/ece4-toy-model)
turns fictitious scaling curves into NetCDF timelines. AutoLB runs its normal
ScriptEngine workflow and processes those timelines with Lucia Lite. No climate
model build, MPI, or OASIS is needed.

1. In the [ToyModel README](https://github.com/BSC-ES/ece4-toy-model), follow **Quickstart → Remote HPC (Slurm)** to install ScriptEngine on the execution host and copy its remote profile.
2. Fill in the SSH, project, Python environment, and Slurm settings in the copied profile.
3. From the AutoLB checkout, initialize a new study and review its graph before running:

```bash
autolb run --case ece4-scriptengine --config ./ece4-toy-model-remote.yml --output-dir ./toy-study --initialize
autolb run --case ece4-scriptengine --config ./ece4-toy-model-remote.yml --output-dir ./toy-study
```

The second command submits jobs. AutoLB's published `main` requires SSH and
Slurm for direct ScriptEngine runs; the ToyModel's local profile is not supported
by this checkout. See the [direct ScriptEngine guide](running/ece4-scriptengine.md)
for prerequisites and recovery.

Inspect `toy-study/state/measurements.csv` and `toy-study/state/final_report.pdf`. The model
rank and node counts are virtual; Slurm resources and wall time are separate.
Treat all results as **synthetic**, even if your AutoLB report does not label them.
Do not use the report as a real performance or energy benchmark.

## Next steps

- [Choose an execution mode](getting-started.md#choose-an-execution-mode) for a real experiment.
- [Interpret results](results.md) or [get support](citation.md).
