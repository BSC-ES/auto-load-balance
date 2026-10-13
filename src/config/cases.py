from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from .config_manager import ConfigManager
from ..core.exceptions import ConfigError
from ..integrations import Integration
from ..integrations.registry import all_integrations

CaseName = str


@dataclass(frozen=True)
class CaseSpec:
    """Compatibility view of a discovered integration for existing CLIs."""

    name: CaseName
    config_name: str | None
    adapter: str
    implemented: bool
    integration: Integration

    @property
    def raw_mpi(self) -> bool:
        return self.adapter == "raw-mpi"

    @property
    def scriptengine(self) -> bool:
        return self.adapter == "scriptengine"


def _case_specs() -> dict[str, CaseSpec]:
    return {
        name: CaseSpec(
            info.id,
            info.config_name,
            info.legacy_adapter or "custom",
            info.implemented,
            integration,
        )
        for name, integration in all_integrations().items()
        for info in (integration.info,)
    }


CASE_SPECS: dict[str, CaseSpec] = _case_specs()
CASE_NAMES = tuple(CASE_SPECS)


def resolve_case(workflow: Path, case: str, config_path: Path | None = None):
    """Load a case profile without encoding the adapter in YAML."""
    if case not in CASE_SPECS:
        raise ConfigError(f"unknown AutoLB case {case!r}; choose from {', '.join(CASE_NAMES)}")
    spec = CASE_SPECS[case]
    if not spec.implemented:
        raise ConfigError(f"the {case} case is not implemented yet")
    if config_path is None:
        if spec.config_name is None:
            raise ConfigError(f"case {case} requires --config")
        config_path = workflow / "conf" / "autolb.yml"
        if not config_path.is_file():
            config_path = workflow / "config" / spec.config_name
    elif not config_path.is_absolute():
        config_path = workflow / config_path
    config_path = config_path.resolve()
    return spec, ConfigManager.load_config(config_path, case=case), config_path
