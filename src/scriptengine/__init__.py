"""Direct integration with lazy exports so graph rendering stays stdlib-only."""
from importlib import import_module

_EXPORTS = {"RemoteExecutor": ".remote", "ScriptEngineOrchestrator": ".orchestrator", "ScriptEngineTask": ".configs"}
__all__ = list(_EXPORTS)


def __getattr__(name):
    if name not in _EXPORTS:
        raise AttributeError(name)
    value = getattr(import_module(_EXPORTS[name], __name__), name)
    globals()[name] = value
    return value
