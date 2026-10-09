"""Typed configuration exports; bootstrap defaults need no third-party imports."""

__all__ = ["ConfigManager", "WorkflowConfig"]


def __getattr__(name):
    if name == "ConfigManager":
        from .config_manager import ConfigManager
        return ConfigManager
    if name == "WorkflowConfig":
        from .models import WorkflowConfig
        return WorkflowConfig
    raise AttributeError(name)
