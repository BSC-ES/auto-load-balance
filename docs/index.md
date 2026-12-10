# Auto Load Balance (AutoLB)

AutoLB optimizes CPU allocations for coupled simulation models. It tests
how MPI ranks and OpenMP threads are shared among model components and
recommends the measured layout that best matches your speed–cost preference.

Start with the [Toy Model](toy-model.md) for a complete synthetic study,
or [analyze an existing measurement CSV](user-guide.md#standalone-balancer).
See the [available cases](user-guide.md#choose-an-execution-mode) for supported
model runners and the [Developer Guide](developer-guide.md#add-an-integration)
for connecting another model.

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
