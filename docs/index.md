{.autolb-home}
# Auto Load Balance

```{image} _static/autolb-logo.svg
:alt: AutoLB
:class: only-light mb-4
:width: 360px
```

```{image} _static/autolb-logo-dark.svg
:alt: AutoLB
:class: only-dark mb-4
:width: 360px
```

AutoLB optimizes CPU allocations for coupled simulation models. It tests
how MPI ranks and OpenMP threads are shared among components and recommends
the measured layout that best matches your speed–cost preference.

Install from source in an active Python environment:

```bash
git clone --recurse-submodules https://github.com/BSC-ES/auto-load-balance.git
cd auto-load-balance
python -m pip install ./deps/lucia-lite .
```

[Quickstart →](user-guide.md#quickstart){.btn .btn-primary}

```{toctree}
:hidden:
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
