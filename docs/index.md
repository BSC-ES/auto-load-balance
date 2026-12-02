# Auto Load-Balance Workflow

AutoLB allocates MPI ranks between concurrently coupled EC-Earth components and records the measurements used for the recommendation.

```text
Scalability → Measure → Optimize → Validate → Recommend
```

AutoLB tests candidate layouts and recommends the best measured configuration.
Start with the [Quickstart](quickstart.md) to try the standalone balancer without HPC access.

```{toctree}
:maxdepth: 1

quickstart
```

```{toctree}
:caption: User guide
:maxdepth: 1

installation
getting-started
configuration
running/ece4-scriptengine
running/ece4-as4
running/ece3-as3
running/balancer
results
```

```{toctree}
:caption: Methods and reference
:maxdepth: 1

methodology
reference
validation/ear-accounting
validation/standalone-balancer
```

```{toctree}
:caption: Developer guide
:maxdepth: 1

integrations
development
```

## Outputs

- a set of feasible scalability and balancing layouts;
- a Lucia Lite measurement dataset;
- predicted candidates and prediction-versus-measurement checks;
- packing files that record ranks, cores, nodes, and taskset groups;
- diagnostics for the fits, candidate search, and measured workflow;
- a final measured recommendation and load distribution.

See [Results](results.md) for the artifacts and their interpretation.

To add a previously unsupported workflow/model pair, follow [Adding an AutoLB integration](integrations.md).

## Choose an execution mode

| If you have… | Use | What submits model work? |
| --- | --- | --- |
| EC-Earth 4 managed through `auto-ecearth4` / Autosubmit 4 | [`ece4-as4`](running/ece4-as4.md) | Autosubmit |
| EC-Earth 3 managed through `auto-ecearth3` / Autosubmit 3 | [`ece3-as3`](running/ece3-as3.md) | Autosubmit |
| A compiled EC-Earth 4 project and ScriptEngine access, but no Autosubmit workflow | [`ece4-scriptengine`](running/ece4-scriptengine.md) | AutoLB submits ScriptEngine/Slurm simulations |
| A completed AutoLB-style measurement CSV and no new model allocation | [`balancer`](running/balancer.md) | Nothing; it is read-only |

The profiles target OIFS and NEMO on 112-core MareNostrum 5-style nodes. Adapt them to the target system and experiment.

## Preparation

1. Start from a working EC-Earth experiment or compiled project.
2. Choose the matching profile under `config/`.
3. Check that component names, ranks, OpenMP threads, node capacity, and scheduler settings match the experiment you will run.
4. For Autosubmit, generate the graph without `--write`; for ScriptEngine, use `--initialize`.
5. Inspect the generated graph, packings, and resource count.

The [getting-started guide](getting-started.md) explains the common preparation; [configuration](configuration.md) is the authoritative guide to the YAML profiles.

## Scientific scope

AutoLB measures the configured computational experiment. It does not assess scientific reproducibility, numerical equivalence, or whether a short performance run represents production. Use a representative configuration and assess the result independently.
