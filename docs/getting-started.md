# Getting started

For installation without a checkout and separate study directories, see
[Installation and workspaces](installation.md). The source-based instructions
below remain supported for developers and existing experiments.

## What AutoLB needs

AutoLB operates on a working EC-Earth configuration. It changes the resource allocation used for AutoLB simulations; it does not compile EC-Earth or create a scientific experiment definition for you.

Before starting, have:

- a working EC-Earth 3 or 4 experiment with Autosubmit, or a compiled EC-Earth 4 project;
- access to the HPC scheduler used by that experiment;
- the workflow manager required by your mode (Autosubmit 3, Autosubmit 4, or ScriptEngine);
- a Python environment on the orchestration host with `numpy`, `scipy`, `PyYAML`, Pydantic v2 and `matplotlib`, plus Lucia's `pandas`, `xarray` and a suitable NetCDF backend;
- Git and the Lucia Lite submodule only when working from a source checkout.

Runtime dependencies are declared in the AutoLB and Lucia Lite `pyproject.toml`
files. Source users can retain the prepared Python/module environment normally
used for their EC-Earth integration. Check it before launching a workflow:

```bash
python -c 'import numpy, scipy, yaml, pydantic, matplotlib, pandas, xarray; print("AutoLB/Lucia Python dependencies available")'
```

For Autosubmit cases, prepare this environment before launching jobs. Optional `env.modules` augments it only when non-empty; no ESMValTool or NCO stack is assumed. Direct ScriptEngine uses a prepared local environment and its separate remote Conda prefix. Graphviz is not needed for workflow SVGs. See [Development and portability](development.md#runtime-dependencies).

## Install AutoLB

```bash
git clone --recurse-submodules <AutoLB-repository-url>
cd auto_lb_workflow
```

Run all `python -m src.cli...` commands from the repository root unless a mode-specific guide says otherwise.

## Pick a mode

| EC-Earth setup | Case | Profile | First guide |
| --- | --- | --- | --- |
| EC-Earth 4 with Autosubmit 4 | `ece4-as4` | `config/ecearth4-as4.yml` | [Run with Autosubmit 4](running/ece4-as4.md) |
| EC-Earth 3 with Autosubmit 3 | `ece3-as3` | `config/ecearth3-as3.yml` | [Run with Autosubmit 3](running/ece3-as3.md) |
| EC-Earth 4 compiled project with direct ScriptEngine use | `ece4-scriptengine` | `config/ecearth4-scriptengine.yml` | [Run directly through ScriptEngine](running/ece4-scriptengine.md) |
| Existing measurements only | `balancer` | Supply an EC-Earth 4 packing profile | [Run the standalone balancer](running/balancer.md) |

Use `ece4-scriptengine` only when AutoLB should submit through ScriptEngine/Slurm. If Autosubmit owns the experiment, use the matching Autosubmit mode.

## Understand the amount of work

AutoLB creates this number of distinct model layouts:

```text
scalability.members + balancing.members × balancing.iterations
```

With the shipped profiles this is:

| Profile | Scalability layouts | Balancing layouts | Total layouts |
| --- | ---: | ---: | ---: |
| `ecearth4-as4.yml` | 5 | 3 × 2 | 11 |
| `ecearth3-as3.yml` | 5 | 3 × 2 | 11 |
| `ecearth4-scriptengine.yml` | 5 | 3 × 2 | 11 |

A layout can contain multiple model chunks according to the copied Autosubmit experiment or the authoritative ScriptEngine experiment configuration. Therefore the layout count is not always the scheduler job or model-leg count.

Adjust the simulation length to save resources.

## First run

1. Copy a known working experiment if you use Autosubmit, or identify a compiled EC-Earth 4 project if you use direct ScriptEngine.
2. Copy and adapt the matching profile. Do not change the balanced component list unless you also have a supported integration for it; the current candidate generator is implemented for `oifs` and `nemo`.
3. Before submitting simulations:
   - Autosubmit 4: run the generator without `--write` and inspect its output.
   - Autosubmit 3: render the generator output without `--write`.
   - Direct ScriptEngine: use `--initialize`.
4. Review node counts, packing files, and the generated graph/job configuration.
5. Start the workflow only after that review.

Use the mode-specific guide for exact commands and monitoring.

## Configuration

The profiles in `config/` are validated strictly: unknown keys are rejected and several cross-field constraints are enforced. The important relationships are:

- one MPI rank is one process;
- component core use is `MPI ranks × component_nthreads[component]` in EC-Earth 4 profiles;
- node capacity includes balanced and fixed/unbalanced components plus reserved idle cores;
- `ets` must be `auto` or exactly `1 - tts`;
- the final selected configuration is measured, not predicted.

Read [Configuration](configuration.md) before changing resource or objective settings.
