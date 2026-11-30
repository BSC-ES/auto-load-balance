# Understanding results

AutoLB separates measured observations from model proposals. Use the final report, measurement CSV, and packing files.

## Where results are written

| Mode | Main output location |
| --- | --- |
| `ece4-as4` | `<EXPERIMENT_ROOT>/auto_lb_workflow/out/` |
| `ece3-as3` | `<EXPERIMENT_ROOT>/auto_lb_workflow/out/` |
| `ece4-scriptengine` | Directory derived from the chosen state path; by default `.out/scriptengine/state/` |
| `balancer` | The `--output-dir` supplied on the command line |

The exact direct ScriptEngine state directory is `<state-file parent>/<state-file stem>/`. For example, `results/study-a.json` writes workflow artifacts below `results/study-a/`.

## Primary files

1. **`final_report.yml`** — machine-readable final recommendation, selection settings, every measured coupled configuration, and prediction-quality summaries.
2. **`final_report.png` / `.svg`** — visual dashboard. The selected measured layout is marked **WINNER**. Large reports have continuation pages; `final_report.pdf` contains the complete report and `final_report_pages.json` lists the current PNG/SVG pages.
3. **`final_load_distribution.yml`** — node groups for the selected EC-Earth 4 taskset packing.
4. **`measurements.csv`** — underlying Lucia Lite data for each measured component and coupled row.

## Measured versus predicted information

| Artifact or field | Status | How to use it |
| --- | --- | --- |
| `measurements.csv` | **Measured** | Primary source for scientific/performance analysis. Every row comes from Lucia Lite post-processing of a completed model chunk. |
| `final_report.yml` → `best_measured` | **Measured** | Final recommendation. It is always selected from measured coupled rows. |
| `final_report.yml` → `candidates` | **Measured** | Historical coupled samples evaluated for final selection; despite the key name, these are actual observations. |
| `candidates_<N>.yml` → `predictions` | **Predicted** | Per-component and coupled SYPD/CHSY estimates used to choose layouts for validation. Current candidate files leave predicted coupling cost as `null`. |
| `lb_audit_<N>.yml` | **Derived/predicted** | Fit and candidate-generation record; audit detail differs by integration. |
| `prediction_validation_<N>.yml` | **Comparison** | Prediction-versus-measurement errors after candidate simulations complete. Coupling-cost measurements are retained, but their error is empty when the source candidate had no coupling-cost prediction. |
| standalone `analysis.yml` → `candidates` | **Predicted** | Read-only proposals; they have not been validated by that command. |


## Measurement dataset

`measurements.csv` accumulates Lucia Lite rows. Its row identity is:

```text
phase + iteration + member + chunk + component_name
```

Reprocessing a matching identity replaces that row rather than appending a duplicate. Component aliases are normalized, for example OpenIFS/ATMIFS becomes `oifs` and OceanX becomes `nemo`.

### Columns

| Column | Meaning | Unit / type |
| --- | --- | --- |
| `phase` | `scalability` or `balancing` | text |
| `iteration` | Scalability uses `1`; balancing starts at `1` | integer-like text |
| `member` | AutoLB layout number within the phase/iteration | integer-like text |
| `chunk` | Model chunk/leg analyzed by Lucia Lite | integer-like text |
| `packing` | Path to the allocation file used for the layout | path |
| `component_name` | Component (`oifs`, `nemo`, fixed component if reported, or `coupled`) | text |
| `nproc` | MPI ranks | count |
| `nthreads` | Threads per MPI rank | count |
| `ncores` | `nproc × nthreads` | CPU cores |
| `number_ts` | Coupling steps analyzed | count |
| `exec_time` | Useful component/coupled execution time | seconds |
| `waiting_time` | Accumulated coupling waiting time | seconds |
| `interpo_time` | Accumulated interpolation time | seconds |
| `sending_time` | Accumulated coupling-send time | seconds |
| `sypd` | Simulated years per elapsed day | simulated years/day |
| `chsy` | Core-hours per simulated year | core-hours/simulated year |
| `cpl_cost` | Coupling-cost contribution; coupled row is total coupling cost | percent |
| `slurm_job_id` | Slurm job used for an attributable energy observation | text; coupled row only |
| `slurm_elapsed_seconds` | Legacy Slurm elapsed time; empty for EAR records | seconds; coupled row only |
| `energy_elapsed_seconds` | Runtime reported by the energy source (EAR: average node runtime) | seconds; coupled row only |
| `energy_nodes` | Nodes covered by the EAR batch record | count; coupled row only |
| `simulated_years` | Explicit simulated duration, in 365-day years | coupled row only |
| `simulated_years_source` | Explicit interval or historical runtime inference | text; coupled row only |
| `energy_joules` | EAR-reported allocated-node energy | joules; coupled row only |
| `energy_source` | Energy-accounting source | `ear_eacct` (legacy: `slurm_sacct`); coupled row only |
| `energy_scope` | Accounting boundary | `ear_sbatch_node_total` (legacy: `slurm_job_total`); coupled row only |
| `energy_joules_per_simulated_year` | Measured energy normalized by simulated work | J/simulated year; coupled row only |
| `delay_seconds_per_simulated_year` | Measured elapsed time normalized by simulated work | s/simulated year; coupled row only |
| `edp_joule_seconds_per_simulated_year_squared` | Specific energy-delay product | J s/simulated year²; coupled row only |
| `edp_status` | `available` or the reason for `N/A` | text; coupled row only |

A `coupled` row summarizes the concurrently coupled model. It is the row used for final TTS/ETS selection. Component rows are used to fit scalability models and calculate the component-SYPD balance ratio. EDP is attached to coupled rows only and never participates in selection.

If a simulation has several chunks, `measurements.csv` retains one row per chunk. The final report averages `sypd`, `chsy`, and `cpl_cost` across chunks for the same phase, iteration, member, and component before selecting the winner.

## Allocation and workflow artifacts

| Artifact | Contents |
| --- | --- |
| `packings/*.yml` | Nodes, ScriptEngine taskset `groups` where applicable, per-component `ranks`, `cores`, `idle_cores`, `processors`, and `allocated_cores`. |
| `final_load_distribution.yml` | Only the selected packing's `nodes` and taskset groups; use this as the concise EC-Earth 4 allocation record. |
| `candidates_<N>.yml` | Members selected for validation in balancing iteration `N`: strategy (such as `global_search`, `balance_transfer`, or `min_max`; archived results may contain `local_refinement`), final packed rank map, nodes, packing path, predicted metrics, predicted score, predicted component balance, and refinement provenance when present. |
| `lb_audit_<N>.yml` | Candidate-generation record. Autosubmit output includes fit parameters, excluded outliers, candidate details, and the generated job file; direct ScriptEngine output records case, sample count, exclusions, and candidate count. |
| `prediction_validation_<N>.yml` | For every candidate and component, predicted and measured SYPD/CHSY/coupling cost, absolute and relative error, plus metric MAPE and member-rank comparison when enough measurements exist. |
| `diagnostics_<N>.png` / `.svg` | Component fit curves, measured points, proposed candidates, random-search Pareto view, allocation view, and measured workflow dashboard. |
| `final_report.png` / `.svg` | Final dashboard containing all measured phases and the selected winner. It also explains prediction-quality MAPE and whether predicted/measured coupled-SYPD winners match. |

### Dashboard layout

Final reports and iteration diagnostics size cards from their text, wrap wide
stages into continuation rows, and adapt fit panels to the balanced components.
Long identifiers, provenance and prediction-quality notes wrap rather than
squeezing the plots or extending beyond the canvas. Sparse member numbers and
seeded iterations retain their identities.

Large workflows are paginated at readable font sizes instead of producing an
unbounded raster image. The first page keeps the usual name, for example
`final_report.png`; later pages are `final_report_page_2.png` / `.svg`, and so on.
`final_report.pdf` contains all pages. Use `final_report_pages.json` to identify
the current page set if regenerating into a directory with older plot files.
The same naming applies to `diagnostics_<N>`. Pagination affects presentation
only, not measurements, objective values or the selected winner.

### Packing files

A packing file records the allocation actually requested by AutoLB. For EC-Earth 4 it has compact taskset groups such as:

```yaml
nodes: 8
groups:
  - {nodes: 1, nemo: 9, oifs: 25, rnfm: 1, xios: 1}
  - {nodes: 7, nemo: 10, oifs: 25, xios: 1}
ranks:
  oifs: 200
  nemo: 79
  xios: 8
  rnfm: 1
cores:
  oifs: 800
  nemo: 79
  xios: 8
  rnfm: 1
idle_cores: 8
```

The exact groups vary by allocation. For an EC-Earth 3 raw-MPI packing, `groups` is empty and `fixed_processes` records ranks that are not optimized. When the EC-Earth 3 ocean decomposition changes a requested NEMO count, the file may include both `requested_ranks` and the measured-effective `ranks`.

## Final report fields

`final_report.yml` contains:

| Field | Meaning |
| --- | --- |
| `selection_policy` | `tts`, derived `ets`, candidate balance target, and minimum rank distance. |
| `best_measured` | The selected coupled row, including phase/iteration/member/chunk, packing, ranks/cores from its measurement, measured SYPD/CHSY/coupling cost, objective, and balance information. |
| `balance` | Component-balance definition, target, whether balance was enforced, and whether eligible measured layouts existed. |
| `candidates` | All coupled measurements considered by final selection, with their derived objective and balance fields. |
| `diagnostics` | Path to the final dashboard. |
| `load_distribution` | Path to the selected taskset group file. |
| `prediction_validation` | Per-iteration paths and validation summaries. |
| `prediction_quality` | Per-iteration MAPE, rank comparison, candidate-search settings, and `match`, `differs`, or `unavailable` coupled-SYPD winner status. |
| `energy_delay_product` | Measured specific EDP availability, unit, selected-layout value/status, and an explicit statement that EDP is reporting-only. |

The final objective is calculated within the available measured coupled comparison set. A high objective means the configured TTS/ETS preference favored that measured layout over the other measured layouts; it is not an absolute physical efficiency scale. EDP is separate from this objective.

## Mode-specific supporting artifacts

### Autosubmit 4

```text
out/autosubmit/
├── manifest.yml
├── jobs_<EXPID>.yml
├── packings/
└── templates/
```

`manifest.yml` maps planned task names to phase, iteration, member, nodes, packing, runtime name, and initial allocation. `out/logs/` contains copied Lucia input/output material from post-processing; `lb_log_<N>.out` captures each local AutoLB optimization job.

### Autosubmit 3

```text
out/as3/
├── packings/
└── templates/
```

The generated templates contain the raw OIFS/NEMO rank exports for each AutoLB simulation. `out/logs/` and the common results files have the same roles as in Autosubmit 4.

### Direct ScriptEngine

```text
<STATE.json>                  # chosen with --state
<STATE_STEM>/
├── workflow.dot / workflow.svg
├── inputs/
├── artifacts/
└── [common result artifacts]
```

The JSON state records job dependencies, status, attempt count, Slurm IDs, run locations, input digest, and generated-report paths. `workflow.dot`/`.svg` show waiting, queued, running, completed, failed, or cancelled nodes. `inputs/` contains generated per-task ScriptEngine overlays; `artifacts/` contains downloaded Lucia input logs/tables used to construct the measurements.

## External analysis

For external analysis, read `measurements.csv` rather than transcribing plot values. Useful analyses include:

- compare component and coupled SYPD across node counts;
- compare CHSY against throughput for measured layouts;
- group by `phase`, `iteration`, `member`, and `chunk` to evaluate variability;
- inspect `waiting_time`, `interpo_time`, `sending_time`, and `cpl_cost` for coupling behavior;
- compare `candidates_<N>.yml` predictions with `prediction_validation_<N>.yml` measurements;
- reproduce the final choice from `final_report.yml` and the recorded selection policy.

Keep the profile, generated packing, measurement CSV, and final report together. Paths in output files may be absolute paths from the run host; use the data fields and copied artifacts when moving results.
