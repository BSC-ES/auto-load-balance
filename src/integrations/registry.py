"""Filesystem discovery for AutoLB integration modules."""
from __future__ import annotations

from importlib import import_module
from pathlib import Path
from types import ModuleType
from typing import Iterable
import pkgutil

from .contract import Integration, IntegrationError, IntegrationInfo, assert_conformant


_SKIP = {"contract", "registry", "reference_common"}


def _modules() -> Iterable[ModuleType]:
    package = __package__
    package_path = Path(__file__).parent
    for entry in sorted(pkgutil.iter_modules([str(package_path)]), key=lambda item: item.name):
        if entry.name.startswith("_") or entry.name in _SKIP:
            continue
        yield import_module(f"{package}.{entry.name}")


def all_integrations() -> dict[str, Integration]:
    """Discover every module exporting ``INTEGRATION``.

    Adding a normal integration means adding one module under this directory;
    this registry and AutoLB core do not need a case-specific edit.
    """

    found: dict[str, Integration] = {}
    for module in _modules():
        integration = getattr(module, "INTEGRATION", None)
        if integration is None:
            continue
        assert_conformant(integration)
        name = integration.info.id
        if name in found:
            raise IntegrationError(f"duplicate AutoLB integration id: {name}")
        found[name] = integration
    return dict(sorted(found.items()))


def get_integration(name: str) -> Integration:
    try:
        return all_integrations()[name]
    except KeyError as exc:
        choices = ", ".join(all_integrations())
        raise IntegrationError(f"unknown AutoLB integration {name!r}; choose from {choices}") from exc


def integration_names() -> tuple[str, ...]:
    return tuple(all_integrations())


def integration_infos() -> tuple[IntegrationInfo, ...]:
    return tuple(integration.info for integration in all_integrations().values())


__all__ = ["all_integrations", "get_integration", "integration_infos", "integration_names"]
