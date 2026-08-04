from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Literal

from .config_manager import ConfigManager
from ..core.exceptions import ConfigError

CaseName = Literal["ece3-as3", "ece4-as4", "ece4-scriptengine", "balancer"]
CASE_NAMES = ("ece3-as3", "ece4-as4", "ece4-scriptengine", "balancer")


@dataclass(frozen=True)
class CaseSpec:
    name: CaseName
    config_name: str | None
    adapter: Literal["raw-mpi", "scriptengine", "rank-only"]
    implemented: bool

    @property
    def raw_mpi(self) -> bool:
        return self.adapter == "raw-mpi"

    @property
    def scriptengine(self) -> bool:
        return self.adapter == "scriptengine"


CASE_SPECS: dict[str, CaseSpec] = {
    "ece3-as3": CaseSpec("ece3-as3", "ecearth3-as3.yml", "raw-mpi", True),
    "ece4-as4": CaseSpec("ece4-as4", "ecearth4-as4.yml", "scriptengine", True),
    "ece4-scriptengine": CaseSpec("ece4-scriptengine", "ecearth4-scriptengine.yml", "scriptengine", False),
    "balancer": CaseSpec("balancer", None, "rank-only", False),
}


def resolve_case(workflow: Path, case: str, config_path: Path | None = None):
    """Load a case profile without encoding the adapter in YAML."""
    if case not in CASE_SPECS:
        raise ConfigError(f"unknown AutoLB case {case!r}; choose from {', '.join(CASE_NAMES)}")
    spec = CASE_SPECS[case]
    if not spec.implemented:
        if case == "balancer":
            raise ConfigError("the balancer-only case is not implemented yet")
        raise ConfigError("the generic ece4-scriptengine case is not implemented yet")
    if config_path is None:
        if spec.config_name is None:
            raise ConfigError(f"case {case} requires --config")
        config_path = workflow / "config" / spec.config_name
    elif not config_path.is_absolute():
        config_path = workflow / config_path
    config_path = config_path.resolve()
    return spec, ConfigManager.load_config(config_path), config_path
