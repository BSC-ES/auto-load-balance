from __future__ import annotations

import csv
import fcntl
from collections import defaultdict
from pathlib import Path
from statistics import fmean
from typing import Mapping

from .edp import aggregate_edp

IDENTITY = ("phase", "iteration", "member", "chunk", "component_name")
METRIC_FIELDS = ("component_name", "nproc", "nthreads", "ncores", "sypd", "chsy", "cpl_cost")
COMPONENT_ALIASES = {"openifs": "oifs", "atmifs": "oifs", "oceanx": "nemo", "rnfmap": "rnfm"}
LUCIA_COMPONENT_NAMES = {"oifs": "OpenIFS", "nemo": "oceanx", "rnfm": "RNFMAP"}


def canonical_component(name: str) -> str:
    return COMPONENT_ALIASES.get(name.strip().lower(), name.strip().lower())


def lucia_component_name(name: str) -> str:
    """Translate an AutoLB component name to Lucia's reported name."""
    canonical = canonical_component(name)
    return LUCIA_COMPONENT_NAMES.get(canonical, name.strip())


def aggregate_simulation_rows(rows):
    """Average chunks by simulation and component, retaining a measured identity."""
    grouped = defaultdict(list)
    for row in rows:
        key = (*(row[name] for name in IDENTITY[:3]), canonical_component(row["component_name"]))
        grouped[key].append(row)
    aggregated = []
    for (*_, component), chunks in grouped.items():
        row = dict(chunks[0], component_name=component)
        if len({item.get("nproc") for item in chunks}) != 1:
            raise ValueError(f"{component}: expected constant component ranks across chunks")
        for metric in ("sypd", "chsy", "cpl_cost", "exec_time"):
            values = [float(item[metric]) for item in chunks if item.get(metric) not in (None, "")]
            if values and (metric != "exec_time" or len(values) == len(chunks)):
                row[metric] = str(fmean(values))
            elif metric == "exec_time":
                row.pop(metric, None)
        if component == "coupled":
            row.update(aggregate_edp(chunks))
        aggregated.append(row)
    return aggregated


def simulation_samples(rows):
    """Index aggregated rows by simulation, aligning component and coupled keys."""
    samples = defaultdict(dict)
    for row in aggregate_simulation_rows(rows):
        identity = tuple(row[name] for name in IDENTITY[:3])
        samples[identity][row["component_name"]] = row
    for sample in samples.values():
        for row in sample.values():
            row["chunk"] = sample["coupled"]["chunk"]
    return samples


def validate_measurement_sources(rows):
    """Keep unidentified measurements and distinct synthetic scenarios separate."""
    sources = {(row.get("measurement_source") or "", row.get("measurement_scenario") or "")
               for row in rows}
    if len(sources) > 1:
        raise ValueError("cannot mix synthetic scenarios or synthetic and unidentified measurements")


def append_table(
    table_path: Path,
    dataset_path: Path,
    metadata: Mapping[str, object],
    coupled_metadata: Mapping[str, object] | None = None,
) -> int:
    """Upsert one Lucia table by phase/iteration/member/chunk/component identity."""
    with table_path.open(newline="", encoding="utf8") as stream:
        rows = []
        for table_row in csv.DictReader(stream):
            row = {**metadata, **table_row, "component_name": canonical_component(table_row["component_name"])}
            if row["component_name"] == "coupled" and coupled_metadata:
                row.update(coupled_metadata)
            rows.append(row)
    if not rows:
        raise ValueError(f"Lucia table is empty: {table_path}")
    required = set(METRIC_FIELDS)
    missing = required - set(rows[0])
    if missing:
        raise ValueError(f"Lucia table misses required columns: {sorted(missing)}")

    dataset_path.parent.mkdir(parents=True, exist_ok=True)
    lock_path = dataset_path.with_suffix(dataset_path.suffix + ".lock")
    with lock_path.open("w", encoding="utf8") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        existing: list[dict[str, str]] = []
        if dataset_path.exists():
            with dataset_path.open(newline="", encoding="utf8") as stream:
                existing = [
                    {**row, "component_name": canonical_component(row["component_name"])}
                    for row in csv.DictReader(stream)
                ]
        validate_measurement_sources([*existing, *rows])
        keys = {tuple(str(row.get(name, "")) for name in IDENTITY) for row in rows}
        existing = [row for row in existing if tuple(row.get(name, "") for name in IDENTITY) not in keys]
        all_rows = existing + [{key: str(value) for key, value in row.items()} for row in rows]
        fields = list(dict.fromkeys(key for row in all_rows for key in row))
        temporary = dataset_path.with_suffix(dataset_path.suffix + ".tmp")
        with temporary.open("w", newline="", encoding="utf8") as stream:
            writer = csv.DictWriter(stream, fieldnames=fields)
            writer.writeheader()
            writer.writerows(all_rows)
        temporary.replace(dataset_path)
    return len(rows)
