"""Measured Slurm energy and reporting-only energy-delay-product helpers."""
from __future__ import annotations

from dataclasses import dataclass
from typing import Iterable, Mapping

SECONDS_PER_DAY = 86_400.0
EDP_UNIT = "J s / simulated_year^2"
EDP_POLICY = "reporting only; never used for candidate or final selection"


@dataclass(frozen=True)
class SlurmEnergy:
    job_id: str
    elapsed_seconds: float
    energy_joules: float
    source: str = "slurm_sacct"


def _positive(value: object) -> float | None:
    try:
        parsed = float(str(value).strip())
    except (TypeError, ValueError):
        return None
    return parsed if parsed > 0 else None


def parse_slurm_energy(output: str, job_id: str) -> SlurmEnergy | None:
    """Parse `sacct -X -n -P` JobIDRaw,ElapsedRaw,ConsumedEnergyRaw output."""
    for line in output.splitlines():
        fields = [field.strip() for field in line.split("|")]
        if len(fields) < 3:
            continue
        observed_id = fields[0].split(".", 1)[0]
        if observed_id != str(job_id):
            continue
        elapsed = _positive(fields[1])
        energy = _positive(fields[2])
        if elapsed is None or energy is None:
            return None
        return SlurmEnergy(str(job_id), elapsed, energy)
    return None


def unavailable_edp(reason: str) -> dict[str, str]:
    return {"edp_status": f"N/A: {reason}"}


def slurm_energy_from_mapping(data: Mapping[str, object] | None) -> SlurmEnergy | None:
    if not data or data.get("status") != "available":
        return None
    elapsed = _positive(data.get("elapsed_seconds"))
    energy = _positive(data.get("energy_joules"))
    job_id = str(data.get("job_id", "")).strip()
    if not job_id or elapsed is None or energy is None:
        return None
    return SlurmEnergy(job_id, elapsed, energy, str(data.get("source") or "slurm_sacct"))


def edp_metadata(
    sypd: object,
    energy: SlurmEnergy | None,
    unavailable_reason: str | None = None,
) -> dict[str, str]:
    """Return coupled-row EDP fields without raising when energy is unavailable."""
    if energy is None:
        return unavailable_edp(unavailable_reason or "Slurm energy unavailable")
    throughput = _positive(sypd)
    if throughput is None:
        return unavailable_edp("invalid coupled SYPD")
    simulated_years = throughput * energy.elapsed_seconds / SECONDS_PER_DAY
    if simulated_years <= 0:
        return unavailable_edp("invalid simulated duration")
    energy_per_year = energy.energy_joules / simulated_years
    delay_per_year = energy.elapsed_seconds / simulated_years
    return {
        "slurm_job_id": energy.job_id,
        "slurm_elapsed_seconds": str(energy.elapsed_seconds),
        "energy_joules": str(energy.energy_joules),
        "energy_source": energy.source,
        "energy_scope": "slurm_job_total",
        "energy_joules_per_simulated_year": str(energy_per_year),
        "delay_seconds_per_simulated_year": str(delay_per_year),
        "edp_joule_seconds_per_simulated_year_squared": str(energy_per_year * delay_per_year),
        "edp_status": "available",
    }


def aggregate_edp(rows: Iterable[Mapping[str, str]]) -> dict[str, str]:
    """Aggregate chunk EDP using total energy, elapsed time, and simulated years."""
    samples = list(rows)
    available: list[tuple[float, float, float]] = []
    statuses: list[str] = []
    for row in samples:
        if row.get("edp_status") != "available":
            if row.get("edp_status"):
                statuses.append(str(row["edp_status"]))
            continue
        energy = _positive(row.get("energy_joules"))
        elapsed = _positive(row.get("slurm_elapsed_seconds"))
        throughput = _positive(row.get("sypd"))
        if energy is None or elapsed is None or throughput is None:
            statuses.append("N/A: incomplete Slurm energy fields")
            continue
        available.append((energy, elapsed, throughput * elapsed / SECONDS_PER_DAY))
    if len(available) != len(samples):
        # The iterable is always a list in AutoLB, but preserve a clear N/A if
        # even one chunk lacks an attributable Slurm-energy observation.
        return unavailable_edp(statuses[0].removeprefix("N/A: ") if statuses else "Slurm energy unavailable")
    if not available:
        return unavailable_edp(statuses[0].removeprefix("N/A: ") if statuses else "Slurm energy unavailable")
    energy = sum(item[0] for item in available)
    elapsed = sum(item[1] for item in available)
    simulated_years = sum(item[2] for item in available)
    if simulated_years <= 0:
        return unavailable_edp("invalid simulated duration")
    energy_per_year = energy / simulated_years
    delay_per_year = elapsed / simulated_years
    return {
        "energy_joules": str(energy),
        "energy_scope": "slurm_job_total",
        "slurm_elapsed_seconds": str(elapsed),
        "energy_joules_per_simulated_year": str(energy_per_year),
        "delay_seconds_per_simulated_year": str(delay_per_year),
        "edp_joule_seconds_per_simulated_year_squared": str(energy_per_year * delay_per_year),
        "edp_status": "available",
    }


def edp_value(row: Mapping[str, str]) -> float | None:
    if row.get("edp_status") != "available":
        return None
    return _positive(row.get("edp_joule_seconds_per_simulated_year_squared"))
