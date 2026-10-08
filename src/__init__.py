"""Auto Load-Balance Workflow shared package."""

__version__ = "0.1.0"
__all__ = ["ConfigManager"]


def __getattr__(name):
    if name == "ConfigManager":
        from .config.config_manager import ConfigManager
        return ConfigManager
    raise AttributeError(name)
