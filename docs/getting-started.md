# User Guide

Start with the [Quickstart](quickstart.md) for a run without HPC. For real model
runs, start from an experiment that already works without AutoLB. Check that the
component names, thread counts, node capacity and scheduler settings match your
experiment before submitting jobs.

## Choose an execution mode

| Starting point | Mode | What submits jobs? |
| --- | --- | --- |
| Compiled EC-Earth 4 project with ScriptEngine and Slurm | [Direct ScriptEngine](running/ece4-scriptengine.md) | AutoLB through ScriptEngine |
| EC-Earth 4 experiment managed by Autosubmit 4 | [Autosubmit 4](running/ece4-as4.md) | Autosubmit |
| EC-Earth 3 experiment managed by Autosubmit 3 | [Autosubmit 3](running/ece3-as3.md) | Autosubmit |
| Existing performance CSV | [Standalone balancer](running/balancer.md) | Nothing |

## Understand the amount of work

A complete study can evaluate up to `scalability.members + balancing.iterations × balancing.members`
layouts. A layout can contain several model chunks; this is not necessarily the
number of scheduler jobs. Direct ScriptEngine may stop early if no novel feasible
transfer remains. Inspect the graph before submitting: use `--initialize` for
ScriptEngine or generate Autosubmit jobs without `--write`.

## Troubleshooting

| Symptom | First check |
| --- | --- |
| ScriptEngine preflight cannot connect | Verify SSH access from the AutoLB host and check the remote project and environment paths. |
| A Lucia table is missing | Check the simulation logs and that the expected coupling traces were written before retrying post-processing. |
| Monitoring stopped mid-run | Reuse the same state file; inspect it with `--status` before retrying. Do not submit a duplicate job manually. |
| EDP is `N/A` | Energy may be unavailable or not attributable to the simulated interval. The measured recommendation still uses SYPD and CHSY. |

```{toctree}
:maxdepth: 1

quickstart
installation
running/ece4-scriptengine
running/ece4-as4
running/ece3-as3
running/balancer
results
```
