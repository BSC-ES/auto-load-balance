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

## Start here

Clone AutoLB with its Lucia Lite dependency, then read the [getting-started guide](docs/getting-started.md):

```bash
git clone --recurse-submodules <AutoLB-repository-url>
cd auto_lb_workflow
```

For a direct ScriptEngine preflight after configuring the profile:

```bash
python -m src.cli.run_ece4_scriptengine \
  --case ece4-scriptengine \
  --config config/ecearth4-scriptengine.yml \
  --preflight
```

This command checks the direct-run prerequisites without submitting a Slurm simulation.

## Documentation

The complete user documentation is in [`docs/`](docs/index.md):

- [Getting started](docs/getting-started.md)
- [Configuration](docs/configuration.md)
- [Running AutoLB](docs/index.md#choose-an-execution-mode)
- [Understanding results](docs/results.md)
- [Methodology](docs/methodology.md)
- [Command and terminology reference](docs/reference.md)

## License

A project-level AutoLB license file is not currently included. The licensing terms must be confirmed before public redistribution or reuse.
