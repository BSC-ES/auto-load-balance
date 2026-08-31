# Configuration

AutoLB profiles are YAML files under `config/`. They describe the computational allocation to optimize; they do not replace the scientific configuration of the copied EC-Earth experiment.

| Profile | Use with | Resource model |
| --- | --- | --- |
| `ecearth4-as4.yml` | `ece4-as4` | ScriptEngine taskset packing with threaded OIFS |
| `ecearth3-as3.yml` | `ece3-as3` | Whole-node raw MPI allocation |
| `ecearth4-scriptengine.yml` | `ece4-scriptengine` | Direct ScriptEngine taskset packing plus remote execution settings |

Case selection is made on the command line, not in YAML. All profile keys are validated strictly; unknown keys are rejected.

## Terminology

AutoLB uses these terms consistently:

| Term | Meaning |
| --- | --- |
| **rank** / **process** | One MPI process; recorded as `nproc` in measurements. |
| **thread** | An OpenMP thread per MPI rank; OIFS is the threaded component in the EC-Earth 4 profiles. |
| **core** | CPU core requested by a component; recorded as `ncores`. |
| **node** | Scheduler allocation unit containing `platform.cores_per_node` cores. |
| **member** | One AutoLB layout in a scalability or balancing phase; it is not necessarily an EC-Earth ensemble member. |
| **iteration** | One optimize-and-validate cycle after scalability. |

For the shipped EC-Earth 4 profiles:

```text
oifs cores = oifs MPI ranks × configuration.oifs.omp_num_threads
nemo cores = nemo MPI ranks
```

Every candidate must fit all declared fixed components and reserved cores into its requested nodes. Do not use core counts where a field expects ranks.

## Shared profile structure

The EC-Earth 4 Autosubmit profile contains the fields shared by most runs:

```yaml
components:
  balanced: [oifs, nemo]
  unbalanced: [rnfm, xios]

configuration:
  oifs:
    omp_num_threads: 4

component_nthreads:
  OpenIFS: 4

platform:
  cores_per_node: 112

packing_rules:
  layout: heterogeneous
  per_node:
    xios: 1
    idle: 1
  once:
    rnfm: 1

scalability:
  members: 5
  min_nodes: 4
  max_nodes: 20

balancing:
  members: 3
  iterations: 2
  method: function_fit
  tts: 0.5
  ets: auto
  optimizer_samples: 3000
  optimizer_random_seed: 42
  minimum_candidate_rank_distance: 0.05
  balance_weight: 0.0
  balance_target_sypd_ratio: 0.9

env:
  modules: ESMValTool pydantic NCO

dev:
  toy_model: false
```

These values are examples. Match them to the EC-Earth experiment.

## Components

### `components.balanced`

**Type:** non-empty list of unique component names.

**Shipped value:** `oifs`, `nemo`.

Only these components receive candidate rank changes. The active candidate generator supports either `oifs` alone or the `oifs`, `nemo` pair. A sole `oifs` component is appropriate for atmosphere-only configurations such as AMIP: AutoLB searches OIFS rank counts, while the forcing and I/O components remain fixed in `packing_rules`. With one balanced component there is no inter-component resource-transfer refinement. Do not add a third balanced component as a configuration-only change.

### `components.unbalanced`

**Type:** list of unique component names, disjoint from `balanced`; omitted values default to an empty list.

**Shipped value:** `rnfm`, `xios`.

These are present in accounting but are not optimized. In EC-Earth 4 profiles, give their fixed placement in `packing_rules`; in EC-Earth 3, use `fixed_processes` when the rank count is fixed by the experiment.

The profile must reflect the components that the selected integration and Lucia Lite can actually launch and measure. Adding a name alone does not add a model or template integration.

## EC-Earth 4 threading and node packing

These keys apply to `ece4-as4` and `ece4-scriptengine`. `configuration` and `packing_rules` are absent from the raw-MPI EC-Earth 3 profile.

### `component_nthreads`

**Type:** mapping of Lucia component names to positive integer thread counts.

This metadata is passed to Lucia Lite with `--component-nthreads`. Keys must match
the component names reported by the input logs (for example, `OpenIFS` or
`oceanx`), rather than AutoLB's internal component aliases. Components not listed
here default to one thread.

```yaml
component_nthreads:
  OpenIFS: 4
  oceanx: 1
```

### `configuration.oifs.omp_num_threads`

**Type:** positive integer.

**Unit:** OpenMP threads per OIFS MPI rank.

**Shipped value:** `4`.

This value controls OIFS core accounting and is written into AutoLB's generated EC-Earth 4 launch configuration. It must match the OpenIFS/OpenMP setup you intend to benchmark. Increasing it reduces the number of OIFS ranks that fit in a fixed node allocation.

This key is absent from `ecearth3-as3.yml`: the current EC-Earth 3 adapter uses one core per MPI rank.

### `platform.cores_per_node`

**Type:** positive integer.

**Unit:** physical CPU cores per scheduler node.

**Shipped value:** `112`.

AutoLB uses this for all node requests and packing checks. Set it to the usable allocation capacity of the target partition, not the hardware's logical CPU count. It must agree with the scheduler allocation and the ScriptEngine platform for direct EC-Earth 4 runs.

### `packing_rules`

Required by the two EC-Earth 4 packing-based cases. It has two rank maps:

```yaml
packing_rules:
  layout: heterogeneous
  per_node:
    xios: 1
    idle: 1
  once:
    rnfm: 1
```

| Key | Type and unit | Meaning |
| --- | --- | --- |
| `layout` | `heterogeneous` or `homogeneous` | Required profile label. The current packer validates it but does not select a placement algorithm from it; use `heterogeneous`. |
| `per_node` | mapping of component → non-negative ranks, except `idle` | Fixed allocation applied on every node. `idle` is reserved **cores**, not MPI ranks. |
| `once` | mapping of component → non-negative ranks | Fixed allocation placed once across the node allocation. `idle` is not allowed here. |

The maps may refer to declared components and the special names `idle` and `oasis`. Balanced components may not appear in either map because AutoLB changes their ranks. OIFS counts, if applicable, consume `omp_num_threads` cores per rank; the shipped fixed components consume one core per rank.

In the shipped example, each node reserves one XIOS rank and one unused core, while one RNFM rank is placed once. The remaining capacity is distributed between OIFS and NEMO. A packing is rejected if these rules cannot fit.

## EC-Earth 3 fixed MPI processes

### `fixed_processes`

**Type:** mapping of declared unbalanced component → non-negative MPI ranks.

**Unit:** MPI ranks.

**Used by:** `ece3-as3` only. If omitted, it defaults to an empty map.

```yaml
fixed_processes:
  xios: 10
  rnfm: 1
```

The raw-MPI allocator subtracts these ranks from each whole-node allocation before assigning OIFS and NEMO. The values must match the copied Auto-EC-Earth3 experiment. The current adapter accounts for the effective NEMO decomposition reported by ELPiN: if it is lower than a requested NEMO rank count, the packing records both the requested and measured-effective rank count.

Do not add `packing_rules` to the EC-Earth 3 profile. Its adapter does not use ScriptEngine taskset groups.

## Scalability study

```yaml
scalability:
  members: 5
  min_nodes: 4
  max_nodes: 20
```

| Key | Type | Meaning |
| --- | --- | --- |
| `members` | positive integer | Number of initial scalability layouts. |
| `min_nodes` | positive integer | Smallest node allocation in the scalability study. |
| `max_nodes` | positive integer | Largest node allocation and the maximum packing/search envelope. |

The node points include both endpoints and are evenly rounded across the interval. `members` must produce distinct integer node counts, so it cannot exceed `max_nodes - min_nodes + 1`.

Examples from the shipped profiles:

| Profile | Generated node counts |
| --- | --- |
| EC-Earth 4 + Autosubmit 4 | `4, 8, 12, 16, 20` |
| EC-Earth 3 + Autosubmit 3 | `4, 6, 8, 10` |
| Direct ScriptEngine | `4, 5, 6, 7, 8` |

The direct ScriptEngine profile uses a 4–8-node envelope. Increasing it permits larger submissions but does not show that the model is reliable at larger scales.

## Balancing and objective settings

```yaml
balancing:
  members: 3
  iterations: 2
  method: function_fit
  tts: 0.5
  ets: auto
  optimizer_samples: 3000
  optimizer_random_seed: 42
  local_refinement_steps: 5       # optional; default shown
  minimum_candidate_rank_distance: 0.05
  balance_weight: 0.0
  balance_target_sypd_ratio: 0.9
```

### Work size

| Key | Type | Effect |
| --- | --- | --- |
| `members` | positive integer | Candidate layouts measured in each balancing iteration. It directly controls model work. |
| `iterations` | positive integer | Number of balancing cycles after the scalability study. It directly controls model work. |

The total layout count is `scalability.members + balancing.members × balancing.iterations`. See [Getting started](getting-started.md#understand-the-amount-of-work).

### Objective: `tts` and `ets`

| Key | Type | Meaning |
| --- | --- | --- |
| `tts` | number in `[0, 1]` | Weight for normalized coupled SYPD (time-to-solution). Higher values favor faster simulated throughput. |
| `ets` | `auto` or number | Weight for normalized inverse coupled CHSY (energy-to-solution proxy). It must equal `1 - tts`; `auto` derives it. |

For each comparison set, AutoLB normalizes measured or predicted SYPD and CHSY, then maximizes:

```text
tts × normalized SYPD + ets × (1 − normalized CHSY)
```

CHSY is core-hours per simulated year, so ETS expresses a core-hour-efficiency preference. It is not a direct electrical-energy measurement.

Examples:

```yaml
# Equal performance and CHSY preference
tts: 0.5
ets: auto

# Prefer simulated throughput
tts: 0.75
ets: auto
```

### Candidate search

| Key | Type | Meaning |
| --- | --- | --- |
| `method` | required non-empty string | The active workflow uses function fitting regardless of this label. Set it to `function_fit`. |
| `optimizer_samples` | positive integer | Number of internal random rank allocations evaluated in the model search. It does **not** submit this many simulations. |
| `optimizer_random_seed` | integer | Seed for deterministic random sampling. Keep it fixed when comparing repeated searches. |
| `local_refinement_steps` | optional positive integer; default `5` | Second transfer size tested by local refinement. The active path tests transfer sizes `1` and this value; it does not test every intermediate size. |
| `minimum_candidate_rank_distance` | number in `[0, 1]`; default `0.05` | Minimum relative rank separation from historical and already selected layouts. It avoids remeasuring identical or near-identical rank layouts. |

The global search spans the full physically packable rank domain implied by `max_nodes`, node capacity, and fixed allocations; observed ranks do not narrow that domain. Packing remains the final feasibility check.

### Component-balance guidance

| Key | Type | Meaning |
| --- | --- | --- |
| `balance_target_sypd_ratio` | number in `(0, 1]`; default `0.9` | Desired `min(component SYPD) / max(component SYPD)` ratio. A value of `1` means equal component SYPD. |
| `balance_weight` | number in `[0, 1]`; default `0.0` | Weight added to the TTS/ETS score for component balance. When greater than zero, final selection first restricts itself to measured layouts that meet the target if any exist. |

Candidate proposals are ordered to try predicted layouts meeting the target first. With the shipped `balance_weight: 0.0`, the final winner is chosen by measured TTS/ETS only, while the balance ratio remains a diagnostic.

## Execution environment

### `env.modules`

**Type:** non-empty string.

**Shipped value:** `ESMValTool pydantic NCO`.

Autosubmit jobs load this module list for AutoLB and Lucia Lite. Adapt it to the modules available on the Autosubmit host. Direct ScriptEngine uses `scriptengine.conda_prefix` on the remote host; the local AutoLB process still needs its Python dependencies.

### `dev.toy_model`

**Type:** boolean; default `false`.

Keep `false` for EC-Earth workflows. Supported post-processing invokes Lucia with `--toy_model false`; changing this field does not enable a toy-model workflow.

## Direct ScriptEngine settings

Only `config/ecearth4-scriptengine.yml` has this section:

```yaml
scriptengine:
  remote_host: <hpc-host>
  # remote_user: <optional-login-name>
  conda_prefix: <remote-conda-prefix>
  project_root: <compiled-ecearth4-project>
  platform_file: scripts/platforms/<platform>.yml
  experiment_config: scripts/runtime/<experiment>.yml
  output_local: .out
  output_remote: .out
  # runtime_dir: scripts/runtime       # optional default
  slurm:
    account: <scheduler-account>
    qos: <scheduler-qos>
    wallclock_min: "120"
```

| Field | Type | Meaning |
| --- | --- | --- |
| `remote_host` | non-empty string | SSH host or configured SSH alias for the HPC system. |
| `remote_user` | optional string | SSH login name. Omit it to use the SSH configuration/default user. |
| `conda_prefix` | non-empty path | Remote Conda environment containing the `se` executable. |
| `project_root` | non-empty path | Remote root of the already compiled EC-Earth 4 project. |
| `platform_file` | non-empty path | ScriptEngine platform YAML, relative to `project_root` or absolute. It must match the compiled platform and scheduler capacity. |
| `experiment_config` | non-empty path | Authoritative ScriptEngine experiment YAML, relative to `project_root` or absolute. AutoLB reads its run directory and `DTSTART`. |
| `output_local` | non-empty path; default `out` | Local root for state and output artifacts. Relative paths are relative to the local AutoLB repository. |
| `output_remote` | non-empty path; default `.out/autolb` | Remote root for AutoLB-owned runtime copies. Relative paths are relative to `project_root`. |
| `runtime_dir` | non-empty path; default `scripts/runtime` | Remote ScriptEngine runtime source copied into isolated task runtimes. Relative paths are relative to `project_root`. |
| `slurm.account` | non-empty string | Scheduler account passed to ScriptEngine. |
| `slurm.qos` | non-empty string | Scheduler QoS passed to ScriptEngine. |
| `slurm.wallclock_min` | digits-only string | Wallclock limit in minutes. Quote it in YAML, for example `"120"`; `HH:MM` syntax is not accepted by the current validator. |

`--initialize` reads the authoritative experiment YAML, creates local state and the workflow graph, and does not submit a model simulation. The direct workflow stores an input digest; after changing the profile or authoritative experiment YAML, use a new `--state` path.

## Configuration workflow

1. Start with the profile matching the selected case.
2. Change only values that describe the copied experiment and target allocation.
3. Validate by running a dry generation or direct initialization before model submission.
4. Inspect generated `packings/*.yml`: `allocated_cores` must equal `nodes × cores_per_node` for packing-based cases.
5. Keep the profile with the result. Candidate output and direct state include provenance; the profile records the allocation contract.

For operational commands, see the [mode-specific running guides](index.md#choose-an-execution-mode).
