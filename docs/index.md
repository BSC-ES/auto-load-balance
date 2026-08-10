# Auto Load-Balance Workflow

AutoLB is a measured-data-driven workflow for allocating MPI ranks between concurrently coupled EC-Earth components. It is designed for a scientist who has a working EC-Earth experiment and wants an auditable recommendation for a better component allocation.

```text
Scalability → Measure → Optimize → Validate → Recommend
```

AutoLB does not declare an untested model prediction to be the answer. Candidate layouts are generated from performance models, then run and measured. The final recommendation is selected from the measured coupled simulations.

## What you receive

- a set of feasible scalability and balancing layouts;
- a complete Lucia Lite measurement dataset;
- predicted candidates and prediction-versus-measurement checks;
- packing files that record ranks, cores, nodes, and taskset groups;
- diagnostics for the fits, candidate search, and measured workflow;
- a final measured recommendation and load distribution.

See [Results](results.md) for the artifacts and their interpretation.

## Choose an execution mode

| If you have… | Use | What submits model work? |
| --- | --- | --- |
| EC-Earth 4 managed through `auto-ecearth4` / Autosubmit 4 | [`ece4-as4`](running/ece4-as4.md) | Autosubmit |
| EC-Earth 3 managed through `auto-ecearth3` / Autosubmit 3 | [`ece3-as3`](running/ece3-as3.md) | Autosubmit |
| A compiled EC-Earth 4 project and ScriptEngine access, but no Autosubmit workflow | [`ece4-scriptengine`](running/ece4-scriptengine.md) | AutoLB submits ScriptEngine/Slurm simulations |
| A completed AutoLB-style measurement CSV and no new model allocation | [`balancer`](running/balancer.md) | Nothing; it is read-only |

The current shipped profiles are tailored to OIFS and NEMO on 112-core MareNostrum 5-style nodes. They are starting points, not portable scientific experiment definitions.

## Before submitting work

1. Start from a working EC-Earth experiment or compiled project.
2. Choose the matching profile under `config/`.
3. Check that component names, ranks, OpenMP threads, node capacity, and scheduler settings match the experiment you will run.
4. Generate or initialize the workflow without submitting simulations where the chosen guide provides that option.
5. Inspect the generated graph, packings, and resource count.

The [getting-started guide](getting-started.md) explains the common preparation; [configuration](configuration.md) is the authoritative guide to the YAML profiles.

## Scientific scope

AutoLB optimizes a configured computational experiment. It does not verify scientific reproducibility, numerical equivalence, or suitability of a short performance run for a production experiment. Use a representative experiment configuration and independently assess whether the recommended layout is scientifically appropriate.
