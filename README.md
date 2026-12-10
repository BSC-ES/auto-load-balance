# Auto Load Balance (AutoLB)

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/_static/autolb-logo-dark.svg">
  <img src="docs/_static/autolb-logo.svg" alt="AutoLB logo" width="340">
</picture>

AutoLB tests CPU allocations for coupled simulation models and recommends the measured layout that best matches your speed–cost objective.

## What it does

1. Runs a scalability study and measures performance with Lucia Lite.
2. Uses an optimizer to propose feasible CPU layouts and tests them in model runs.
3. Recommends the best measured layout for the chosen trade-off between simulation speed and core-hour cost, and reports how predictions compare with measurements.

## Features

- **Configurable objectives:** prioritize faster runs, lower core-hour cost, or a balance of both.
- **Flexible allocations:** account for MPI ranks and OpenMP threads on homogeneous or heterogeneous node layouts.
- **Workflow adapters:** automate supported model runs or analyze existing measurements without submitting jobs.
- **Traceable results:** save measurements, candidate layouts, and diagnostic reports.

## Quickstart

Start with the [Toy Model](docs/toy-model.md) to run a full study locally or
with Slurm, without a compiled model or ScriptEngine.

The [User Guide](docs/user-guide.md#choose-an-execution-mode) lists the
available cases, including standalone CSV analysis and EC-Earth integrations.
To connect another model, see [Add an integration](docs/developer-guide.md#add-an-integration).

## Documentation

[Documentation](https://auto-load-balance.readthedocs.io/en/latest/) · [Quickstart](https://auto-load-balance.readthedocs.io/en/latest/user-guide.html#quickstart)

## License

AutoLB is licensed under the [GNU General Public License, version 3](LICENSE).

## Support

Report bugs or ask questions in [GitHub Issues](https://github.com/BSC-ES/auto-load-balance/issues).

## Authors and acknowledgements

Developed by the Earth Sciences Department at the Barcelona Supercomputing
Center (BSC). See the [contributors](https://github.com/BSC-ES/auto-load-balance/graphs/contributors).
