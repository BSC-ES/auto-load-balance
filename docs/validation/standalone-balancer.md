# Standalone balancer edge-case validation

## Reproduce

```bash
python -m scripts.validate_standalone_balancer --output-dir .out/standalone-validation
pytest -q tests/test_standalone_edge_cases.py
```

The study generates labelled CSVs, invokes the real `--case balancer` CLI, and
keeps inputs, configurations, CLI logs, analysis and `summary.json`. No model
jobs are submitted. Each source CSV is checked for changes.

The independent packing oracle enumerates every legal per-node rank split,
then joins splits with dynamic programming. It reserves XIOS, RNFM and idle
cores and requires every balanced component on every node. It does not call
the production packer. The objective oracle evaluates formulas and min/max
normalisation independently across the full feasible domain.

Two references separate failure classes:

1. **Model optimum:** same fitted parameters, independent exhaustive search.
   A gap here indicates an optimizer/packing/policy issue.
2. **Synthetic truth optimum:** known generating curves, independent exhaustive
   search. A gap with a correct model optimum indicates model misspecification.

The candidate policy prioritises layouts meeting the component-SYPD target,
then the TTS/ETS/balance objective. Previously measured layouts and insufficient
rank-distance changes are excluded. The measured winner is checked separately;
predictions and EDP cannot win over coupled measurements.

## Findings

Baseline proposals were feasible but often suboptimal. Unconditional packing
inflation changed the proposed ranks, cost and balance; rescoring only a small
proposal window also changed min/max normalisation. The largest demonstrated
model-objective gap was **0.924** for pure ETS. A fully measured finite domain
failed rather than returning a useful read-only report.

The standalone branch fixes these issues without changing Autosubmit proposal
packing:

- Exhaust rank grids of at most **20,000** combinations and normalise over all
  feasible layouts. Do not fill unused cores unconditionally.
- Explicitly label larger seeded searches **heuristic**, with no global-optimum
  guarantee. Their standalone adapter also retains the requested ranks.
- Return fewer/no proposals when a small novel domain is exhausted; retain the
  measured analysis and an explicit status.
- Reject malformed, incomplete, duplicate, non-finite, non-positive or
  insufficient measurements before output is written.
- Preserve at least three distinct ranks per component after outlier filtering.
- Represent exactly flat observations exactly; resolve measured ties by
  objective, higher SYPD, lower CHSY, then stable sample identity.
- Report fit parameters, support and relative SYPD RMS residuals. Residuals above
  10% are flagged, without implying that smaller residuals prove extrapolation.

| Synthetic case | Feasible layouts | Model objective gap after fixes | Interpretation |
| --- | ---: | ---: | --- |
| Asymmetric scaling | 80 | 0 | Matches truth optimum |
| Early saturation | 80 | 0 | Matches truth optimum |
| Flat curves and ties | 80 | 0 | Many equivalent optima; stable output |
| Bounded contention | 80 | 0 | Matches truth optimum |
| Post-peak decline | 80 | 0 | Truth gap 0.129; poor-fit warning |
| Multiple peaks | 80 | 0 | Truth gap 0.153; poor-fit warning |
| Sparse three-point sampling | 80 | 0 | Matches truth here; uncertainty remains |
| Deterministic 2% noise | 80 | 0 | Matches noiseless truth optimum here |
| Injected slowdown/cost outlier | 80 | 0 | Outlier excluded; truth optimum recovered |
| Four-thread packing boundaries | 32 | 0 | Matches independent packing oracle |
| Pure/near-pure TTS and ETS | 80 | 0 | Weight extremes preserved |
| Balance-only / unreachable target | 80 | 0 | Target priority/fallback preserved |
| Exhausted measured domain | 80 | N/A | Zero novel proposals; valid measured report |

A separate single-component CLI regression includes a genuine bounded-Amdahl
maximum inside the domain: 254 even rank counts, optimum **352 ranks**, and
measured points on both sides of the maximum.

Invalid-input tests cover empty/missing columns, missing coupled/components,
duplicates, NaN/Inf, zero/negative metrics, fractional ranks and two-point input.
Packing checks compare all legal allocations for one-, two- and four-thread
OIFS ranks against the independent node-split oracle.

## Real archived studies

The standalone CLI also ran against the preserved `abjb` CSVs and study
profiles, without modifying them. All three measured winners match the
completed studies:

| TTS/ETS | OIFS/NEMO ranks | SYPD | CHSY |
| --- | --- | ---: | ---: |
| 75/25 | 396/175 | 13.993 | 3016.838 |
| 50/50 | 212/141 | 8.644 | 2745.840 |
| 25/75 | 116/84 | 5.737 | 2292.374 |

Each real profile has 181,890 rank-grid combinations, so its candidate search
is explicitly heuristic. These runs validate compatibility and measured
selection, not the physical optimality of new predictions. Historical
Slurm-derived EDP remains historical; the CSVs were not rewritten with EAR.

## Remaining limits

Amdahl plus one contention term cannot represent arbitrary multiple peaks or
abrupt performance collapses. Those cases are now visibly poor fits, not
silently claimed successes. The measured winner remains correct in the study,
but proposed unmeasured layouts can still be wrong. A richer model would require
separate design and validation; this branch does not replace the fitting family.

Exhaustive search proves the fitted-model policy optimum only inside its finite
configured domain. Larger searches are heuristic. Neither result proves an
optimum of the actual coupled model, including coupling overhead, contention,
scientific configuration differences or scheduler variability.
