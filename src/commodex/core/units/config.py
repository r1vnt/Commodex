"""Commodex configuration, conversion policy, and multi-tenant desk isolation."""
from __future__ import annotations

from collections.abc import Mapping
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass, field
from enum import StrEnum
import json
from pathlib import Path
from types import MappingProxyType
from typing import Any
import pint


class ConversionPolicy(StrEnum):
    """Execution policy governing approximate, empirical, and legacy conversions."""

    STRICT = "strict"
    RESEARCH = "research"
    LEGACY = "legacy"


_ACTIVE_CONVERSION_POLICY: ContextVar[ConversionPolicy] = ContextVar(
    "commodex_conversion_policy",
    default=ConversionPolicy.STRICT,
)

_ACTIVE_TENANT: ContextVar[DeskTenant | None] = ContextVar(
    "commodex_active_desk_tenant",
    default=None,
)


def _coerce_conversion_policy(policy: ConversionPolicy | str) -> ConversionPolicy:
    if isinstance(policy, ConversionPolicy):
        return policy
    if isinstance(policy, str):
        normalised = policy.strip().lower()
        for member in ConversionPolicy:
            if member.value == normalised:
                return member
        raise ValueError(
            f"Unknown conversion policy {policy!r}; expected 'strict', 'research', or 'legacy'."
        )
    raise TypeError(f"Expected ConversionPolicy or str, got {type(policy).__name__}.")


def get_conversion_policy() -> ConversionPolicy:
    """Return the active context-local conversion policy (defaults to ``STRICT``)."""
    return _ACTIVE_CONVERSION_POLICY.get()


def set_conversion_policy(policy: ConversionPolicy | str) -> ConversionPolicy:
    """Set the active context-local conversion policy and return the resolved enum."""
    resolved = _coerce_conversion_policy(policy)
    _ACTIVE_CONVERSION_POLICY.set(resolved)
    return resolved


@contextmanager
def conversion_policy(policy: ConversionPolicy | str):
    """Temporarily override the conversion policy within the current context."""
    resolved = _coerce_conversion_policy(policy)
    token = _ACTIVE_CONVERSION_POLICY.set(resolved)
    try:
        yield resolved
    finally:
        _ACTIVE_CONVERSION_POLICY.reset(token)


def resolve_conversion_policy(
    *,
    policy: ConversionPolicy | str | None = None,
    strict: bool | None = None,
) -> ConversionPolicy:
    """Resolve explicit ``policy`` and/or ``strict`` overrides against the active policy."""
    if strict is not None:
        if not isinstance(strict, bool):
            raise TypeError(f"strict must be a boolean, got {type(strict).__name__}.")
        if policy is not None:
            resolved = _coerce_conversion_policy(policy)
            if strict and resolved != ConversionPolicy.STRICT:
                raise ValueError(f"Conflicting policy={resolved.value!r} and strict=True.")
            if not strict and resolved == ConversionPolicy.STRICT:
                raise ValueError("Conflicting policy='strict' and strict=False.")
            return resolved
        return ConversionPolicy.STRICT if strict else ConversionPolicy.LEGACY
    if policy is not None:
        return _coerce_conversion_policy(policy)
    return _ACTIVE_CONVERSION_POLICY.get()


def _parse_desk_payload(source: str | Path | dict[str, Any]) -> dict[str, Any]:
    if isinstance(source, (str, Path)):
        file_path = Path(source)
        if not file_path.exists():
            raise FileNotFoundError(f"Desk configuration file not found: {file_path}")
        raw_text = file_path.read_text(encoding="utf-8")
        suffix = file_path.suffix.lower()
        if suffix == ".json":
            payload = json.loads(raw_text)
        elif suffix in {".yaml", ".yml"}:
            try:
                import yaml
            except ImportError as error:
                raise ImportError("Loading YAML desk configuration requires the optional PyYAML package.") from error
            payload = yaml.safe_load(raw_text)
        else:
            raise ValueError(f"Unsupported config format: {file_path.suffix} (use YAML or JSON)")
    elif isinstance(source, dict):
        payload = source
    else:
        raise TypeError(f"Expected file path or dict, got {type(source).__name__}")

    if not isinstance(payload, dict):
        raise ValueError("Desk configuration must contain a mapping at its root.")
    currencies = payload.get("currencies", [])
    commodities = payload.get("commodities", [])
    if not isinstance(currencies, list):
        raise ValueError("'currencies' must be a list.")
    if not isinstance(commodities, list):
        raise ValueError("'commodities' must be a list.")
    for index, currency in enumerate(currencies):
        if not isinstance(currency, dict) or not isinstance(currency.get("code"), str):
            raise ValueError(f"Currency at index {index} must be a mapping with a string 'code'.")
    for index, commodity in enumerate(commodities):
        if not isinstance(commodity, dict) or not isinstance(commodity.get("definition"), str):
            raise ValueError(f"Commodity at index {index} must be a mapping with a string 'definition'.")
    return payload


def load_desk_config(
    source: str | Path | dict[str, Any],
    *,
    freeze_after_load: bool = True,
    registry: pint.UnitRegistry | None = None,
) -> None:
    """Register desk currencies and commodities from a mapping or JSON/YAML file."""
    from commodex.core.units.registry import (
        _registry_transaction,
        freeze_registry,
        register_commodity_unit,
        register_currency,
        ureg,
    )

    payload = _parse_desk_payload(source)
    currencies = payload.get("currencies", [])
    commodities = payload.get("commodities", [])

    if registry is not None and registry is not ureg:
        for currency in currencies:
            register_currency(
                code=currency["code"],
                decimals=currency.get("decimals", 2),
                symbols=tuple(currency.get("symbols", ())),
                aliases=tuple(currency.get("aliases", ())),
                sub_units=currency.get("sub_units"),
                quote_aliases=currency.get("quote_aliases"),
                registry=registry,
            )
        for commodity in commodities:
            register_commodity_unit(
                definition=commodity["definition"],
                quote_aliases=commodity.get("quote_aliases"),
                registry=registry,
            )
        if freeze_after_load:
            freeze_registry(registry=registry)
        return

    with _registry_transaction():
        for currency in currencies:
            register_currency(
                code=currency["code"],
                decimals=currency.get("decimals", 2),
                symbols=tuple(currency.get("symbols", ())),
                aliases=tuple(currency.get("aliases", ())),
                sub_units=currency.get("sub_units"),
                quote_aliases=currency.get("quote_aliases"),
            )
        for commodity in commodities:
            register_commodity_unit(
                definition=commodity["definition"],
                quote_aliases=commodity.get("quote_aliases"),
            )
        if freeze_after_load:
            freeze_registry()


@dataclass(frozen=True, slots=True)
class DeskTenant:
    """Isolated multi-tenant trading desk environment with its own registry and policy."""

    tenant_id: str
    registry: pint.UnitRegistry
    policy: ConversionPolicy = ConversionPolicy.STRICT
    base_currency: str = "USD"
    metadata: Mapping[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        if not isinstance(self.tenant_id, str) or not self.tenant_id.strip():
            raise ValueError("tenant_id must be a non-empty string.")
        if not isinstance(self.registry, pint.UnitRegistry):
            raise TypeError("registry must be a pint.UnitRegistry.")
        object.__setattr__(self, "policy", _coerce_conversion_policy(self.policy))
        object.__setattr__(self, "metadata", MappingProxyType(dict(self.metadata)))

    @classmethod
    def from_config(
        cls,
        tenant_id: str,
        source: str | Path | dict[str, Any] | None = None,
        *,
        policy: ConversionPolicy | str = ConversionPolicy.STRICT,
        base_currency: str = "USD",
        freeze_after_load: bool = True,
        metadata: Mapping[str, Any] | None = None,
    ) -> DeskTenant:
        """Create a fresh isolated DeskTenant without mutating the global registry."""
        from commodex.core.units.registry import create_registry, freeze_registry

        reg = create_registry(freeze=False)
        if source is not None:
            load_desk_config(source, freeze_after_load=freeze_after_load, registry=reg)
        elif freeze_after_load:
            freeze_registry(registry=reg)
        return cls(
            tenant_id=tenant_id,
            registry=reg,
            policy=_coerce_conversion_policy(policy),
            base_currency=base_currency,
            metadata=metadata or {},
        )

    def Q_(self, magnitude: Any, unit: str | pint.Unit) -> pint.Quantity:
        from commodex.core.units.registry import parse_unit

        parsed = parse_unit(unit, registry=self.registry)
        return self.registry.Quantity(magnitude, parsed)

    def parse_unit(self, expr: str) -> pint.Unit:
        from commodex.core.units.registry import parse_unit

        return parse_unit(expr, registry=self.registry)

    @contextmanager
    def activate(self):
        """Activate this tenant's isolated registry and conversion policy in context."""
        from commodex.core.units.registry import use_registry

        t_tok = _ACTIVE_TENANT.set(self)
        try:
            with use_registry(self.registry), conversion_policy(self.policy):
                yield self
        finally:
            _ACTIVE_TENANT.reset(t_tok)

    def convert(self, quantity: Any, target_unit: str | pint.Unit | None = None, **options: Any) -> Any:
        """Execute ``convert`` inside this tenant's isolated registry and policy scope."""
        from commodex.core.units.conversions import convert

        options.setdefault("base_currency", self.base_currency)
        with self.activate():
            return convert(quantity, target_unit, **options)


class DeskTenantManager:
    """Thread-safe directory of isolated DeskTenant configurations."""

    def __init__(self) -> None:
        self._tenants: dict[str, DeskTenant] = {}

    def register_tenant(self, tenant: DeskTenant, *, overwrite: bool = False) -> DeskTenant:
        if not isinstance(tenant, DeskTenant):
            raise TypeError("Expected DeskTenant.")
        if tenant.tenant_id in self._tenants and not overwrite:
            raise ValueError(f"Tenant {tenant.tenant_id!r} is already registered.")
        self._tenants[tenant.tenant_id] = tenant
        return tenant

    def create_tenant(
        self,
        tenant_id: str,
        source: str | Path | dict[str, Any] | None = None,
        *,
        policy: ConversionPolicy | str = ConversionPolicy.STRICT,
        base_currency: str = "USD",
        freeze_after_load: bool = True,
        overwrite: bool = False,
    ) -> DeskTenant:
        tenant = DeskTenant.from_config(
            tenant_id,
            source,
            policy=policy,
            base_currency=base_currency,
            freeze_after_load=freeze_after_load,
        )
        return self.register_tenant(tenant, overwrite=overwrite)

    def get_tenant(self, tenant_id: str) -> DeskTenant:
        try:
            return self._tenants[tenant_id]
        except KeyError:
            raise KeyError(f"Unknown desk tenant: {tenant_id!r}.") from None

    get = get_tenant

    def unregister(self, tenant_id: str) -> None:
        if tenant_id not in self._tenants:
            raise KeyError(f"Unknown desk tenant: {tenant_id!r}.")
        del self._tenants[tenant_id]

    @contextmanager
    def activate(self, tenant_id: str):
        with self.get_tenant(tenant_id).activate() as active:
            yield active

    @property
    def tenant_ids(self) -> tuple[str, ...]:
        return tuple(sorted(self._tenants.keys()))


def get_active_tenant() -> DeskTenant | None:
    """Return the active DeskTenant in the current execution context, or None."""
    return _ACTIVE_TENANT.get()


@contextmanager
def desk_tenant_context(tenant: DeskTenant):
    """Context manager alias for ``tenant.activate()``."""
    with tenant.activate() as active:
        yield active


__all__ = (
    "ConversionPolicy",
    "DeskTenant",
    "DeskTenantManager",
    "conversion_policy",
    "desk_tenant_context",
    "get_active_tenant",
    "get_conversion_policy",
    "load_desk_config",
    "resolve_conversion_policy",
    "set_conversion_policy",
)
