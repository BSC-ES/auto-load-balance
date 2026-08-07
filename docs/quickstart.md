# Quickstart

The direct ScriptEngine case uses a precompiled EC-Earth 4 project configured in `config/ecearth4-scriptengine.yml`.

Run the read-only checks first:

```bash
python -m src.cli.run_ece4_scriptengine --case ece4-scriptengine --preflight
python -m src.cli.run_ece4_scriptengine --case ece4-scriptengine --initialize
```

Inspect the local workflow with:

```bash
python -m src.cli.run_ece4_scriptengine --case ece4-scriptengine --status
python -m src.cli.run_ece4_scriptengine --case ece4-scriptengine --graph
```

Start execution only after the preflight and generated graph are reviewed:

```bash
python -m src.cli.run_ece4_scriptengine --case ece4-scriptengine
# For a first integration test, add: --stop-after SIM_SCALABILITY_1
```

Operational defaults can be overridden without editing the profile, for example:

```bash
python -m src.cli.run_ece4_scriptengine --case ece4-scriptengine \
  --poll-interval-seconds 15 --run-timeout-seconds 172800 \
  --lucia-average 30 30 128
```
