# Operations

By default, the direct case keeps its state and Graphviz graph under `<scriptengine.output_local>/scriptengine/`; the shipped profile uses `.out/scriptengine/`.

```bash
python -m src.cli.run_ece4_scriptengine --case ece4-scriptengine --status
python -m src.cli.run_ece4_scriptengine --case ece4-scriptengine --graph
```

Use `--state PATH` to select an isolated workflow state. The graph and state file are rewritten atomically after every workflow transition, including Slurm submission, queue/running/completed states, and local Lucia completion/failure.

`SIM_*` jobs are submitted to Slurm on the configured HPC host. `POST_LUCIA_*` jobs execute locally on the hub immediately after their simulation completes. Ready post-processing jobs may run concurrently; dataset writes are serialized to keep `measurements.csv` consistent.

A restart reconciles persisted Slurm IDs and resumes active simulations. Completed simulations are not resubmitted. Use a new state path when changing configuration inputs.

Remote ScriptEngine runtime copies are isolated under `scriptengine.output_remote`; simulation run directories are unique descendants of the authoritative experiment `run_dir`. The compiled EC-Earth checkout is read-only to AutoLB.
