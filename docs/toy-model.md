# Toy Model

The independent [EC-Earth 4 ToyModel](https://github.com/BSC-ES/ece4-toy-model)
tests the complete AutoLB workflow without compiling or running EC-Earth. It
uses configurable fictitious curves to generate NetCDF timing traces. AutoLB
runs the same ScriptEngine workflow and processes the traces with Lucia Lite.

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

The second command submits jobs. AutoLB `main` requires SSH and Slurm for
ScriptEngine runs; it does not support the ToyModel's local profile. To try
AutoLB without HPC access, use the [CSV quickstart](user-guide.md#quickstart-without-hpc).

## Read the results

Open `toy-study/state/final_report.pdf` and `toy-study/state/measurements.csv`.
The report ranks evaluated layouts under the configured speed–cost preference.
The node and rank counts are virtual, and the timing metrics are **synthetic**,
even if the report does not label them. Do not compare them with real EC-Earth
performance or use them to infer energy use. See [Understanding results](user-guide.md#understanding-results).
