---
html_theme.sidebar_secondary.remove: true
---

# Auto Load Balance (AutoLB)

```{image} _static/autolb-logo.svg
:alt: AutoLB
:class: only-light
:width: 360px
:align: center
```

```{image} _static/autolb-logo-dark.svg
:alt: AutoLB
:class: only-dark
:width: 360px
:align: center
```

AutoLB optimizes CPU allocations for coupled simulation models. It tests
how MPI ranks and OpenMP threads are shared among components and recommends
the measured layout that best matches your speed–cost preference.

**[Quickstart →](user-guide.md#quickstart)** — run a complete study with the
Toy Model, no HPC access required.

Install from source in an active Python environment:

```bash
git clone --recurse-submodules https://github.com/BSC-ES/auto-load-balance.git
cd auto-load-balance
python -m pip install ./deps/lucia-lite .
```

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
