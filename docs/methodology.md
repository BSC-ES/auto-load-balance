# Methodology

Coupled components can spend time waiting at exchanges if they advance at
different rates. Giving a slow component more cores can improve throughput,
but it may cost more core-hours or deprive another component of resources.
AutoLB measures that trade-off rather than assuming equal component speeds are optimal.

```text
Measure scalability → Propose feasible layouts → Run and measure → Recommend
```

## Objectives and metrics

| Metric | Meaning | Role |
| --- | --- | --- |
| SYPD | Simulated years per wall-clock day | Higher throughput is better. |
| CHSY | Core-hours per simulated year | Lower resource cost is better. Includes balanced component cores, not auxiliary or idle cores. |
| Coupling cost | Lucia Lite's attributed coupling cost | Diagnostic; `min_max` also uses it to propose transfers. |
| Specific EDP | Energy × elapsed time / simulated years² | Reporting only; never used to select a winner. |

The TTS weight rewards higher coupled SYPD. The ETS weight rewards lower
coupled CHSY; `ets: auto` sets it to `1 − tts`. Scores use normalized metrics
from the relevant comparison set. Compare scores only under the same weights
and normalization. A CHSY improvement does not imply an energy saving.

### Energy accounting

When Slurm accounting is available, AutoLB reads `ConsumedEnergyRaw` (joules) and `ElapsedRaw` (seconds) from
the same successful Slurm allocation record using `sacct -X`. It never adds
job steps or multiplies energy by the node count. The record must match
the expected nodes and one simulation interval with an explicit duration
in 365-day simulated years. Energy and time are both normalized by that
duration: `EDP = energy × elapsed / simulated_years²` (J s / simulated year²).
For distinct chunks, sum energy, elapsed time and simulated duration before
normalizing. Do not compare results with different accounting boundaries.

If accounting is disabled, delayed, ambiguous or incomplete, or reports
zero energy, EDP is `N/A` without affecting SYPD or CHSY. This metric covers
the accounted allocation, including job overhead, not component or facility
energy. Synthetic runs never report physical EDP.

## How layouts are proposed

| Mode | Proposal strategy |
| --- | --- |
| Direct workflows (`toy-model`, `ece4-scriptengine`), default `function_fit` | Fit the scalability measurements for the first round. Later rounds use measured useful times to propose proportional core transfers at fixed node counts, without predicting performance again. |
| Autosubmit, default `function_fit` | Fit and search globally each round. |
| Standalone `function_fit` | Analyze existing measurements; search exhaustively on small rank grids and sample larger ones. Proposals are not run. |
| `min_max` | Fit-free transfers based on measured coupling cost, for exactly two balanced components. |

Packing checks enforce the selected integration's resource rules. In direct workflows,
both `min_max` and measured refinement run the available transfers when a round
is short and report the best measured layout if no novel feasible transfer remains. See [Configuration](configuration.md#balancing-methods) for controls.

### Coupling-aware performance prediction

Fitter estimates each component's useful throughput from its MPI ranks using an
Amdahl-style curve with contention. It converts throughput to useful seconds
per simulated day and adds a component-specific overhead floor estimated from
previous waiting, interpolation, and sending measurements. Fit exclusions are
not used to calibrate these floors.

```text
coupled elapsed = max(useful seconds + overhead floor) across components
coupled SYPD    = 86400 / (365 × coupled elapsed)
coupled CHSY    = 24 × balanced cores / coupled SYPD
```

The floor is empirical, not a physical communication constant. Missing timing
support can leave a zero-overhead assumption; that is not evidence of zero
coupling cost. `ideal_bottleneck` retains the historical predictor for
reproduction. Predictions prioritize tests; they are not final results.

## What the recommendation means

AutoLB recommends a **measured** configuration, including a scalability layout
if none of the new tests beats it under the chosen objective. It does not
establish a global optimum, scientific equivalence, or transferability to
another workload or machine. Use a representative experiment and validate the
selected layout before production. Abrupt scaling regressions or multiple
peaks can make the fitted curves unreliable; check the reported fit diagnostics
and compare predictions with new measurements. See [Understanding results](user-guide.md#understanding-results).
