# EAR accounting validation on MN5

Validated on 7 October 2026, after the MN5 outage. Login and completed-job
accounting were available; no new model jobs were needed.

- `module load ear/ear` exposes `/opt/EAR/current/bin/eacct` (EAR 4.3).
- `ear-tools/ear-job-analytics/5.0` is a reporting frontend, not the raw
  accounting source. Its installed entry point failed with missing `pylatex`;
  AutoLB does not depend on it.
- `eacct -j 46253902 -m -c no_file` returned batch and application records.
  The batch record covered all five nodes in the saved packing.

| Record | Runtime (s) | Energy (J) | Use |
| --- | ---: | ---: | --- |
| EAR `46253902-sb` | 1399 | 6055243.267822 | Whole batch-allocation node accounting |
| EAR `46253902-1` | 1319.4 | 5892508.391235 | Overlapping application step; excluded |
| Slurm allocation (`sacct`) | 1404 | 6093753 | Comparison only; not the new energy source |

EAR batch `POWER(W)` is average per-node power, while `ENERGY(J)` is already
aggregated across nodes. The collector consumes the energy column directly.
Using `-m` selects daemon power signatures rather than requiring instrumented
MPI application signatures. No model relinking or EAR policy change is needed
to query existing daemon records.

The collector CLI was run against the archived `abjb` iteration-2/member-2
Lucia rows and packing, writing a separate validation dataset. The original
archives were not changed. For the completed 1850-01-01 to 1850-02-01 run:

- simulated work: `31 / 365 = 0.08493150684931507` years;
- energy per simulated year: `71295606.2179042` J;
- delay per simulated year: `16472.09677419355` s;
- specific EDP: `1.1743881251961133e12` J s / simulated year².

Raw query evidence is retained under `<dataset-directory>/energy/JOB_ID.json`
for Autosubmit collection and in the accounting payload of ScriptEngine state.
Missing EAR records are `N/A`; numbered steps and Slurm estimates are not used
as silent substitutes. Node accounting excludes unreported facility overhead
and does not attribute consumption to individual coupled components.

## Sensor provenance limitation

`/opt/EAR/current/etc/ear/ear.conf` is owned by `ear:ear` with mode `0640`.
The user account cannot read it, so the site's energy plugin, sensor/estimator
configuration and calibration were not independently verified. AutoLB reports
**EAR-accounted node energy** with the query provenance; it does not certify
physical sensor accuracy. Site administrators must confirm that detail before
using these values as independently calibrated electrical measurements.
