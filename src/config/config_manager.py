from pathlib import Path

import yaml
from pydantic import ValidationError

from .models import WorkflowConfig
from ..core.exceptions import ConfigError


class ConfigManager:
    """Loads and validates the authoritative AutoLB configuration."""

    @staticmethod
    def load_config(config_path: str | Path) -> WorkflowConfig:
        config_path = Path(config_path)
        if not config_path.is_file():
            raise ConfigError(f"Configuration file not found: {config_path}")
        try:
            with config_path.open(encoding="utf8") as stream:
                data = yaml.safe_load(stream)
            if not isinstance(data, dict):
                raise ConfigError("Configuration root must be a mapping")
            return WorkflowConfig.model_validate(data)
        except (OSError, ValidationError, yaml.YAMLError) as exc:
            raise ConfigError(f"Invalid configuration {config_path}: {exc}") from exc
