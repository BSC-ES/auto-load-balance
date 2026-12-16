# Configuration

Choose `--case` on the command line. Edit `conf/autolb.yml` in your workspace
or pass `--config PATH` relative to it. `init` creates a profile without running jobs:

```bash
autolb init ./study --case toy-model
```

**Try it offline:** {download}`YAML <quickstart-balancer.yml>` + {download}`CSV <quickstart-measurements.csv>` · [Run the example](user-guide.md#analyze-a-sample-csv)

[Complete profiles](#examples) · [Run a study](user-guide.md) · [Optimization](methodology.md) · <a href="_static/autolb.schema.json" download>JSON Schema</a>

## Required sections

Every profile needs `components`, `platform` and `scalability`. Add the sections below.

| Case | Also required | Input or execution |
|---|---|---|
| `balancer` | `packing_rules` | Existing CSV; no simulations |
| `toy-model` | `packing_rules`, `toy_model` | Synthetic curves |
| `ece3-as3` | `fixed_processes` **instead of** `packing_rules` | Autosubmit 3 |
| `ece4-as4` | `packing_rules` | Autosubmit 4 |
| `ece4-scriptengine` | `packing_rules`, `scriptengine` | Compiled EC-Earth 4 |

(optional-overrides)=
## Defaults and overrides

Omit optional keys to use their defaults. **Required** applies inside a selected section;
**—** means unset. A profile may override a default. Click any key for a permanent link.

**Example:** prefer throughput (75%) over core-hour efficiency (25%).

```yaml
balancing:
  tts: 0.75
```

## Components

Use unique names across both lists. A rank uses one core per thread.

@components.balanced Components whose MPI rank counts AutoLB varies.
@components.unbalanced Fixed components, e.g. XIOS.
@component_nthreads Threads per rank; positive, default **1** per declared component.
@fixed_processes AS3 only. Non-empty map of fixed components to non-negative MPI rank counts.

## Platform and packing

@platform.cores_per_node Physical cores per node, not MPI ranks.
@packing_rules.layout Use `heterogeneous`. Both labels currently use the same packer.
@packing_rules.per_node Fixed ranks on **each** node; `idle` reserves cores instead.
@packing_rules.once Fixed ranks **across the allocation**. No `idle`.

Counts must be non-negative. Use unbalanced component names or `oasis`; never reserve balanced ranks.
For example, `per_node: {xios: 1, idle: 1}` on four nodes reserves four XIOS ranks and four idle cores.

## Scalability study

@scalability.min_nodes First node count, inclusive.
@scalability.max_nodes Last node count and search ceiling. Must be ≥ minimum.
@scalability.members Initial layouts. Default capped at the number of distinct node counts.

Example: 4–20 nodes with five members samples **4, 8, 12, 16, 20**.
Explicit counts must fit the range. Live studies with implicit counts need at least three sizes.
For CSV analysis the measurements come from the dataset.

## Load balancing

### Study size

@balancing.members Candidate layouts per round, not MPI processes.
@balancing.iterations Balancing rounds after scalability.

Budget: initial layouts + members × rounds. Default: **{{budget}} layouts**.

### Balancing methods

@balancing.method Fit performance curves or transfer cores by measured coupling cost.
@balancing.prediction_model Include estimated coupling overhead or assume an ideal bottleneck.
@balancing.refinement Refit each round or redistribute cores after the first fit at fixed node counts.

| Setting | `function_fit` | `min_max` |
|---|---|---|
| Balanced components | One or more | Exactly two |
| Prediction model, samples, seed | Fitted search | Not used |
| Refinement | Direct runs only | Omit; `measured_transfer` is invalid |
| Rank distance | Filters candidates | Filters transfers |
| TTS / ETS | Search and winner | Winner, not transfer direction |

**Refinement defaults** for `function_fit`: `toy-model` → `{{toy-model}}`;
`ece4-scriptengine` → `{{ece4-scriptengine}}`. Autosubmit refits; standalone analyzes one dataset.

`min_max` keeps each branch at its initial node count. Direct runs may finish early;
Autosubmit needs a full batch. See [Methodology](methodology.md).

### Objective

@balancing.tts Throughput weight. `1` favors higher SYPD alone when balance weight is zero.
@balancing.ets Cost weight. `auto` derives `1 − tts`; explicit values must match. Lower CHSY wins on cost.
@balancing.balance_weight Blend component balance into the score. Zero leaves balance diagnostic only.
@balancing.balance_target_sypd_ratio Target slowest/fastest component SYPD. With positive balance weight, prefer qualifying measured layouts if any exist.

### Candidate search

@balancing.optimizer_samples Internal search samples, **not** submitted simulations.
@balancing.optimizer_random_seed Fix for repeatable sampling.
@balancing.minimum_candidate_rank_distance Minimum relative separation from measured and selected allocations. Exact duplicates remain excluded.

## Execution environment

@env.modules Space-separated modules for the generated environment. Empty means no extra modules.

### Toy Model

@toy_model.project_root Absolute checkout path on the execution host.
@toy_model.python Absolute Python executable on that host.
@toy_model.curves Map both component names to CSV curves relative to the checkout.
@toy_model.output_local Local output root.
@toy_model.output_remote Remote work root.

Use two generic names matching `[a-z][a-z0-9_]*`, not reserved or EC-Earth names.
Omit `fixed_processes` and `scriptengine`. Virtual nodes do not set the Slurm allocation.

### Direct ScriptEngine settings

@scriptengine.project_root Compiled model checkout on the execution host.
@scriptengine.conda_prefix Runtime environment on that host.
@scriptengine.platform_file ScriptEngine platform YAML.
@scriptengine.experiment_config Model experiment YAML, not the AutoLB profile.
@scriptengine.runtime_dir Runtime template directory relative to the checkout.
@scriptengine.output_local Local output root.
@scriptengine.output_remote Remote work root relative to the checkout.

For local runs use absolute checkout and environment paths. For remote runs use paths on the target host.

## Remote execution

For local execution omit SSH and Slurm settings. For remote execution set **both** `remote_host`
and `slurm` inside the same runner section. Prefix each key below with `toy_model.` or
`scriptengine.` (for example, `toy_model.slurm.account`).

### SSH

@runner.remote_host SSH hostname or alias.
@runner.remote_user Login name; otherwise use SSH defaults.
@runner.ssh_known_hosts_file Additional local known-hosts file.

### Slurm

@runner.slurm.account Allocation account.
@runner.slurm.qos Quality of service.
@runner.slurm.partition Scheduler partition.
@runner.slurm.wallclock_min Minutes as quoted digits, e.g. `"120"`.
@runner.slurm.export Environment export policy.
@runner.slurm.exclusive Request exclusive nodes only where supported.

## Validation and provenance

The schema checks structure; AutoLB also validates case rules and cross-field constraints.
Remove obsolete `dev.toy_model` and `balancing.local_refinement_steps`; neither changes execution.

Check `config.provenance.yml` for origins and checksums. Resolved profiles:

| Mode | Snapshot |
|---|---|
| Direct / CSV | `config.resolved.yml` in state / output directory |
| Autosubmit 3 / 4 | `out/as3/config.yml` / `out/autosubmit/config.yml` |

Do not edit an active study's profile: even reformatting can invalidate resume checks.

## Examples

Download a profile as `autolb.yml`. Run commands from the download directory.
Replace site values before use. `generate` previews Autosubmit workflows without `--write`.

````{tab-set}
```{tab-item} Toy Model
:sync: toy-model

Set both absolute paths. [Setup](toy-model.md) · {download}`Download YAML <../config/toy-model.yml>`

~~~bash
autolb run --case toy-model --config autolb.yml
~~~

~~~{literalinclude} ../config/toy-model.yml
:language: yaml
~~~
```
```{tab-item} Standalone CSV

{download}`Download YAML <quickstart-balancer.yml>` · {download}`Sample CSV <quickstart-measurements.csv>`

~~~bash
autolb run --case balancer --config autolb.yml --dataset quickstart-measurements.csv
~~~

~~~{literalinclude} quickstart-balancer.yml
:language: yaml
~~~
```
```{tab-item} Autosubmit 3

Check fixed ranks and cores per node. {download}`Download YAML <../config/ecearth3-as3.yml>`

~~~bash
autolb generate --case ece3-as3 --config autolb.yml --experiment-root /path/to/experiment
~~~

~~~{literalinclude} ../config/ecearth3-as3.yml
:language: yaml
~~~
```
```{tab-item} Autosubmit 4

Check threads and placement. {download}`Download YAML <../config/ecearth4-as4.yml>`

~~~bash
autolb generate --case ece4-as4 --config autolb.yml --experiment-root /path/to/experiment
~~~

~~~{literalinclude} ../config/ecearth4-as4.yml
:language: yaml
~~~
```
```{tab-item} ScriptEngine

Replace SSH, Slurm and model paths. `--initialize` prepares the study without submitting jobs.
{download}`Download YAML <../config/ecearth4-scriptengine.yml>`

~~~bash
autolb run --case ece4-scriptengine --config autolb.yml --initialize
~~~

~~~{literalinclude} ../config/ecearth4-scriptengine.yml
:language: yaml
~~~
```
````
