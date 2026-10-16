# Methodology

AutoLB addresses resource imbalance in a coupled MPMD model. If one coupled component advances more slowly than another, the faster component can spend time waiting at coupling exchanges. Assigning more ranks to the slow component can improve coupled throughput, but it can also increase core-hour use or reduce the resources available to another component.

AutoLB treats that allocation as an experimental performance problem:

```text
Initial scalability measurements
        ↓
Lucia Lite metrics
        ↓
Component performance fits
        ↓
Feasible candidate search
        ↓
Candidate simulations
        ↓
Updated measurements
        ↓
Best measured configuration
```

The diagram and fitted-search details below describe the default
`balancing.method: function_fit`. The alternative `min_max` skips curve fits
and uses measured coupling-cost transfers between exactly two components.
Both paths validate packing and select only measured winners; EDP remains
reporting-only. See [Balancing methods](configuration.md#balancing-methods).

## 1. Initial scalability measurements

AutoLB first creates `scalability.members` layouts spanning `scalability.min_nodes` through `scalability.max_nodes`. For EC-Earth 4, each layout is packed with the configured OIFS threads, fixed components, and reserved cores. For EC-Earth 3, it is a whole-node raw-MPI allocation with configured fixed ranks.

The resulting measurements give the optimizer different OIFS and NEMO rank points. The current function-fit path needs at least three distinct rank measurements for each balanced component.

## 2. Performance metrics

Lucia Lite analyzes model coupling timelines for each completed chunk. AutoLB records component and coupled rows in `measurements.csv`.

| Metric | Meaning | Direction |
| --- | --- | --- |
| **SYPD** | Simulated years per elapsed day | higher is better |
| **CHSY** | Core-hours per simulated year | lower is better |
| **Coupling cost** | Lucia Lite's percentage of coupled execution cost attributed to coupling | lower generally indicates less coupling overhead |
| **Component SYPD balance** | `min(component SYPD) / max(component SYPD)` | closer to 1 means more equal component progress |

SYPD measures throughput. CHSY is a core-hour efficiency metric and is used by AutoLB as its energy-to-solution proxy; it is not a direct electrical energy measurement.

### Energy-delay product: reporting only

When EAR reports attributable batch-allocation energy, AutoLB derives a coupled, work-normalized energy-delay product (EDP):

```text
specific energy = joules / simulated year
specific delay  = elapsed seconds / simulated year
EDP             = specific energy × specific delay
```

The unit is `J s / simulated_year²`; lower is better. EDP is reported only. It does not enter candidate prediction, candidate ranking, the TTS/ETS objective, or final selection. If EAR energy cannot be attributed to a Lucia chunk, AutoLB records `N/A` and continues normally.

EDP complements SYPD and CHSY because it uses measured joules and delay together. It is not equivalent to CHSY: `CHSY × (24 / SYPD)` is a core-hour-delay proxy, not electrical energy. On MN5, AutoLB queries `module load ear/ear; eacct -j JOB_ID -m -c no_file` and reads only the aggregate `JOB_ID-sb` record. `ENERGY(J)` is already summed over allocated nodes; numbered steps overlap it and must not be added. `TIME(s)` is EAR's average monitored node runtime. Simulated duration comes from the explicit schedule (Gregorian days divided by 365), never runtime times SYPD. Missing/partial records produce `N/A` without a Slurm-energy fallback. Exclusive allocations avoid attributing another job's node energy. EAR node energy is not facility energy or a per-component measurement. Historical Slurm CSV records remain readable with their original source.

Raw EDP compares the operational cost of advancing a simulated year, but different resolutions or scientific configurations are not equivalent workloads. To compare optimization benefit across independent experiments, use a fixed measured baseline in each experiment and calculate `EDP_baseline / EDP_candidate`. AutoLB does not yet choose or store such a baseline automatically.

Sources: [Laros et al., *Energy Delay Product*](https://doi.org/10.1007/978-1-4471-4492-2_8); [Patrou et al., speedup-energy-delay for HPC](https://arxiv.org/html/2505.21758v1); [EAR accounting documentation](https://github.com/eas4dc/EAR/tree/master/doc).

## 3. Component scalability models

For each balanced component, AutoLB fits:

- SYPD with an Amdahl-style curve with a contention term:

  ```text
                  ymax
  SYPD(n) = ───────────────────────────────
            (1 − p) + p/n + c × (n − 1)
  ```

  where `n` is MPI ranks, `p` is the fitted parallel fraction, and `c` represents fitted contention;

- CHSY with an exponential curve:

  ```text
  CHSY(n) = a × exp(b × n)
  ```

Useful-speed fits guide candidate selection; simulations remain necessary.
With the default `prediction_model: coupling_aware`, the CHSY exponential is
retained for residual filtering only. Useful component CHSY is instead
`component_cores × 24 / useful_SYPD`; coupled CHSY charges all balanced cores
over one predicted coupled interval. See the [coupling-aware prediction
section](../README.md#coupling-aware-performance-prediction) for calibration,
normalized units, missing-timing behavior and limitations.

Before the final fit, AutoLB identifies residual outliers. It can also exclude a scalability sample when every balanced component simultaneously shows a marked SYPD regression and CHSY increase. Exclusions are recorded in the optimization audit.

## 4. Candidate generation and packing

At each balancing iteration, AutoLB combines measured observations, fitted component models, and the backend packing rules to generate the next layouts. The active candidate generator produces three kinds of proposals:

```text
measured balancing rows
        ↓
  ┌───────────────┬──────────────────┬──────────────┐
  │ balance        │ local refinement  │ global       │
  │ transfer       │                  │ search       │
  └───────────────┴──────────────────┴──────────────┘
        ↓
backend packing, predicted scoring, spacing and selection
        ↓
model simulations
```

The strategies are combined before final candidate selection. A refinement proposal is not automatically preferred over a global-search proposal; all valid packed proposals are scored with the same predicted TTS/ETS policy.

The activation criteria are:

| Strategy | Activated when | Decision basis |
| --- | --- | --- |
| `global_search` | Every balancing iteration | Fitted models and the full physically packable rank domain. |
| `local_refinement` | Complete balancing measurements exist and the best measured balancing layout is below `balance_target_sypd_ratio` | Measured component SYPD identifies the bottleneck and donor. |
| `balance_transfer` | The `local_refinement` condition applies, the case is EC-Earth 4, and there are exactly two balanced components | Same-node/resource-preserving transfers are evaluated with fitted models. |

In a fresh workflow, the first balancing iteration normally has only `global_search` proposals because no balancing layout has been measured yet. In later iterations, refinement proposals are added when their conditions are met. `balance_weight` changes candidate scoring but does not enable or disable a strategy; `local_refinement_steps` controls the second transfer size once local refinement is active.

### Global search

Global search spans the full rank domain that can physically fit inside `scalability.max_nodes`. The domain is independent of the ranks already observed in the scalability study. The search always evaluates packable boundary allocations and fills the remaining search budget with deterministic random samples controlled by `optimizer_samples` and `optimizer_random_seed`.

For each rank map, AutoLB predicts:

- coupled elapsed time as `max(useful_time_i + historical_overhead_floor_i)`, normalized per simulated day;
- coupled SYPD from that elapsed time, and CHSY as `balanced_cores × 24 / coupled_SYPD`;
- component balance as `min(useful component SYPD) / max(useful component SYPD)`.

It ranks the sampled maps with the predicted coupled TTS/ETS score and keeps rank-distinct maps. Useful-rate balance does not override this ordering with the default predictor. The historical `ideal_bottleneck` option restores minimum-component SYPD, summed exponential CHSY and balance-target priority. If historical-layout and packing filters leave too few candidates, selection expands its deterministic ranked window until it finds enough candidates or exhausts the complete sample budget. `optimizer_samples` is the number of internal allocations evaluated; it is not the number of submitted simulations.

### Local refinement

Local refinement is a measured-data-driven transfer around the best measured balancing layout. It is attempted only when complete balancing measurements exist and the incumbent's measured component-SYPD balance is below `balance_target_sypd_ratio`.

The procedure is:

1. select the measured balancing layout with the highest current measured objective;
2. identify the bottleneck component with the lowest measured SYPD and the donor component with the highest measured SYPD;
3. transfer resources from the donor to the bottleneck;
4. test transfer sizes `1` and `local_refinement_steps`;
5. pass the resulting rank maps through the normal packing and spacing filters.

Transfers preserve the resource quantum. For EC-Earth 4, a component rank costs `component_nthreads[component]` cores, with unspecified components using one core. The transfer therefore uses the least common multiple of the component costs: for four OIFS threads and one NEMO thread, one transfer unit adds one OIFS rank and removes four NEMO ranks, or the reverse. EC-Earth 3 uses one core per rank.

`local_refinement_steps` is a second transfer size, not the number of intermediate steps to test. A value of `5` therefore tests one transfer unit and a five-unit transfer. The strategy does not perform an exhaustive line search. Candidates record `strategy: local_refinement` and the measured iteration/member used as `refinement_source`.

### Same-resource balance transfer

The `balance_transfer` strategy is used only for EC-Earth 4 with two balanced components. It starts from the same type of measured incumbent and keeps its node count and idle-core count fixed. It enumerates resource-preserving transfers from the faster component to the bottleneck, validates each packing, and evaluates predicted component balance.

If a trial reaches the configured balance target, the first such trial is the pivot. Otherwise, the trial with the highest predicted balance is the pivot. AutoLB emits the one-unit transfer, a midpoint when available, and the pivot. These candidates record `strategy: balance_transfer`, `balance_step`, `balance_target`, and `fixed_nodes`. This strategy is not used by the EC-Earth 3 raw-MPI adapter.

### Backend packing and candidate selection

Rank maps are converted to backend-specific allocations before they are scored again:

- **EC-Earth 4:** ordinary global-search and local-refinement maps receive a minimum feasible node packing, then remaining usable cores are filled proportionally between OIFS and NEMO. A `balance_transfer` map keeps the incumbent node count fixed.
- **EC-Earth 3:** the raw-MPI adapter derives a whole-node request after adding `fixed_processes`; it does not create ScriptEngine taskset groups.

Packing failures, rank upper bounds, duplicate packed layouts, historical layouts, and layouts closer than `minimum_candidate_rank_distance` are rejected. The remaining candidates are ordered by predicted coupled score. The default coupling-aware predictor does not give priority to useful-rate balance targets; that priority is retained only by the historical predictor. AutoLB writes the selected `balancing.members` proposals and their strategy metadata to `candidates_<N>.yml` and the audit file.

## 5. Time-to-solution and core-hour preference

Candidate and final measured layouts are ranked by normalized coupled metrics:

```text
score = tts × normalized SYPD
      + ets × (1 − normalized CHSY)
```

`ets` is derived as `1 - tts`. The score ranks alternatives in that run; it is not an absolute efficiency measure.

The component-balance ratio is always calculated. With the shipped `balance_weight: 0.0`, it remains diagnostic and can guide local-transfer generation, but does not override coupled-score candidate ordering or final selection. If `balance_weight` is greater than zero, AutoLB adds balance to the score and first considers measured layouts meeting `balance_target_sypd_ratio` when such layouts exist.

## 6. Validation and iteration

AutoLB runs each selected candidate as an EC-Earth simulation. Lucia Lite measures it and AutoLB appends the result to the common dataset. The next balancing iteration fits all accumulated component measurements and proposes a new set of candidates.

Prediction-validation files compare saved predictions with measurements. They report absolute and relative errors, MAPE, and ranking agreement when enough candidates are available. Prediction quality does not select the final winner.

## 7. Final recommendation

At the end of the balancing iterations, AutoLB averages repeated chunks and scores every measured coupled layout under the configured policy. The winner in `final_report.yml` is a measured configuration.

Final selection:

```text
Predicted candidate → proposal for validation
Measured coupled layout → eligible final recommendation
```

## Scientific use and limits

- Use an experiment length and chunk schedule representative of the target workload.
- A recommendation applies to the measured model configuration, platform, compiler/runtime setup, and load pattern. Rerun validation after meaningful changes.
- The current supported candidate generator optimizes exactly OIFS and NEMO.
- The shipped packing profiles target 112-core MareNostrum 5-style nodes.
- A higher balance ratio can reduce component mismatch, but it does not automatically maximize the configured TTS/ETS objective.

See [Configuration](configuration.md) for the settings that control each stage and [Results](results.md) for the evidence retained by a run.
