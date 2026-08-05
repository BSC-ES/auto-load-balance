# Operations

The direct case keeps workflow state and the Graphviz graph under `out/scriptengine/`.

```bash
python -m src.cli.run_ece4_scriptengine --case ece4-scriptengine --state out/scriptengine/state.json --status
python -m src.cli.run_ece4_scriptengine --case ece4-scriptengine --state out/scriptengine/state.json --graph
```

The graph and state file are rewritten atomically after every workflow transition, including Slurm submission, queue/running/completed states, and local Lucia completion/failure.

`SIM_*` jobs are submitted to Slurm on the configured HPC host. `POST_LUCIA_*` jobs execute locally on the hub immediately after their simulation completes. Ready post-processing jobs use a local worker pool and may run concurrently; dataset writes are serialized to keep `measurements.csv` consistent.

A restart reconciles persisted Slurm IDs and resumes active simulations. Completed simulations are not resubmitted. Use a new state path when changing configuration inputs.

Simulation output is stored remotely under the configured `.out` tree. Generated ScriptEngine inputs are isolated per workflow/task; the compiled EC-Earth checkout is read-only to AutoLB.
