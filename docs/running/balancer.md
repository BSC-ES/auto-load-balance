# Standalone balancer

Use case `balancer` to analyze an existing AutoLB/Lucia measurement CSV without submitting any simulations. It fits the configured component models, identifies the best measured coupled layout, and writes predicted next layouts for independent review.

## When to use it

Use this mode when you already have measurements from a completed or partial study and want to:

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

The current standalone balancer uses the EC-Earth 4 packing code. Give it a profile with both `configuration` and `packing_rules`, such as `config/ecearth4-as4.yml` or `config/ecearth4-scriptengine.yml`; the raw-MPI EC-Earth 3 profile is not suitable for this command.

## Run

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

It reads the dataset but does not modify it. The output includes a SHA-256 digest of the input dataset for provenance.

## Interpret the output

`analysis.yml` contains:

- `best_measured`: the highest-scoring **measured** coupled sample under the profile's selection policy;
- `candidates`: packable **predicted** layouts that could be validated in a future model run;
- `physical_rank_ranges`: the search limits implied by the selected profile and packing rules;
- `excluded_fit_outliers`: measurements excluded from component fitting;
- `balance_policy` and `selection_policy`: the objective and balance settings used;
- `dataset_sha256`: identity of the input data.

A proposed candidate is not a final recommendation until it has been run and appended to a measurement dataset. See [Results](../results.md#measured-versus-predicted-information).
