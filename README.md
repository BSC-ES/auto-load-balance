# Auto Load Balance (AutoLB)

AutoLB optimizes load balance to improve the performance of coupled Earth System Models (ESMs).

## What it does

1. Runs a scalability study and measures performance with Lucia Lite.
2. Uses an optimizer to propose feasible CPU layouts and tests them in model runs.
3. Recommends the best measured layout for the chosen trade-off between simulation speed and core-hour cost, and reports how predictions compare with measurements.

## Features

- **Configurable objectives:** prioritize faster runs, lower core-hour cost, or a balance of both.
- **Flexible allocations:** account for MPI ranks and OpenMP threads on homogeneous or heterogeneous node layouts.
- **Multiple execution modes:** run through ScriptEngine or Autosubmit, or analyze existing measurements without submitting jobs.
- **Traceable results:** save measurements, candidate layouts, and diagnostic reports.

## Quickstart

### Run with your model

| Starting point | Guide |
| --- | --- |
| EC-Earth 4 with built-in workflow manager | [Direct ScriptEngine](docs/running/ece4-scriptengine.md) |
| EC-Earth 4 with Autosubmit 4 workflow manager | [Autosubmit 4](docs/running/ece4-as4.md) |
| EC-Earth 3 with Autosubmit 3 workflow manager | [Autosubmit 3](docs/running/ece3-as3.md) |

### No model yet? Try the Toy Model

The [EC-Earth 4 ToyModel](https://github.com/BSC-ES/ece4-toy-model) lets you run
AutoLB end to end without compiling EC-Earth. It generates synthetic timelines
for Lucia Lite from configurable performance curves.

Clone the ToyModel and follow its [quickstart](https://github.com/BSC-ES/ece4-toy-model#quickstart)
to set up ScriptEngine and choose a profile. The local profile requires an
AutoLB build with local ScriptEngine support; the Slurm profile works with `main`.

## Documentation

[User guide](docs/index.md) · [Methodology](docs/methodology.md) ·
[Understanding results](docs/results.md)

## License

AutoLB is licensed under the [GNU General Public License, version 3](LICENSE).

## Support

Report bugs or ask questions in [GitHub Issues](https://github.com/BSC-ES/auto-load-balance/issues).

## Authors and acknowledgements

Developed by the Earth Sciences Department at the Barcelona Supercomputing
Center (BSC). See the [contributors](https://github.com/BSC-ES/auto-load-balance/graphs/contributors).
