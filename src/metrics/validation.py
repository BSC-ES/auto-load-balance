"""Canonical metric validation for CSV analysis and integration results."""
from __future__ import annotations

import csv
import math
from pathlib import Path
from typing import Mapping, Sequence

from .dataset import canonical_component, METRIC_FIELDS, validate_measurement_sources

SAMPLE_FIELDS = ("phase", "iteration", "member", "chunk")
DATASET_FIELDS = {*SAMPLE_FIELDS, "component_name", "nproc", "sypd", "chsy"}


def _number(value: object, name: str, *, positive: bool = False, integer: bool = False) -> float:
    try:
        number = float(str(value).strip())
    except (TypeError, ValueError):
        raise ValueError(f"invalid measured {name}: {value!r}") from None
    if not math.isfinite(number) or (number <= 0 if positive else number < 0) or (integer and not number.is_integer()):
        raise ValueError(f"invalid measured {name}: must be finite and {'positive' if positive else 'non-negative'}{' integer' if integer else ''}")
    return number


def validate_resources(row: Mapping[str, object]) -> dict[str, object]:
    """Validate rank/thread/core identity independently of scientific metrics."""
    item = dict(row)
    item["component_name"] = canonical_component(str(item["component_name"]))
    for name in ("nproc", "nthreads", "ncores"):
        item[name] = int(_number(item[name], name, positive=True, integer=True))
    if item["component_name"] != "coupled" and item["ncores"] != item["nproc"] * item["nthreads"]:
        raise ValueError(f"metric ncores must equal nproc*nthreads for {item['component_name']}")
    return item


def validate_metric_rows(
    rows: Sequence[Mapping[str, object]],
    expected_components: Sequence[str] = (),
    *,
    dataset: bool = False,
    unique_components: bool = False,
) -> list[dict[str, object]]:
    """Validate a single Lucia table, multi-chunk result, or accumulated dataset.

    Dataset identity is phase/iteration/member/chunk. Integration results may
    contain multiple chunks; single-table callers explicitly forbid duplicates.
    """
    if not rows:
        raise ValueError("measurement dataset is empty" if dataset else "integration returned no metric rows")
    required = DATASET_FIELDS if dataset else set(METRIC_FIELDS)
    normalized = []
    groups: dict[tuple[str, ...], set[str]] = {}
    for row in rows:
        missing = required - set(row)
        if missing:
            raise ValueError(f"missing required {'dataset columns' if dataset else 'metric fields'}: {', '.join(sorted(missing))}")
        item = dict(row)
        name = item["component_name"]
        if not isinstance(name, str) or not name.strip():
            raise ValueError("invalid measured component_name")
        component = item["component_name"] = canonical_component(name)
        item["nproc"] = int(_number(item["nproc"], "nproc", positive=True, integer=True))
        if not dataset or {"nthreads", "ncores"}.issubset(item):
            item = validate_resources(item)
        _number(item["sypd"], "sypd", positive=True)
        _number(item["chsy"], "chsy", positive=dataset)
        if "cpl_cost" in item:
            _number(item["cpl_cost"], "cpl_cost")
        key: tuple[str, ...] = ()
        if dataset:
            if item["phase"] not in {"scalability", "balancing"}:
                raise ValueError(f"invalid measured phase: {item['phase']!r}")
            for field in SAMPLE_FIELDS[1:]:
                if not str(item[field]).isdigit() or int(str(item[field])) < 1:
                    raise ValueError(f"invalid measured {field}: {item[field]!r}")
            key = tuple(str(item[field]) for field in SAMPLE_FIELDS)
        present = groups.setdefault(key, set())
        if (dataset or unique_components) and component in present:
            raise ValueError(f"duplicate component measurement for {key}")
        present.add(component)
        normalized.append(item)
    expected = {canonical_component(name) for name in expected_components} | {"coupled"}
    for key, present in groups.items():
        missing = expected - present
        if missing:
            raise ValueError(f"incomplete measured sample {key}: missing required components {sorted(missing)}")
    return normalized


def read_measurements(dataset: Path, components: Sequence[str]) -> list[dict[str, str]]:
    """Read the accumulated dataset while preserving its established string API."""
    with dataset.open(newline="", encoding="utf8") as stream:
        reader = csv.DictReader(stream)
        missing = DATASET_FIELDS - set(reader.fieldnames or [])
        if missing:
            raise ValueError(f"missing required dataset columns: {', '.join(sorted(missing))}")
        rows = list(reader)
    validate_measurement_sources(rows)
    return [{name: str(value) for name, value in row.items()}
            for row in validate_metric_rows(rows, components, dataset=True)]
