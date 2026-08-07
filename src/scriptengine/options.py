from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class ScriptEngineOptions:
    """Operational overrides deliberately kept out of the user profile."""

    poll_interval_seconds: float = 30.0
    submission_timeout_seconds: float = 300.0
    run_timeout_seconds: float = 86400.0
    lucia_script: Path = Path("deps/lucia-lite/lucia_lite_v2.py")
    lucia_average: tuple[int, int, int] = (30, 30, 128)

    def __post_init__(self) -> None:
        if self.poll_interval_seconds <= 0:
            raise ValueError("poll_interval_seconds must be positive")
        if self.submission_timeout_seconds <= 0:
            raise ValueError("submission_timeout_seconds must be positive")
        if self.run_timeout_seconds <= 0:
            raise ValueError("run_timeout_seconds must be positive")
        if len(self.lucia_average) != 3 or any(value < 0 for value in self.lucia_average):
            raise ValueError("lucia_average must contain three non-negative values")
