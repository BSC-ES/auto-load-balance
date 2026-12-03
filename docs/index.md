# Auto Load Balance (AutoLB)

AutoLB finds better CPU allocations for coupled Earth System Models. It tests
how MPI ranks and OpenMP threads are shared among model components and
recommends the measured layout that best matches your speed–cost preference.

**Bring:** a working EC-Earth experiment, or a CSV of existing measurements.
**Get:** feasible candidate layouts, a measurement record, and a recommendation.

Start with the [Quickstart](user-guide.md#quickstart): analyze a sample CSV,
run the full workflow with the Toy Model, or choose a mode for your experiment.

```{toctree}
:maxdepth: 2

methodology
configuration
user-guide
developer-guide
toy-model
performance-report-examples
reference
citation-and-contact
```
