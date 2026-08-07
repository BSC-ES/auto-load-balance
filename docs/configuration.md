# Configuration

`config/ecearth4-scriptengine.yml` is the sole direct ScriptEngine profile. Its `scriptengine` section defines only the stable user contract:

- remote host, conda environment, and compiled EC-Earth project root;
- platform file and authoritative `experiment_config`;
- local and remote output roots;
- Slurm account, QoS, and numeric `wallclock_min`.

AutoLB reads `experiment.run_dir` and the schedule `DTSTART` from `experiment_config`, then creates a unique `autolb/<workflow>/<task>` child directory for every simulation. It relies on ScriptEngine's own executable discovery and never changes the compiled checkout.

Operational controls are command-line overrides with safe defaults: `--poll-interval-seconds`, `--submission-timeout-seconds`, `--run-timeout-seconds`, `--lucia-script`, and `--lucia-average`.
