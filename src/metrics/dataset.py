from __future__ import annotations

import csv
from pathlib import Path
from typing import Mapping

IDENTITY = ("phase", "iteration", "member", "chunk", "component_name")


def append_table(table_path: Path, dataset_path: Path, metadata: Mapping[str, object]) -> int:
    """Upsert one Lucia table by phase/iteration/member/chunk/component identity."""
    with table_path.open(newline="", encoding="utf8") as stream:
        rows = [{**metadata, **row} for row in csv.DictReader(stream)]
    if not rows:
        raise ValueError(f"Lucia table is empty: {table_path}")
    required = {"component_name", "nproc", "nthreads", "ncores", "sypd", "chsy", "cpl_cost"}
    missing = required - set(rows[0])
    if missing:
        raise ValueError(f"Lucia table misses required columns: {sorted(missing)}")

    existing: list[dict[str, str]] = []
    if dataset_path.exists():
        with dataset_path.open(newline="", encoding="utf8") as stream:
            existing = list(csv.DictReader(stream))
    keys = {tuple(str(row.get(name, "")) for name in IDENTITY) for row in rows}
    existing = [row for row in existing if tuple(row.get(name, "") for name in IDENTITY) not in keys]
    all_rows = existing + [{key: str(value) for key, value in row.items()} for row in rows]
    fields = list(dict.fromkeys(key for row in all_rows for key in row))
    dataset_path.parent.mkdir(parents=True, exist_ok=True)
    temporary = dataset_path.with_suffix(dataset_path.suffix + ".tmp")
    with temporary.open("w", newline="", encoding="utf8") as stream:
        writer = csv.DictWriter(stream, fieldnames=fields)
        writer.writeheader()
        writer.writerows(all_rows)
    temporary.replace(dataset_path)
    return len(rows)
