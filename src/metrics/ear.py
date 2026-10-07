"""EAR batch-allocation energy accounting; application steps must not be added."""
from __future__ import annotations

import calendar
import csv
import io
import re
import shlex
from datetime import datetime, timedelta

from .edp import JobEnergy, _positive

EAR_SOURCE = "ear_eacct"
EAR_SCOPE = "ear_sbatch_node_total"


def ear_accounting_command(job_id: str) -> str:
    if not str(job_id).isdigit():
        raise ValueError("invalid Slurm job ID")
    return (
        "module load ear/ear >/dev/null 2>&1 && "
        f"LC_ALL=C eacct -j {shlex.quote(str(job_id))} -m -c no_file"
    )


def parse_ear_energy(output: str, job_id: str, expected_nodes: int | None = None) -> JobEnergy | None:
    """Read only the aggregate JOB-sb row from EAR 4.x/5.x semicolon CSV.

    ENERGY(J) is already aggregated over nodes. Numbered srun steps overlap
    this allocation record; neither sum them nor multiply energy by NODES.
    Missing, duplicate or partial batch records are not attributable energy.
    """
    clean = re.sub(r"\x1b\[[0-?]*[ -/]*[@-~]", "", output)
    lines = clean.splitlines()
    header = next((i for i, line in enumerate(lines) if line.strip().startswith("JOB-STEP;")), None)
    if header is None:
        return None
    records = [row for row in csv.DictReader(io.StringIO("\n".join(lines[header:])), delimiter=";")
               if str(row.get("JOB-STEP", "")).strip() == f"{job_id}-sb"]
    if len(records) != 1:
        return None
    row = records[0]
    elapsed = _positive(row.get("TIME(s)"))
    energy = _positive(row.get("ENERGY(J)"))
    nodes = _positive(row.get("NODES"))
    if elapsed is None or energy is None or nodes is None or not nodes.is_integer():
        return None
    if expected_nodes is not None and int(nodes) != expected_nodes:
        return None
    return JobEnergy(str(job_id), elapsed, energy, EAR_SOURCE, EAR_SCOPE, int(nodes))


def scheduled_simulated_years(start_date: str, chunk_size: int, chunk_unit: str) -> float:
    """Convert an explicit Gregorian simulation interval to 365-day years."""
    if chunk_size <= 0:
        raise ValueError("chunk size must be positive")
    start = datetime.strptime(start_date[:8], "%Y%m%d")
    unit = chunk_unit.lower()
    if unit in ("year", "month"):
        months = chunk_size * (12 if unit == "year" else 1)
        year, month0 = divmod(start.year * 12 + start.month - 1 + months, 12)
        end = start.replace(year=year, month=month0 + 1,
                            day=min(start.day, calendar.monthrange(year, month0 + 1)[1]))
    elif unit in ("day", "hour"):
        end = start + timedelta(**{unit + "s": chunk_size})
    else:
        raise ValueError(f"unsupported simulation chunk unit: {chunk_unit}")
    return (end - start).total_seconds() / (365 * 86400)
