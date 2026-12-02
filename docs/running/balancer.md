# Standalone balancer

Use `balancer` to analyze an AutoLB/Lucia measurement CSV without submitting simulations. It identifies the best measured coupled layout and writes feasible proposals. The default `function_fit` fits performance models; `min_max` uses measured coupling-cost transfers.

## Use this mode

Use it to:

- inspect the best measured layout under a different TTS/ETS preference;
- produce new, packable candidate proposals without altering the original dataset;
- inspect excluded fit outliers and physical rank ranges;
- use AutoLB output in a separate performance-analysis workflow.

It does **not** run ScriptEngine, Autosubmit, Slurm, or Lucia Lite.

## Input requirements

The dataset must be a CSV compatible with AutoLB's `measurements.csv`. At minimum it needs complete component and coupled rows with the fields used by model fitting and final selection:

```text
phase, iteration, member, chunk, component_name,
nproc, sypd, chsy
```

A full AutoLB dataset also contains `nthreads`, `ncores`, `cpl_cost`, `packing`, and Lucia timing fields. The function-fit path requires at least three distinct measured rank values for each balanced component. It also requires coupled rows to identify the best measured configuration.

The current standalone balancer uses the EC-Earth 4 packing code. Give it a profile with `component_nthreads` and `packing_rules`, such as `config/ecearth4-as4.yml` or `config/ecearth4-scriptengine.yml`; the raw-MPI EC-Earth 3 profile is not suitable for this command.

For a fit-free, two-component alternative, set `balancing.method: min_max`.
It needs one complete measured layout and component `cpl_cost` values, not
three distinct ranks. Predictions are N/A and fit metadata is empty. It may
return fewer/no proposals when costs tie or its halving search finds no novel
feasible transfers. See [Balancing methods](../configuration.md#balancing-methods).

## Run

To try this mode without a model or HPC access, use the bundled synthetic
`docs/quickstart-measurements.csv` as `--dataset`.

From the AutoLB repository root:

```bash
python -m src.cli.run_balancer \
  --case balancer \
  --config config/ecearth4-as4.yml \
  --dataset <PATH_TO_MEASUREMENTS>/measurements.csv \
  --output-dir <ANALYSIS_OUTPUT>
```

For example, keep analysis separate from the source data:

```bash
python -m src.cli.run_balancer \
  --case balancer \
  --config config/ecearth4-as4.yml \
  --dataset <STUDY_OUTPUT>/measurements.csv \
  --output-dir <STUDY_OUTPUT>/balancer-analysis
```

The command writes:

```text
<ANALYSIS_OUTPUT>/analysis.yml
```

It reads but does not modify the dataset. The output includes its SHA-256 digest.

## Interpret the output

`analysis.yml` contains:

- `best_measured`: the highest-scoring **measured** coupled sample under the profile's selection policy;
- `candidates`: packable **proposed** layouts that could be validated in a future model run;
- `physical_rank_ranges`: the search limits implied by the selected profile and packing rules;
- `excluded_fit_outliers` and `outlier_filter_status`: fit exclusions and sparse-data safeguards;
- `fit_models` and `fit_validation`: fitted parameters, support and relative RMS residuals;
- `candidate_search`: exhaustive/heuristic method, finite-domain status and optimality limits;
- `balance_policy` and `selection_policy`: the objective and balance settings used;
- `dataset_sha256`: identity of the input data.

For `function_fit`, rank grids up to 20,000 combinations are searched exhaustively. The first proposal
is optimal for the **fitted model** under the configured balance-target and
novelty policy. Larger seeded searches are explicitly heuristic. Unused cores
are not filled automatically: doing so can worsen cost or balance. An exhausted
small domain returns fewer/no proposals and retains the measured report.

Poor fits are flagged; arbitrary multiple peaks or abrupt regressions need a
richer model and measured validation. See the reproducible
[edge-case study](../validation/standalone-balancer.md).

A candidate becomes eligible for final selection only after it has been run and added to the measurement dataset. See [Results](../results.md#measured-versus-predicted-information).
