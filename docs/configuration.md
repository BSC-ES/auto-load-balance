# Configuration

AutoLB profiles are YAML files under `config/`. They describe the computational allocation to optimize; they do not replace the scientific configuration of the model.

| Profile | Use with | Resource model |
| --- | --- | --- |
| `ecearth4-as4.yml` | `ece4-as4` | ScriptEngine taskset packing with threaded OIFS |
| `ecearth3-as3.yml` | `ece3-as3` | Whole-node raw MPI allocation |
| `ecearth4-scriptengine.yml` | `ece4-scriptengine` | Direct ScriptEngine taskset packing plus remote execution settings |
| `toy-model.yml` | `toy-model` | Virtual node/process distribution for the standalone [Toy Model](toy-model.md) |

Case selection is made on the command line, not in YAML. All profile keys are validated strictly; unknown keys are rejected.

Profiles contain explicit resource/site inputs, visible objective weights and
**only intentional overrides** for other policy settings. Every shipped profile
exposes the same objective:

```yaml
balancing:
  tts: 0.5
  ets: auto
```

TTS controls candidate ranking and measured-winner selection; `ets: auto`
derives `1 - tts`, giving a 50/50 preference by default in every mode.
Keep these weights visible when preparing a study. Other balancing options,
`env`, `dev` and `scalability.members` may be omitted entirely. Omitted objective
values also use the same code defaults.
Code defaults are resolved and validated before any work; existing full profiles
remain supported. Nothing is inferred from other platform/experiment files to
fill these resource or site settings.

## Terminology

AutoLB uses these terms consistently:

| Term | Meaning |
| --- | --- |
| **rank** / **process** | One MPI process; recorded as `nproc` in measurements. |
| **thread** | An execution thread per MPI rank (typically OpenMP). |
| **core** | CPU core requested by a component; recorded as `ncores`. |
| **node** | Scheduler allocation unit containing `platform.cores_per_node` cores. |
| **member** | One AutoLB layout in a scalability or balancing phase; it is not necessarily a model ensemble member. |
| **iteration** | One optimize-and-validate cycle after scalability. |

```text
component cores = component MPI ranks × component_nthreads[component]
```

Unspecified components use one thread per MPI rank.

Every candidate must fit all declared fixed components and reserved cores into its requested nodes. Do not use core counts where a field expects ranks.

## Shared profile structure

The [Toy Model profile](toy-model.md) illustrates the shared allocation and
search settings:

```yaml
components:
  balanced: [comp1, comp2]
platform:
  cores_per_node: 112
packing_rules:
  layout: heterogeneous
  per_node:
    idle: 1
scalability:
  min_nodes: 4
  max_nodes: 20
balancing:
  tts: 0.5
  ets: auto
```

These resource values are examples, not defaults. Match the names, thread
counts, node capacity and packing to the selected integration.

## Optional overrides

All options below still exist. Add only the ones you intend to change:

```yaml
balancing:
  tts: 0.25
  iterations: 1
  optimizer_samples: 20000

env:
  modules: "site-python scientific-libraries"
```

Other balancing fields retain their defaults, including `ets = 1 - tts`.
Omit a section to use defaults; `null` is not an omission. Lists and resource
maps supplied by the user replace those values; AutoLB does not inject physical
components or merge in auxiliary ranks from a preset.

| Option | Default | Meaning / override |
| --- | --- | --- |
| `scalability.members` | `5` in every mode, capped by node-range size | Initial layouts. Explicit counts are never silently reduced. Implicit live studies require at least three node counts; standalone support comes from the CSV. |
| `balancing.members` | `3` | Candidate layouts proposed/measured per round. |
| `balancing.iterations` | `2` | Real validation rounds; changing this changes HPC work. |
| `balancing.method` | `function_fit` | Candidate generator: `function_fit` or `min_max` (exactly two balanced components). |
| `balancing.prediction_model` | `coupling_aware` | Shared elapsed-time/SYPD/CHSY prediction with historical normalized coupling floors. `ideal_bottleneck` reproduces the previous predictor and balance priority. Ignored by `min_max`. See the [Coupling-aware prediction](methodology.md#coupling-aware-performance-prediction). |
| `balancing.tts` | `0.5` in every mode and shipped profile | Throughput versus core-hour preference. Exposed in YAML because it changes the results. |
| `balancing.ets` | `auto` → `1 - tts` | Derived core-hour-efficiency weight. A conflicting explicit value is rejected. |
| `balancing.optimizer_samples` | `15000` | Internal search evaluations, not HPC simulations. |
| `balancing.optimizer_random_seed` | `42` | Reproducible search seed. |
| `balancing.minimum_candidate_rank_distance` | `0.05` | Relative rank separation from historical/selected layouts. |
| `balancing.balance_weight` | `0.0` | Additional balance preference; positive values also enforce target eligibility when possible. |
| `balancing.balance_target_sypd_ratio` | `0.9` | Useful-rate ratio diagnostic and local-transfer guidance; not a candidate priority with the default predictor. |
| `env.modules` | empty string | Explicit optional site modules; direct ScriptEngine does not use this field. |

Work-size defaults are shared by every mode: five scalability layouts, three
balancing candidates per round and two rounds. AS3 now also defaults to five
initial layouts; an existing explicit `members: 4` remains an override. The
loader uses an explicit case, never the YAML filename, for the remaining mode
policies such as output locations. Objective defaults are identical across modes.
Programmatic callers should use `ConfigManager.load_config(path, case="toy-model")` or
`resolve_case`; omitting `case` uses shared defaults (`tts=0.5`, five initial
points, generic output paths).

### Resolved configuration and provenance

Before execution, AutoLB saves complete resolved values and a
`config.provenance.yml` recording explicit/default/derived origins, input and
resolved checksums, code revision/dirty state, effective thread counts and work
size. The files are:

- Autosubmit 4: `out/autosubmit/config.yml`;
- Autosubmit 3: `out/as3/config.yml`;
- direct workflows: `config.resolved.yml` beside that study's graph/dataset;
- standalone: `config.resolved.yml` in the requested output directory.

Generated Autosubmit jobs, direct Lucia processing and direct final reporting
use the resolved copy. Editing the original profile does not silently change
queued job processing. Direct initialization prints the resolved study size;
normal direct execution prints it before starting.

Do not shorten or edit an active/historical study's input. The existing raw-YAML
and resolved-value digest guard remains: even equivalent reformatting can refuse
resume. New defaults apply to new studies; compatible resumes preserve and
check their snapshot rather than overwriting it. No existing CLI arguments or
profile paths are removed.

## Components

### `components.balanced`

**Type:** non-empty list of unique component names.

Only these components receive candidate rank changes. Names and supported
combinations depend on the integration. The Toy Model takes two generic
components; `min_max` also requires exactly two. EC-Earth profiles normally
balance OIFS and NEMO. The EC-Earth 4 cases can also balance OIFS alone for
atmosphere-only runs, with forcing and I/O kept fixed. A single balanced
component cannot use inter-component measured transfers.

### `components.unbalanced`

**Type:** list of unique component names, disjoint from `balanced`; omitted values default to an empty list.

These are present in accounting but are not optimized. In EC-Earth 4 profiles, give their fixed placement in `packing_rules`; in EC-Earth 3, use `fixed_processes` when the rank count is fixed by the experiment.

The profile must reflect the components the integration can launch and its measurement pipeline can report. Adding a name alone does not add a model or template integration.

(ec-earth-4-threading-and-node-packing)=
## Threads and node packing

### `component_nthreads`

**Type:** mapping of declared AutoLB component names to positive integer thread counts.

Keys must be the same names used in `components.balanced` or
`components.unbalanced`. Components not listed here default to one thread. The
value is used for core accounting and measurement validation. The adapter
must launch the same number of threads per rank if it runs a real model.

```yaml
component_nthreads:
  comp1: 4
  comp2: 1
```

The EC-Earth 4 adapters also pass these counts to their launch and Lucia
settings, translating component aliases where needed (e.g. `oifs` to
`OpenIFS`). The EC-Earth 3 adapter only supports one core per rank.

### `platform.cores_per_node`

**Type:** positive integer.

**Unit:** physical CPU cores per scheduler node.

**Shipped value:** `112`.

AutoLB uses this for all node requests and packing checks. Set it to the usable allocation capacity of the target partition, not the hardware's logical CPU count. For real runs, match the scheduler and model launcher. For the Toy Model, this is a virtual capacity.

### `packing_rules`

Required by `toy-model`, `balancer`, `ece4-as4` and `ece4-scriptengine`.
The raw-MPI case (`ece3-as3`) uses [fixed MPI processes](#ec-earth-3-fixed-mpi-processes)
instead. This example shows how to reserve auxiliary ranks and idle cores:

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

The maps may refer to declared components and the special names `idle` and `oasis`. Balanced components may not appear in either map because AutoLB changes their ranks. Component counts consume `component_nthreads[component]` cores per rank; unspecified components consume one core per rank.

The example uses the fixed components of the EC-Earth 4 profile. Other
integrations can use different declared unbalanced components; the Toy Model
has none. A packing is rejected if the full allocation does not fit.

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
| `members` | optional positive integer | Number of initial scalability layouts; default target is five in every mode, capped to the available node counts. |
| `min_nodes` | positive integer | Smallest node allocation in the scalability study. |
| `max_nodes` | positive integer | Largest node allocation and the maximum packing/search envelope. |

The node points include both endpoints and are evenly rounded across the interval. `members` must produce distinct integer node counts, so it cannot exceed `max_nodes - min_nodes + 1`.

Examples from the shipped profiles:

| Profile | Generated node counts |
| --- | --- |
| Toy Model and EC-Earth 4 + Autosubmit 4 | `4, 8, 12, 16, 20` |
| EC-Earth 3 + Autosubmit 3 | `4, 6, 7, 8, 10` |
| Direct ScriptEngine | `4, 5, 6, 7, 8` |

Increasing the envelope permits larger layouts but does not establish that the model scales reliably.

## Balancing and objective settings

```yaml
balancing:
  members: 3
  iterations: 2
  method: function_fit
  tts: 0.5
  ets: auto
  optimizer_samples: 15000
  optimizer_random_seed: 42
  minimum_candidate_rank_distance: 0.05
  balance_weight: 0.0
  balance_target_sypd_ratio: 0.9
```

### Work size

| Key | Type | Effect |
| --- | --- | --- |
| `members` | positive integer | Candidate layouts measured in each balancing iteration. It directly controls model work. |
| `iterations` | positive integer | Number of balancing cycles after the scalability study. It directly controls model work. |

The total layout count is `scalability.members + balancing.members × balancing.iterations`. See [User Guide](user-guide.md#choose-an-execution-mode).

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

### Balancing methods

The default remains `function_fit`. To use the historical two-component method:

```yaml
balancing:
  method: min_max
  tts: 0.5
  ets: auto
```

`min_max` requires **exactly two balanced components**; one or three-or-more
is a configuration error before execution. Auxiliary/unbalanced components do
not count toward this limit. It works in all shipped cases without curve fits or three-point measurement support.

Each member of the latest measured round can produce **one** successor, in
member order, without changing its node count or balanced core budget. The
highest mean coupling-cost component gives cores to the lowest. The first
step is half a node’s cores; later rounds reuse the recorded step of the
parent. Rejected transfers are halved down to one eighth of a node, subject to
rank and thread granularity. Without recorded step or packing metadata, AutoLB
uses the initial step or minimum feasible packing, respectively.

TTS/ETS selects the final measured winner, not which branch to extend.
There are no fitted predictions. Packing, history, rank distance and known
infeasible layouts still constrain proposals. Equal coupling costs provide
no direction. Direct workflows run partial batches and finalize when
no proposals remain; standalone returns the available proposals. Autosubmit's
fixed graph still requires a full batch. No global optimum is guaranteed.

### Candidate search

| Key | Type | Meaning |
| --- | --- | --- |
| `method` | `function_fit` or `min_max`; default `function_fit` | Choose fitted search or two-component coupling-wait transfers. |
| `optimizer_samples` | positive integer | Number of internal random rank allocations evaluated in the model search. It does **not** submit this many simulations. |
| `optimizer_random_seed` | integer | Seed for deterministic random sampling. Keep it fixed when comparing repeated searches. |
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

**Type:** optional string; default and shipped value: `""`.

Activate a Python environment containing AutoLB and Lucia Lite dependencies before running their jobs. Autosubmit loads this list only when it is non-empty; retain site-specific module names when needed. The environment loader itself needs Python and PyYAML. ESMValTool and NCO are not required.

Direct ScriptEngine ignores `env.modules` and uses `scriptengine.conda_prefix` on the remote host; the local AutoLB process needs its own prepared Python environment. See [User Guide](user-guide.md#install-autolb).

Older profiles may still contain `dev.toy_model` or
`balancing.local_refinement_steps`. These settings are ignored; remove them
when updating the profile. Lucia continues to use its normal post-processing mode.

### `balancing.refinement`

For direct workflows (`toy-model` and `ece4-scriptengine`) with `function_fit`, the default is `measured_transfer`:
fit the scalability data for the first balancing round, then propose fixed-resource
transfers using measured useful times. Set `fit` to run Fitter in every round.

## Direct ScriptEngine settings

Only `config/ecearth4-scriptengine.yml` has this section:

```yaml
scriptengine:
  remote_host: <hpc-host>
  # remote_user: <optional-login-name>
  # ssh_known_hosts_file: <local-known-hosts-file>
  conda_prefix: <remote-conda-or-micromamba-prefix>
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
    # export: "ALL,EC_force_cluster=ac"  # optional site-specific sbatch export
```

| Field | Type | Meaning |
| --- | --- | --- |
| `remote_host` | optional non-empty string | SSH host or alias. Omit for local execution. |
| `remote_user` | optional string | SSH login name. Omit it to use the SSH configuration/default user. |
| `ssh_known_hosts_file` | optional local path | Additional known-hosts file for strict SSH/SCP host verification. |
| `conda_prefix` | non-empty path | Remote Conda or micromamba environment containing the `se` executable. |
| `project_root` | non-empty path | Remote root of the already compiled EC-Earth 4 project. |
| `platform_file` | non-empty path | ScriptEngine platform YAML, relative to `project_root` or absolute. It must match the compiled platform and scheduler capacity. |
| `experiment_config` | non-empty path | Authoritative ScriptEngine experiment YAML, relative to `project_root` or absolute. AutoLB reads its run directory and `DTSTART`. |
| `output_local` | optional non-empty path; direct default `.out` | Local root for state and output artifacts. Relative paths are relative to the local AutoLB repository. |
| `output_remote` | optional non-empty path; direct default `.out` | Remote root for AutoLB-owned runtime copies. Relative paths are relative to `project_root`. |
| `runtime_dir` | non-empty path; default `scripts/runtime` | Remote ScriptEngine runtime source copied into isolated task runtimes. Relative paths are relative to `project_root`. |
| `slurm.account` | non-empty string | Scheduler account passed to ScriptEngine. |
| `slurm.qos` | non-empty string | Scheduler QoS passed to ScriptEngine. |
| `slurm.wallclock_min` | digits-only string | Wallclock limit in minutes. Quote it in YAML, for example `"120"`; `HH:MM` syntax is not accepted by the current validator. |
| `slurm.partition` | optional string | Optional Slurm partition selected by the site. |
| `slurm.export` | optional string | Optional value for Slurm's `--export` option, useful for site-specific scheduler routing. |
| `slurm.exclusive` | boolean; default `false` | Request whole-node exclusivity when supported by the target scheduler. Some sites enforce it at the partition level and reject the explicit flag. |

`--initialize` reads the authoritative experiment YAML, creates local state and the workflow graph, and does not submit a model simulation. The direct workflow stores an input digest; after changing the profile or authoritative experiment YAML, use a new `--state` path.

For local execution, omit `remote_host`, `remote_user`, `ssh_known_hosts_file`,
and `slurm`. Use absolute `project_root` and `conda_prefix` paths and a
ScriptEngine platform that supports local launch. Remote execution requires
`remote_host` and `slurm`.

## Configuration workflow

1. Start with the profile matching the selected case.
2. Set explicit resource/site values; add advanced overrides only intentionally. Keep node limits and scheduler account/QoS/wallclock explicit.
3. Validate by running a dry generation or direct initialization before model submission.
4. Inspect generated `packings/*.yml`: `allocated_cores` must equal `nodes × cores_per_node` for packing-based cases.
5. Keep the profile with the result. Candidate output and direct state include provenance; the profile records the allocation contract.

For operational commands, see the [mode-specific running guides](user-guide.md#choose-an-execution-mode).
