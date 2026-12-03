# Toy Model

The independent [EC-Earth 4 ToyModel](https://github.com/BSC-ES/ece4-toy-model)
tests the complete AutoLB workflow without compiling or running EC-Earth. It
uses configurable fictitious curves to generate NetCDF timing traces. AutoLB
runs the same ScriptEngine workflow and processes the traces with Lucia Lite.

## Run locally

Install AutoLB and follow **Quickstart → Local** in the ToyModel repository.
Copy `config/ece4-toy-model-local.yml` into the AutoLB checkout and set the
absolute `project_root` and `conda_prefix` paths.

```bash
autolb run --case ece4-scriptengine --config ./ece4-toy-model-local.yml --output-dir ./toy-study --initialize
autolb run --case ece4-scriptengine --config ./ece4-toy-model-local.yml --output-dir ./toy-study
```

The first command prepares the study without running simulations. The second
runs ScriptEngine locally, without SSH or Slurm.

## Run with Slurm

1. [Install AutoLB](user-guide.md#install-autolb).
2. Follow **Quickstart → Remote HPC (Slurm)** in the ToyModel repository to set
   up the project and ScriptEngine environment on the HPC host. Copy
   `config/ece4-toy-model-remote.yml` to your AutoLB host and fill in the SSH,
   project, environment and Slurm settings.
3. Initialize the study, review the graph, then run it:

```bash
autolb run --case ece4-scriptengine --config ./ece4-toy-model-remote.yml --output-dir ./toy-study --initialize
autolb run --case ece4-scriptengine --config ./ece4-toy-model-remote.yml --output-dir ./toy-study
```

The second command submits jobs to Slurm. Use a fresh output directory when
switching execution profiles.

## Read the results

Open `toy-study/state/final_report.pdf` and `toy-study/state/measurements.csv`.
The report ranks evaluated layouts under the configured speed–cost preference.
AutoLB labels the report and measurements as **synthetic** using the ToyModel’s
provenance file. It rejects mixtures with unidentified measurements or other
synthetic scenarios. Node and rank counts are virtual. Do not compare these
results with real EC-Earth performance or use them to infer energy use. See [Understanding results](user-guide.md#understanding-results).
