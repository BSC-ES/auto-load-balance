from pathlib import Path
import yaml
from .models import Config, ToyModelConfig
from ..core.exceptions import ConfigError

class ConfigManager:
    """Manages configuration loading and validation for the load balancer."""
    
    @staticmethod
    def load_config(config_path: str | Path) -> tuple[Config, ToyModelConfig]:
        """Load configuration from a YAML file using Pydantic models."""
        config_path = Path(config_path)
        if not config_path.exists():
            raise ConfigError(f"Configuration file not found: {config_path}")
        
        with config_path.open("r", encoding="utf8") as f:
            config_data = yaml.safe_load(f)
        
        try:
            config = Config(**config_data.get("auto_lb", {}))
            toy_model = ToyModelConfig(**config_data.get("toy_model", {}))
        except ValueError as e:
            raise ConfigError(f"Invalid configuration format: {e}") from e
        
        return config, toy_model