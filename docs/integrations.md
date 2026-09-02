# Adding an AutoLB integration

AutoLB treats a workflow and its model as **one integration**.  An integration
owns their scheduler, launch protocol, model-specific coupling, run
directories, failure handling, and output parsing.  AutoLB does not provide a
workflow adapter plus a model adapter: that split would hide the coupling that
usually makes a new pair different.

The extension point is `src/integrations/contract.py` (contract version `1`).  A
normal integration is one new module under `src/integrations/` exporting
`INTEGRATION`; discovery is automatic.  Do not edit `src/config/cases.py` or add a case-specific branch to
AutoLB core.

## Contract

The interface is deliberately small:

| Method | Responsibility |
| --- | --- |
| `validate(context)` | Read-only checks of the pair, configuration, executables, scheduler, and required files. It must not submit model work. |
| `pack(context, allocation)` | Convert AutoLB's positive balanced-component rank request into a valid pair-specific layout. Return node/rank/thread/core accounting plus an opaque launch `payload`. |
| `run(context, request)` | Execute one layout or hand it to the pair's native workflow manager. Return an explicit `RunResult` state; do not silently claim success. |
| `collect(context, result)` | Read pair output and return canonical metric rows. It must not choose a winner or alter the objective. |

The exchanged objects are:

- `IntegrationContext`: repository root, profile path, loaded configuration,
  and output directory;
- `RankAllocation`: `nodes` and positive balanced-component MPI ranks;
- `PackedAllocation`: ranks, OpenMP threads, cores, allocated/idle cores, and
  an integration-specific payload;
- `RunRequest` / `RunResult`: phase, iteration, member, layout, state, and
  artifact paths;
- metric rows containing `component_name`, `nproc`, `nthreads`, `ncores`,
  `sypd`, `chsy`, and `cpl_cost`.

`validate_metric_rows()` checks finite values, component rank/thread/core
accounting, a `coupled` row, and all expected balanced components.  The
aggregated coupled row is exempt from the component rank/thread identity.
Known Lucia names are normalized
to AutoLB names (`OpenIFS` → `oifs`, `oceanx` → `nemo`), but a new integration
must map all other pair-specific names itself.

`RunResult.status` is one of `planned`, `submitted`, `running`, `completed`,
`delegated`, `failed`, or `cancelled`.  A delegated result is appropriate when
Autosubmit owns execution; it is not a substitute for checking the eventual
scheduler result.

`IntegrationInfo` is the minimal integration record.  It contains the combined
pair label, contract version, optional shipped profile name, capabilities,
assumptions, unsupported behavior, dependencies, and validation evidence.
`legacy_adapter` exists only so the current case-oriented CLIs retain
compatibility; it is not a second extension point.  Keep these
notes short and factual.  They are part of the integration's review surface,
not a second configuration schema.

A new module has this shape:

```python
from src.integrations.contract import (
    IntegrationContext, IntegrationInfo, RankAllocation, RunRequest, RunResult,
)

class NewPairIntegration:
    info = IntegrationInfo(
        id="new-workflow-model",
        label="New workflow + model",
        workflow_model="the inseparable workflow/model pair",
        assumptions=("...",), unsupported=("...",),
        dependencies=("...",), validation=("tests/test_integrations.py (pass)",),
    )

    def validate(self, context: IntegrationContext) -> None: ...
    def pack(self, context: IntegrationContext, allocation: RankAllocation): ...
    def run(self, context: IntegrationContext, request: RunRequest) -> RunResult: ...
    def collect(self, context: IntegrationContext, result: RunResult): ...

INTEGRATION = NewPairIntegration()
```

## Reference implementations

| Integration | Module | Existing execution boundary |
| --- | --- | --- |
| EC-Earth 3 + Autosubmit 3 | `src/integrations/ece3_as3.py` | `scripts/generate_autosubmit3_workflow.py`, raw MPI allocation, `post_lucia_as3.sh` |
| EC-Earth 4 + Autosubmit 4 | `src/integrations/ece4_as4.py` | `scripts/generate_autosubmit_workflow.py`, ScriptEngine taskset packing, `post_lucia_as4.sh` |
| EC-Earth 4 + direct ScriptEngine | `src/integrations/ece4_scriptengine.py` | `src/scriptengine/orchestrator.py` and `src/scriptengine/runner.py` |
| Read-only measurement analysis | `src/integrations/balancer.py` | `src/cli/run_balancer.py`; no model submission |

Read the nearest reference module and its existing tests before writing a new
one.  The reference modules are intentionally thin bridges: their real
workflow/model logic remains in the existing integration code.

Inspect discovered integrations with:

```bash
python -m src.cli.list_integrations
python -m src.cli.list_integrations --json
```

## Integration procedure

Use this repository and the upstream documentation for the
new pair.  It should follow this order:

1. **Inventory the pair.** Locate the authoritative workflow entrypoint,
   scheduler submission and terminal-state commands, model executable(s),
   component names, rank/thread rules, node capacity, fixed resources, run
   directory, restart behavior, logs, and metric/timing output. Record source,
   binary, workflow, and parser versions. Do not infer these from a similar
   model without evidence.
2. **Write the mapping before coding.** Map each observed fact to AutoLB:
   balanced components, fixed/unbalanced components, MPI ranks, OpenMP
   threads, physical cores, nodes, packing payload, scalability task,
   balancing task, coupled metric row, and failure state. Mark unknowns as
   unsupported rather than guessing.
3. **Choose the closest reference.** Copy its shape, not its assumptions. Keep
   all workflow/model-specific coupling in `src/integrations/<slug>.py` (and
   pair-owned helper files if needed). Do not create separate workflow/model
   adapters.
4. **Implement the four methods.** `validate` is read-only; `pack` rejects
   impossible layouts and conserves cores; `run` returns a truthful scheduler
   state and preserves a unique task identity; `collect` emits complete
   canonical rows. Add a profile only for values that are genuinely shared
   AutoLB inputs; keep pair-specific settings in the integration's own config
   section or parser.
5. **Document the integration.** Fill `IntegrationInfo` assumptions,
   unsupported capabilities, dependencies, and exact validation commands. Add
   no new framework metadata.
6. **Run conformance tests before HPC work.** Add a fixture test for the
   smallest legal allocation, core/thread accounting, deterministic run/task
   identity, and a synthetic canonical metric table. Run:

   ```bash
   python -m pytest -q tests/test_integrations.py
   python -m pytest -q
   ```

7. **Validate without submission.** Run the pair's configuration validator,
   dry-run graph/packing generation, and read-only preflight. Inspect every
   generated command, path, rank, thread, and dependency. Confirm that no
   model, workflow installation, source tree, or binary is modified.
8. **Use one cheap real run.** Submit only the smallest scalability layout,
   verify scheduler state and failure propagation, collect a complete Lucia
   compatible table, then resume. Run the full scalability and balancing
   workflow only after that gate passes. The final recommendation must be a
   measured coupled row.

The procedure is deterministic because each step has an observable artifact or
command result. Human input is needed only for facts that upstream
 documentation cannot establish, such as credentials, allocation policy, or
scientific validity of the model configuration.

## Boundaries and failure rules

A normal integration adds a module, its profile/fixtures, and tests; registry
and AutoLB core changes are not required.  The generic optimizer consumes
allocations and measured rows, while the integration decides how a pair can
run them.  If a pair needs a new general optimization metric or a new
resource invariant, stop and review that core change separately; do not smuggle
it into a workflow/model adapter.

A failed or incomplete model run is not a measurement.  A scheduler success
with missing logs or incomplete metric rows is also a failed integration run.
Predictions never become winners, and integration code must not bypass the
measured-only final selection policy.
