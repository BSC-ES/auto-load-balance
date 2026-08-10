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
Real candidate simulations
        ↓
Updated measurements
        ↓
Best measured configuration
```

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

The models are guides for candidate selection. They are not treated as a substitute for a model simulation.

Before the final fit, AutoLB identifies residual outliers. It can also exclude a scalability sample when every balanced component simultaneously shows a marked SYPD regression and CHSY increase. Exclusions are recorded in the optimization audit.

## 4. Candidate search and packing

AutoLB searches rank allocations across the full domain that can physically fit inside the configured maximum node count. It does not restrict the domain to ranks already observed in the scalability study.

For each internal candidate, it:

1. evaluates fitted component SYPD and CHSY;
2. rejects layouts that cannot be packed under the configured cores, threads, fixed components, and reserved cores;
3. prioritizes candidates that meet the configured predicted component-balance target;
4. excludes layouts that duplicate or are too close to a measured/selected rank allocation;
5. materializes a valid packing for the chosen candidates.

`optimizer_samples` controls the internal random search size, not the number of submitted model simulations. A fixed `optimizer_random_seed` makes that random sampling repeatable for identical inputs.

After balancing measurements exist, AutoLB may also propose local rank-transfer or same-resource balance-transfer candidates around the best measured layout. Their provenance is recorded in `candidates_<N>.yml`.

## 5. Time-to-solution and core-hour preference

Candidate and final measured layouts are ranked by normalized coupled metrics:

```text
score = tts × normalized SYPD
      + ets × (1 − normalized CHSY)
```

`ets` is derived as `1 - tts`. The score is normalized within the layouts being compared, so it is useful for ranking that run's alternatives rather than as an absolute efficiency quantity.

The component-balance ratio is always calculated. With the shipped `balance_weight: 0.0`, it guides candidate ordering but does not alter final selection. If `balance_weight` is greater than zero, AutoLB adds balance to the score and first considers measured layouts meeting `balance_target_sypd_ratio` when such layouts exist.

## 6. Validation and iteration

Each selected candidate is a real EC-Earth simulation. Lucia Lite measures it and AutoLB appends the result to the common dataset. The next balancing iteration fits all accumulated component measurements and proposes a new set of candidates.

Prediction-validation files compare the saved candidate predictions to measurements after candidates run. They report absolute errors, relative errors, MAPE, and ranking agreement where enough candidates are available. The final dashboard labels prediction quality as guidance only.

## 7. Final recommendation

At the end of the configured balancing iterations, AutoLB aggregates repeated chunks for each simulation and scores every measured coupled layout under the configured policy. The winner in `final_report.yml` is therefore a real observed configuration.

This distinction matters:

```text
Predicted candidate → useful hypothesis for the next run
Measured coupled layout → eligible final recommendation
```

## Scientific use and limits

- Use an experiment length and chunk schedule representative of the performance regime you care about.
- Treat a recommendation as valid for the measured model configuration, platform, compiler/runtime setup, and load pattern; rerun validation after meaningful changes.
- The current supported candidate generator optimizes exactly OIFS and NEMO.
- The shipped packing profiles target 112-core MareNostrum 5-style nodes.
- A higher balance ratio can reduce component mismatch, but it does not automatically maximize the configured TTS/ETS objective.

See [Configuration](configuration.md) for the settings that control each stage and [Results](results.md) for the evidence retained by a run.
