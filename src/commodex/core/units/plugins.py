"""User-defined assay plugin protocol, registration, and entry-point discovery."""
from __future__ import annotations

from collections.abc import Callable
import importlib.metadata
import inspect
from typing import Any, Protocol, runtime_checkable

from commodex.core.units.validation import validated_assay


@runtime_checkable
class AssayPlugin(Protocol):
    """Protocol satisfied by custom user-defined commodity assay plugins."""

    name: str

    def convert_quantity(self, quantity: Any, target_unit: Any, *, basis: str | None = None) -> Any:
        """Convert ``quantity`` into ``target_unit`` using plugin-defined physics."""


def _ensure_validated_plugin_class(target: Any) -> Any:
    if inspect.isclass(target):
        if not hasattr(target.__init__, "__wrapped__"):
            validated_assay(target)
        return target
    return target


class AssayPluginRegistry:
    """Isolated or global registry of user-defined assay plugins and factories."""

    def __init__(self) -> None:
        self._plugins: dict[str, Any] = {}

    def register(
        self,
        name: str,
        plugin_or_factory: Any,
        *,
        overwrite: bool = False,
    ) -> Any:
        if not isinstance(name, str) or not name.strip():
            raise ValueError("Plugin name must be a non-empty string.")
        key = name.strip()
        if key in self._plugins and not overwrite:
            raise ValueError(f"Assay plugin {key!r} is already registered.")
        if inspect.isclass(plugin_or_factory):
            has_hook = callable(getattr(plugin_or_factory, "convert_quantity", None)) or callable(getattr(plugin_or_factory, "as_context", None))
            if not has_hook:
                raise TypeError("Plugin class must define convert_quantity(...) or as_context(...).")
            prepared = _ensure_validated_plugin_class(plugin_or_factory)
        elif callable(plugin_or_factory) and not (
            callable(getattr(plugin_or_factory, "convert_quantity", None))
            or callable(getattr(plugin_or_factory, "as_context", None))
        ):
            prepared = plugin_or_factory
        else:
            has_hook = callable(getattr(plugin_or_factory, "convert_quantity", None)) or callable(getattr(plugin_or_factory, "as_context", None))
            if not has_hook:
                raise TypeError("Assay plugin instance must provide convert_quantity(...) or as_context(...).")
            _ensure_validated_plugin_class(type(plugin_or_factory))
            prepared = plugin_or_factory
        self._plugins[key] = prepared
        return prepared

    def unregister(self, name: str) -> None:
        key = name.strip() if isinstance(name, str) else ""
        if key not in self._plugins:
            raise KeyError(f"Unknown assay plugin: {name!r}.")
        del self._plugins[key]

    def resolve(self, name: str, *args: Any, **kwargs: Any) -> Any:
        if not isinstance(name, str) or name.strip() not in self._plugins:
            raise KeyError(f"Unknown assay plugin: {name!r}.")
        entry = self._plugins[name.strip()]
        if inspect.isclass(entry):
            return entry(*args, **kwargs)
        if callable(entry) and not (
            callable(getattr(entry, "convert_quantity", None))
            or callable(getattr(entry, "as_context", None))
        ):
            inst = entry(*args, **kwargs)
            if not (callable(getattr(inst, "convert_quantity", None)) or callable(getattr(inst, "as_context", None))):
                raise TypeError(f"Plugin factory {name!r} did not return a valid assay object.")
            _ensure_validated_plugin_class(type(inst))
            return inst
        if args or kwargs:
            raise TypeError(f"Registered plugin {name!r} is an already-instantiated object and does not accept arguments.")
        return entry

    def names(self) -> tuple[str, ...]:
        return tuple(sorted(self._plugins))

    def discover_entrypoints(
        self,
        group: str = "commodex.assay_plugins",
        *,
        overwrite: bool = False,
    ) -> tuple[str, ...]:
        """Discover and register installed third-party plugins via ``importlib.metadata``."""
        eps = importlib.metadata.entry_points(group=group)
        loaded: list[str] = []
        for ep in eps:
            target = ep.load()
            self.register(ep.name, target, overwrite=overwrite)
            loaded.append(ep.name)
        return tuple(loaded)


DEFAULT_ASSAY_PLUGIN_REGISTRY = AssayPluginRegistry()


def register_assay_plugin(
    name: str,
    plugin_or_factory: Any = None,
    *,
    overwrite: bool = False,
    registry: AssayPluginRegistry = DEFAULT_ASSAY_PLUGIN_REGISTRY,
) -> Callable[[Any], Any] | Any:
    """Register an assay plugin class, factory, or instance (usable as a decorator)."""
    if plugin_or_factory is None:
        def _decorator(target: Any) -> Any:
            return registry.register(name, target, overwrite=overwrite)
        return _decorator
    return registry.register(name, plugin_or_factory, overwrite=overwrite)


def unregister_assay_plugin(
    name: str,
    *,
    registry: AssayPluginRegistry = DEFAULT_ASSAY_PLUGIN_REGISTRY,
) -> None:
    registry.unregister(name)


def get_assay_plugin(
    name: str,
    *args: Any,
    registry: AssayPluginRegistry = DEFAULT_ASSAY_PLUGIN_REGISTRY,
    **kwargs: Any,
) -> Any:
    return registry.resolve(name, *args, **kwargs)


def list_assay_plugins(*, registry: AssayPluginRegistry = DEFAULT_ASSAY_PLUGIN_REGISTRY) -> tuple[str, ...]:
    return registry.names()


def discover_entrypoint_plugins(
    group: str = "commodex.assay_plugins",
    *,
    overwrite: bool = False,
    registry: AssayPluginRegistry = DEFAULT_ASSAY_PLUGIN_REGISTRY,
) -> tuple[str, ...]:
    return registry.discover_entrypoints(group=group, overwrite=overwrite)


__all__ = (
    "AssayPlugin",
    "AssayPluginRegistry",
    "DEFAULT_ASSAY_PLUGIN_REGISTRY",
    "discover_entrypoint_plugins",
    "get_assay_plugin",
    "list_assay_plugins",
    "register_assay_plugin",
    "unregister_assay_plugin",
)
