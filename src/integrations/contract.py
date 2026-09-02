"""Small, stable contract for a coupled workflow/model integration.

An integration owns both sides of the coupling.  AutoLB only exchanges
canonical allocations, run results and metric rows with it; scheduler and
model-specific behavior stays behind this boundary.
"""
from __future__ import annotations

import csv
import math
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Literal, Mapping, Protocol, Sequence, runtime_checkable


CONTRACT_VERSION = 1
PHASES = ("scalability", "balancing")
REQUIRED_METRIC_FIELDS = (
    "component_name",
    "nproc",
    "nthreads",
    "ncores",
    "sypd",
    "chsy",
    "cpl_cost",
)
RUN_STATES = ("planned", "submitted", "running", "completed", "delegated", "failed", "cancelled")


class IntegrationError(RuntimeError):
    """A pair-specific integration contract or execution error."""


@dataclass(frozen=True)
class IntegrationInfo:
    """Human-readable, machine-discoverable facts about one pair integration."""

    id: str
    label: str
    workflow_model: str
    config_name: str | None = None
    legacy_adapter: str | None = None
    capabilities: tuple[str, ...] = ()
    assumptions: tuple[str, ...] = ()
    unsupported: tuple[str, ...] = ()
    dependencies: tuple[str, ...] = ()
    validation: tuple[str, ...] = ()
    implemented: bool = True
    contract_version: int = CONTRACT_VERSION

    def __post_init__(self) -> None:
        if self.contract_version != CONTRACT_VERSION:
            raise ValueError(
                f"unsupported AutoLB integration contract version: {self.contract_version}"
            )
        if not re.fullmatch(r"[a-z0-9]+(?:-[a-z0-9]+)*", self.id):
            raise ValueError(f"integration id must be a lowercase slug: {self.id!r}")
        for field_name in ("label", "workflow_model"):
            if not getattr(self, field_name).strip():
                raise ValueError(f"integration {field_name} must not be empty")
        if self.config_name and Path(self.config_name).is_absolute():
            raise ValueError("integration config_name must be repository-relative")
        if len(set(self.capabilities)) != len(self.capabilities):
            raise ValueError(f"integration capabilities must be unique: {self.id}")


@dataclass(frozen=True)
class IntegrationContext:
    """Inputs available to an integration without exposing AutoLB internals."""

    root: Path
    config_path: Path
    config: Any
    output_dir: Path


@dataclass(frozen=True)
class RankAllocation:
    """The only allocation request AutoLB sends to an integration."""

    nodes: int
    ranks: Mapping[str, int]

    def __post_init__(self) -> None:
        ranks = {str(name): int(value) for name, value in self.ranks.items()}
        if self.nodes <= 0:
            raise ValueError("allocation nodes must be positive")
        if not ranks or any(not name or value <= 0 for name, value in ranks.items()):
            raise ValueError("allocation ranks must contain positive named components")
        object.__setattr__(self, "ranks", ranks)


@dataclass(frozen=True)
class PackedAllocation:
    """Canonical resource accounting plus an opaque integration launch payload."""

    nodes: int
    ranks: Mapping[str, int]
    threads: Mapping[str, int]
    cores: Mapping[str, int]
    allocated_cores: int
    idle_cores: int
    payload: Mapping[str, object] = field(default_factory=dict)

    def __post_init__(self) -> None:
        ranks = {str(name): int(value) for name, value in self.ranks.items()}
        threads = {str(name): int(value) for name, value in self.threads.items()}
        cores = {str(name): int(value) for name, value in self.cores.items()}
        if self.nodes <= 0 or not ranks:
            raise ValueError("packed allocation needs positive nodes and ranks")
        if set(ranks) != set(cores) or not set(ranks).issubset(threads):
            raise ValueError("packed allocation must account for every rank and core")
        if any(value <= 0 for value in ranks.values()) or any(value <= 0 for value in threads.values()):
            raise ValueError("packed allocation ranks and threads must be positive")
        if any(cores[name] != ranks[name] * threads[name] for name in ranks):
            raise ValueError("packed allocation cores must equal ranks multiplied by threads")
        if self.allocated_cores <= 0 or self.idle_cores < 0:
            raise ValueError("packed allocation core totals are invalid")
        if sum(cores.values()) + self.idle_cores != self.allocated_cores:
            raise ValueError("packed allocation does not conserve cores")
        object.__setattr__(self, "ranks", ranks)
        object.__setattr__(self, "threads", threads)
        object.__setattr__(self, "cores", cores)
        object.__setattr__(self, "payload", dict(self.payload))


@dataclass(frozen=True)
class RunRequest:
    """One AutoLB layout for an integration to execute or hand to its scheduler."""

    task_id: str
    phase: Literal["scalability", "balancing"]
    iteration: int
    member: int
    allocation: PackedAllocation

    def __post_init__(self) -> None:
        if not self.task_id.strip():
            raise ValueError("run task_id must not be empty")
        if self.phase not in PHASES:
            raise ValueError(f"unknown AutoLB phase: {self.phase!r}")
        if self.iteration <= 0 or self.member <= 0:
            raise ValueError("run iteration and member must be positive")


@dataclass(frozen=True)
class RunResult:
    """A scheduler/model result and the artifacts required by ``collect``."""

    task_id: str
    status: str
    allocation: PackedAllocation
    artifacts: Mapping[str, str] = field(default_factory=dict)
    details: Mapping[str, object] = field(default_factory=dict)

    def __post_init__(self) -> None:
        if self.status not in RUN_STATES:
            raise ValueError(f"unknown integration run state: {self.status!r}")
        if not self.task_id.strip():
            raise ValueError("run result task_id must not be empty")
        object.__setattr__(self, "artifacts", {str(key): str(value) for key, value in self.artifacts.items()})
        object.__setattr__(self, "details", dict(self.details))


MetricRow = Mapping[str, object]


@runtime_checkable
class Integration(Protocol):
    """Contract implemented by one inseparable workflow/model pair.

    ``pack`` and ``collect`` are pure AutoLB boundaries.  ``run`` may submit
    work, run it synchronously, or delegate it to the pair's native workflow;
    the scheduler/model coupling is intentionally integration-owned.
    """

    info: IntegrationInfo

    def validate(self, context: IntegrationContext) -> None:
        """Perform read-only checks before any model work is submitted."""
        ...

    def pack(self, context: IntegrationContext, allocation: RankAllocation) -> PackedAllocation:
        """Map AutoLB ranks to a valid workflow/model-specific launch layout."""
        ...

    def run(self, context: IntegrationContext, request: RunRequest) -> RunResult:
        """Execute or hand off one layout and return an explicit run state."""
        ...

    def collect(self, context: IntegrationContext, result: RunResult) -> Sequence[MetricRow]:
        """Map completed pair-specific output to canonical AutoLB metric rows."""
        ...


# A descriptive alias makes the intended extension point easy to find.
IntegrationContract = Integration


_COMPONENT_ALIASES = {
    "openifs": "oifs",
    "atmifs": "oifs",
    "oceanx": "nemo",
    "rnfmap": "rnfm",
}


def canonical_metric_component(name: object) -> str:
    value = str(name).strip().lower()
    return _COMPONENT_ALIASES.get(value, value)


def _integer(value: object, field_name: str) -> int:
    try:
        number = float(str(value).strip())
    except (TypeError, ValueError) as exc:
        raise ValueError(f"metric {field_name} must be an integer") from exc
    if not math.isfinite(number) or number <= 0 or number != int(number):
        raise ValueError(f"metric {field_name} must be a positive integer")
    return int(number)


def _number(value: object, field_name: str, *, positive: bool = False) -> float:
    try:
        number = float(str(value).strip())
    except (TypeError, ValueError) as exc:
        raise ValueError(f"metric {field_name} must be numeric") from exc
    if not math.isfinite(number) or (number <= 0 if positive else number < 0):
        requirement = "positive" if positive else "non-negative"
        raise ValueError(f"metric {field_name} must be finite and {requirement}")
    return number


def validate_metric_rows(
    rows: Sequence[MetricRow],
    expected_components: Sequence[str] = (),
) -> list[dict[str, object]]:
    """Validate and canonicalize the rows returned by an integration.

    A result may contain several chunks, so repeated component names are
    allowed.  Every result must contain at least one coupled row and every
    expected balanced component at least once.
    """

    if not rows:
        raise ValueError("integration returned no metric rows")
    normalized: list[dict[str, object]] = []
    present: set[str] = set()
    for row in rows:
        missing = set(REQUIRED_METRIC_FIELDS) - set(row)
        if missing:
            raise ValueError(f"metric row misses required fields: {sorted(missing)}")
        item = dict(row)
        component = canonical_metric_component(item["component_name"])
        if not component:
            raise ValueError("metric component_name must not be empty")
        nproc = _integer(item["nproc"], "nproc")
        nthreads = _integer(item["nthreads"], "nthreads")
        ncores = _integer(item["ncores"], "ncores")
        # Lucia's coupled row aggregates component cores, so its nthreads
        # value is descriptive rather than a multiplier. Component rows must
        # satisfy the rank/thread/core identity.
        if component != "coupled" and ncores != nproc * nthreads:
            raise ValueError(f"metric ncores must equal nproc*nthreads for {component}")
        _number(item["sypd"], "sypd", positive=True)
        _number(item["chsy"], "chsy")
        _number(item["cpl_cost"], "cpl_cost")
        item["component_name"] = component
        item["nproc"] = nproc
        item["nthreads"] = nthreads
        item["ncores"] = ncores
        normalized.append(item)
        present.add(component)
    if "coupled" not in present:
        raise ValueError("integration metrics must contain a coupled row")
    expected = {canonical_metric_component(name) for name in expected_components}
    missing = expected - present
    if missing:
        raise ValueError(f"integration metrics miss expected components: {sorted(missing)}")
    return normalized


def read_metric_table(path: Path, expected_components: Sequence[str] = ()) -> list[dict[str, object]]:
    """Read a CSV artifact and apply the canonical metric contract."""

    try:
        with path.open(newline="", encoding="utf8") as stream:
            rows = list(csv.DictReader(stream))
    except OSError as exc:
        raise ValueError(f"cannot read integration metrics: {path}") from exc
    return validate_metric_rows(rows, expected_components)


def contract_errors(integration: object) -> list[str]:
    """Return structural contract errors without executing pair-specific code."""

    errors: list[str] = []
    info = getattr(integration, "info", None)
    if not isinstance(info, IntegrationInfo):
        errors.append("info must be an IntegrationInfo")
    else:
        try:
            info.__post_init__()
        except (TypeError, ValueError) as exc:
            errors.append(str(exc))
        for field_name in ("assumptions", "unsupported", "dependencies", "validation"):
            values = getattr(info, field_name)
            if not values or any(not str(value).strip() for value in values):
                errors.append(f"info.{field_name} must contain concise non-empty notes")
    for method_name in ("validate", "pack", "run", "collect"):
        if not callable(getattr(integration, method_name, None)):
            errors.append(f"{method_name} must be callable")
    return errors


def assert_conformant(integration: object) -> None:
    """Raise one actionable error when a plugin does not implement the contract."""

    errors = contract_errors(integration)
    if errors:
        raise TypeError("invalid AutoLB integration: " + "; ".join(errors))


__all__ = [
    "CONTRACT_VERSION",
    "Integration",
    "IntegrationContract",
    "IntegrationContext",
    "IntegrationError",
    "IntegrationInfo",
    "MetricRow",
    "PackedAllocation",
    "RankAllocation",
    "RunRequest",
    "RunResult",
    "PHASES",
    "REQUIRED_METRIC_FIELDS",
    "RUN_STATES",
    "assert_conformant",
    "canonical_metric_component",
    "contract_errors",
    "read_metric_table",
    "validate_metric_rows",
]
