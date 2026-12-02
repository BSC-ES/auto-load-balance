# Auto Load Balance (AutoLB)

AutoLB finds better CPU allocations for coupled Earth System Models. It tests
how MPI ranks and OpenMP threads are shared among model components and
recommends the measured layout that best matches your speed–cost preference.

**Bring:** a working EC-Earth experiment, or a CSV of existing measurements.
**Get:** feasible candidate layouts, a measurement record, and a recommendation.

Start with the [Quickstart](quickstart.md). No model or HPC access is required:
the synthetic example produces an `analysis.yml` with a measured-input winner
and separate proposals for future tests.

```{toctree}
:maxdepth: 2

getting-started
methodology
configuration
development
reference
citation
```
