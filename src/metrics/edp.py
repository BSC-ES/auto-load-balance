"""Measured job energy and reporting-only energy-delay-product helpers."""
from __future__ import annotations

import calendar
import math
from datetime import datetime, timedelta
from dataclasses import dataclass
from typing import Iterable, Mapping

EDP_UNIT = "J s / simulated_year^2"
EDP_POLICY = "reporting only; never used for candidate or final selection"


@dataclass(frozen=True)
class JobEnergy:
    job_id: str
    elapsed_seconds: float
    energy_joules: float
    source: str = "slurm_sacct"
    scope: str = "slurm_job_total"
    nodes: int | None = None


def _positive(value: object) -> float | None:
    try:
        parsed = float(str(value).strip())
    except (TypeError, ValueError):
        return None
    return parsed if math.isfinite(parsed) and parsed > 0 else None


def slurm_accounting_command(job_id: str) -> str:
    if not str(job_id).isascii() or not str(job_id).isdigit():
        raise ValueError("invalid Slurm job ID")
    return (
        f"LC_ALL=C sacct -X -n -P -j {job_id} "
        "--format=JobIDRaw,State,ExitCode,NNodes,ElapsedRaw,ConsumedEnergyRaw"
    )


def parse_slurm_energy(output: str, job_id: str, expected_nodes: int | None = None) -> JobEnergy | None:
    """Accept exactly one successful allocation row, never its steps."""
    records = [fields for line in output.splitlines()
               if (fields := [field.strip() for field in line.split("|")])[0] == str(job_id)]
    if len(records) != 1 or len(records[0]) != 6:
        return None
    _, state, exit_code, nodes_raw, elapsed_raw, energy_raw = records[0]
    if not all(value.isascii() and value.isdigit() for value in (nodes_raw, elapsed_raw, energy_raw)):
        return None
    nodes, elapsed, energy = map(_positive, (nodes_raw, elapsed_raw, energy_raw))
    if (state != "COMPLETED" or exit_code != "0:0" or nodes is None or not nodes.is_integer()
            or elapsed is None or energy is None or energy >= 2**64 - 2
            or (expected_nodes is not None and nodes != expected_nodes)):
        return None
    return JobEnergy(str(job_id), elapsed, energy, nodes=int(nodes))


def unavailable_edp(reason: str) -> dict[str, str]:
    return {"edp_status": f"N/A: {reason}"}


def slurm_energy_from_mapping(data: Mapping[str, object] | None) -> JobEnergy | None:
    if (not data or data.get("status") != "available" or data.get("source") != "slurm_sacct"
            or data.get("scope") != "slurm_job_total"):
        return None
    elapsed = _positive(data.get("elapsed_seconds"))
    energy = _positive(data.get("energy_joules"))
    job_id = str(data.get("job_id", "")).strip()
    if not job_id or elapsed is None or energy is None:
        return None
    return JobEnergy(job_id, elapsed, energy, nodes=data.get("nodes"))


def edp_metadata(
    energy: JobEnergy | None,
    unavailable_reason: str | None = None,
    simulated_years: object = None,
) -> dict[str, str]:
    """Return coupled-row EDP fields without raising when energy is unavailable."""
    if energy is None:
        return unavailable_edp(unavailable_reason or "energy unavailable")
    if _positive(energy.elapsed_seconds) is None or _positive(energy.energy_joules) is None:
        return unavailable_edp("invalid energy accounting")
    work = _positive(simulated_years)
    if work is None:
        return unavailable_edp("explicit simulated duration required")
    simulated_years = work
    energy_per_year = energy.energy_joules / simulated_years
    delay_per_year = energy.elapsed_seconds / simulated_years
    if _positive(energy_per_year * delay_per_year) is None:
        return unavailable_edp("non-finite energy-delay product")
    return {
        "slurm_job_id": energy.job_id,
        "slurm_elapsed_seconds": str(energy.elapsed_seconds) if energy.source == "slurm_sacct" else "",
        "energy_joules": str(energy.energy_joules),
        "energy_source": energy.source,
        "energy_scope": energy.scope,
        "energy_nodes": str(energy.nodes or ""),
        "energy_elapsed_seconds": str(energy.elapsed_seconds),
        "simulated_years": str(simulated_years),
        "simulated_years_source": "explicit_interval",
        "energy_joules_per_simulated_year": str(energy_per_year),
        "delay_seconds_per_simulated_year": str(delay_per_year),
        "edp_joule_seconds_per_simulated_year_squared": str(energy_per_year * delay_per_year),
        "edp_status": "available",
    }


def aggregate_edp(rows: Iterable[Mapping[str, str]]) -> dict[str, str]:
    """Aggregate chunk EDP using total energy, elapsed time, and simulated years."""
    samples = list(rows)
    if any(row.get("measurement_source") == "synthetic" for row in samples):
        return unavailable_edp("synthetic measurements")
    available: list[tuple[float, float, float]] = []
    statuses: list[str] = []
    for row in samples:
        if row.get("edp_status") != "available":
            if row.get("edp_status"):
                statuses.append(str(row["edp_status"]))
            continue
        energy = _positive(row.get("energy_joules"))
        elapsed = _positive(row.get("energy_elapsed_seconds") or row.get("slurm_elapsed_seconds"))
        work = _positive(row.get("simulated_years"))
        if energy is None or elapsed is None or work is None:
            statuses.append("N/A: incomplete energy fields")
            continue
        available.append((energy, elapsed, work))
    if len(available) != len(samples):
        # The iterable is always a list in AutoLB, but preserve a clear N/A if
        # even one chunk lacks an attributable Slurm-energy observation.
        return unavailable_edp(statuses[0].removeprefix("N/A: ") if statuses else "Slurm energy unavailable")
    if not available:
        return unavailable_edp(statuses[0].removeprefix("N/A: ") if statuses else "Slurm energy unavailable")
    ids = [row.get("slurm_job_id") for row in samples if row.get("slurm_job_id")]
    if len(ids) != len(set(ids)):
        return unavailable_edp("one energy observation reused across chunks")
    sources = {row.get("energy_source", "slurm_sacct") for row in samples}
    scopes = {row.get("energy_scope", "slurm_job_total") for row in samples}
    if len(sources) != 1 or len(scopes) != 1:
        return unavailable_edp("incompatible energy sources or scopes")
    energy = sum(item[0] for item in available)
    elapsed = sum(item[1] for item in available)
    simulated_years = sum(item[2] for item in available)
    if simulated_years <= 0:
        return unavailable_edp("invalid simulated duration")
    energy_per_year = energy / simulated_years
    delay_per_year = elapsed / simulated_years
    if _positive(energy_per_year * delay_per_year) is None:
        return unavailable_edp("non-finite energy-delay product")
    return {
        "energy_joules": str(energy),
        "energy_source": next(iter(sources)),
        "energy_scope": next(iter(scopes)),
        "energy_elapsed_seconds": str(elapsed),
        "slurm_elapsed_seconds": str(elapsed) if sources == {"slurm_sacct"} else "",
        "simulated_years": str(simulated_years),
        "energy_joules_per_simulated_year": str(energy_per_year),
        "delay_seconds_per_simulated_year": str(delay_per_year),
        "edp_joule_seconds_per_simulated_year_squared": str(energy_per_year * delay_per_year),
        "edp_status": "available",
    }


def edp_value(row: Mapping[str, str]) -> float | None:
    if row.get("measurement_source") == "synthetic" or row.get("edp_status") != "available":
        return None
    return _positive(row.get("edp_joule_seconds_per_simulated_year_squared"))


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
