"""Duration-normalized historical coupling calibration and elapsed-time accounting."""
from __future__ import annotations

import math

SECONDS_PER_DAY = 86400.0
DAYS_PER_YEAR = 365.0


class CalibratedModels(dict):
    """Keep the established component-fit mapping with explicit training provenance."""

    def __init__(self, models, overheads, support):
        super().__init__(models)
        self.coupling_overheads = overheads
        self.coupling_support = support


def fit_coupling_overheads(models, rows, components, excluded):
    """Estimate lower-envelope coupling seconds per simulated day from history only.

    Total waiting includes imbalance. Its historical minimum is an empirical floor,
    not proof of an allocation-independent or irreducible communication cost.
    Missing timing never masquerades as a calibrated zero-cost measurement.
    """
    overheads, support = {}, {}
    for name in components:
        observations = []
        for row in rows:
            key = tuple(str(row[field]) for field in ("phase", "iteration", "member", "chunk"))
            if row["component_name"] != name or key in excluded:
                continue
            fields = ("exec_time", "waiting_time", "interpo_time", "sending_time", "sypd")
            if any(row.get(field) in (None, "") for field in fields):
                continue
            values = [float(row[field]) for field in fields]
            useful, waiting, mapping, sending, speed = values
            if not all(math.isfinite(value) for value in values) or min(values) < 0 or useful == 0 or speed == 0:
                raise ValueError(f"invalid coupling calibration timing for {name}: {key}")
            simulated_days = useful * speed * DAYS_PER_YEAR / SECONDS_PER_DAY
            observations.append(((waiting + mapping + sending) / simulated_days, key))
        overheads[name] = min((value for value, _ in observations), default=0.0)
        support[name] = {
            "samples": len(observations),
            "samples_used": [list(key) for key in sorted({key for _, key in observations})],
            "status": "calibrated historical minimum" if observations else "uncalibrated: timing unavailable; zero-overhead limit",
        }
    return CalibratedModels(models, overheads, support)


def elapsed_prediction(speeds, cores, overheads):
    """Predict one simulated day, then derive speed and cost from the SAME interval."""
    useful = {name: SECONDS_PER_DAY / (DAYS_PER_YEAR * speed) for name, speed in speeds.items()}
    elapsed = max(useful[name] + overheads.get(name, 0.0) for name in speeds)
    total_cores = sum(cores.values())
    speed = SECONDS_PER_DAY / (DAYS_PER_YEAR * elapsed)
    components = {
        name: {
            "sypd": float(speeds[name]),
            "chsy": float(cores[name] * 24 / speeds[name]),
            "cpl_cost": float(100 * cores[name] * (elapsed - useful[name]) / (total_cores * elapsed)),
            "useful_seconds_per_simulated_day": float(useful[name]),
            "coupling_seconds_per_simulated_day": float(elapsed - useful[name]),
        }
        for name in speeds
    }
    return {
        "components": components,
        "coupled": {
            "sypd": float(speed),
            "chsy": float(total_cores * 24 / speed),
            "cpl_cost": float(sum(value["cpl_cost"] for value in components.values())),
            "elapsed_seconds_per_simulated_day": float(elapsed),
            "ncores": int(total_cores),
        },
    }
