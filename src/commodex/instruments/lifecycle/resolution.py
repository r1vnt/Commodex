"""Lifecycle profile and rule resolution from ProductSpecification and LifecycleContext (Sections 26 & 29)."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from ...core.conventions.settlement.enums import SettlementMethod
from ..specifications.base import ProductSpecification
from ..specifications.enums import CommoditySector, InstrumentType, SettlementType
from .exceptions import LifecycleResolutionError
from .profiles.base import CommodityLifecycleProfile, InstrumentLifecycleProfile
from .profiles.composition import ComposedLifecycleProfile, compose_lifecycle_profile
from .profiles.registry import DEFAULT_LIFECYCLE_PROFILE_REGISTRY, LifecycleProfileRegistry
from .types import LifecycleContext

__all__ = (
    "ResolvedLifecycleDefinition",
    "LifecycleResolver",
    "resolve_lifecycle_profile",
)

_INST_TYPE_TO_PROFILE_ID: dict[str, str] = {
    "spot": "PROFILE.INST.SPOT",
    "forward": "PROFILE.INST.FORWARD",
    "future": "PROFILE.INST.FUTURES",
    "swap": "PROFILE.INST.SWAP",
    "option": "PROFILE.INST.OPTION",
    "spread": "PROFILE.INST.SPREAD",
    "basket": "PROFILE.INST.BASKET",
    "physical": "PROFILE.INST.PHYSICAL",
    "structured": "PROFILE.INST.STRUCTURED",
    "storage": "PROFILE.INST.STORAGE",
    "capacity": "PROFILE.INST.CAPACITY",
    "entitlement": "PROFILE.INST.ENTITLEMENT",
}

_COMMODITY_KEYWORD_TO_PROFILE_ID: tuple[tuple[str, str], ...] = (
    ("concentrate", "PROFILE.COMM.CONCENTRATES"),
    ("crude", "PROFILE.COMM.CRUDE_OIL"),
    ("brent", "PROFILE.COMM.CRUDE_OIL"),
    ("wti", "PROFILE.COMM.CRUDE_OIL"),
    ("refined", "PROFILE.COMM.REFINED_PRODUCTS"),
    ("diesel", "PROFILE.COMM.REFINED_PRODUCTS"),
    ("gasoline", "PROFILE.COMM.REFINED_PRODUCTS"),
    ("lng", "PROFILE.COMM.LNG"),
    ("natural_gas", "PROFILE.COMM.NATURAL_GAS"),
    ("gas", "PROFILE.COMM.NATURAL_GAS"),
    ("power", "PROFILE.COMM.POWER"),
    ("electric", "PROFILE.COMM.POWER"),
    ("coal", "PROFILE.COMM.COAL"),
    ("copper", "PROFILE.COMM.METALS"),
    ("metal", "PROFILE.COMM.METALS"),
    ("gold", "PROFILE.COMM.METALS"),
    ("wheat", "PROFILE.COMM.AGRICULTURE"),
    ("corn", "PROFILE.COMM.AGRICULTURE"),
    ("grain", "PROFILE.COMM.AGRICULTURE"),
    ("agri", "PROFILE.COMM.AGRICULTURE"),
    ("carbon", "PROFILE.COMM.ENVIRONMENTAL"),
    ("environ", "PROFILE.COMM.ENVIRONMENTAL"),
    ("freight", "PROFILE.COMM.FREIGHT"),
    ("weather", "PROFILE.COMM.WEATHER"),
    ("uranium", "PROFILE.COMM.NUCLEAR"),
    ("nuclear", "PROFILE.COMM.NUCLEAR"),
    ("chemical", "PROFILE.COMM.CHEMICALS"),
)

_SECTOR_FALLBACK: dict[CommoditySector, str] = {
    CommoditySector.ENERGY: "PROFILE.COMM.CRUDE_OIL",
    CommoditySector.METALS: "PROFILE.COMM.METALS",
    CommoditySector.AGRICULTURE: "PROFILE.COMM.AGRICULTURE",
    CommoditySector.ENVIRONMENTAL: "PROFILE.COMM.ENVIRONMENTAL",
    CommoditySector.FREIGHT: "PROFILE.COMM.FREIGHT",
    CommoditySector.OTHER: "PROFILE.COMM.OTHER",
}


def _infer_settlement_method(specification: ProductSpecification | None) -> SettlementMethod | None:
    if specification is None:
        return None
    sett = getattr(specification, "settlement", None)
    if sett is not None:
        method = getattr(sett, "final_settlement_method", None)
        if isinstance(method, SettlementMethod):
            return method
        if isinstance(method, SettlementType):
            return {
                SettlementType.CASH: SettlementMethod.CASH,
                SettlementType.PHYSICAL: SettlementMethod.PHYSICAL,
                SettlementType.HYBRID: SettlementMethod.HYBRID,
                SettlementType.OPTIONAL: SettlementMethod.OPTIONAL,
            }.get(method)
        if isinstance(sett, dict):
            raw = sett.get("final_settlement_method") or sett.get("settlement_type") or sett.get("method")
            if isinstance(raw, str):
                try:
                    return SettlementMethod(raw.strip().lower())
                except ValueError:
                    pass
    raw_param = specification.parameters.get("settlement_method") or specification.parameters.get("settlement_type")
    if isinstance(raw_param, SettlementMethod):
        return raw_param
    if isinstance(raw_param, str):
        try:
            return SettlementMethod(raw_param.strip().lower())
        except ValueError:
            return None
    return None


@dataclass(frozen=True, slots=True, kw_only=True)
class ResolvedLifecycleDefinition:
    """Resolved composed lifecycle profile and metadata derived from a specification and context."""

    instrument_profile: InstrumentLifecycleProfile
    commodity_profile: CommodityLifecycleProfile | None
    composed_profile: ComposedLifecycleProfile
    settlement_method: SettlementMethod | None
    specification_version: str | None = None


def resolve_lifecycle_profile(
    *,
    specification: ProductSpecification | None = None,
    context: LifecycleContext | None = None,
    instrument_profile_id: str | None = None,
    commodity_profile_id: str | None = None,
    settlement_method: SettlementMethod | str | None = None,
    profile_registry: LifecycleProfileRegistry | None = None,
) -> ResolvedLifecycleDefinition:
    """Resolve the applicable composed lifecycle profile from a ProductSpecification and context."""
    reg = profile_registry or DEFAULT_LIFECYCLE_PROFILE_REGISTRY

    inst_pid = instrument_profile_id
    if inst_pid is None and specification is not None:
        it = getattr(specification, "instrument_type", None)
        if it is not None:
            key = it.value if isinstance(it, InstrumentType) else str(it).strip().lower()
            inst_pid = _INST_TYPE_TO_PROFILE_ID.get(key)
    if inst_pid is None:
        inst_pid = "PROFILE.INST.FUTURES"

    try:
        inst_prof = reg.get_instrument_profile(inst_pid)
    except (KeyError, TypeError) as exc:
        raise LifecycleResolutionError(f"Could not resolve instrument profile {inst_pid!r}: {exc}") from exc

    comm_pid = commodity_profile_id
    if comm_pid is None and specification is not None:
        commodity_hint = " ".join(
            str(x).lower()
            for x in (
                getattr(specification, "commodity_id", "") or "",
                getattr(specification, "product_id", "") or "",
                getattr(specification, "name", "") or "",
            )
        )
        for keyword, pid in _COMMODITY_KEYWORD_TO_PROFILE_ID:
            if keyword in commodity_hint:
                comm_pid = pid
                break
        if comm_pid is None:
            sector = getattr(specification, "commodity_sector", None) or getattr(specification, "sector", None)
            if isinstance(sector, CommoditySector):
                comm_pid = _SECTOR_FALLBACK.get(sector)

    comm_prof: CommodityLifecycleProfile | None = None
    if comm_pid is not None:
        try:
            comm_prof = reg.get_commodity_profile(comm_pid)
        except (KeyError, TypeError) as exc:
            raise LifecycleResolutionError(
                f"Could not resolve commodity profile {comm_pid!r}: {exc}"
            ) from exc

    eff_method = (
        SettlementMethod(settlement_method)
        if settlement_method is not None
        else _infer_settlement_method(specification)
    )
    composed = compose_lifecycle_profile(
        inst_prof,
        comm_prof,
        settlement_method=eff_method,
    )

    spec_ver = None
    if context is not None and context.specification_version is not None:
        spec_ver = str(context.specification_version)
    elif specification is not None and getattr(specification, "version", None) is not None:
        spec_ver = str(specification.version)

    return ResolvedLifecycleDefinition(
        instrument_profile=inst_prof,
        commodity_profile=comm_prof,
        composed_profile=composed,
        settlement_method=eff_method,
        specification_version=spec_ver,
    )


class LifecycleResolver:
    """Reusable resolver object conforming to :class:`LifecycleResolverProtocol`."""

    def __init__(self, *, profile_registry: LifecycleProfileRegistry | None = None) -> None:
        self._registry = profile_registry or DEFAULT_LIFECYCLE_PROFILE_REGISTRY

    def resolve(
        self,
        *,
        specification: Any = None,
        context: LifecycleContext | None = None,
    ) -> ResolvedLifecycleDefinition:
        return resolve_lifecycle_profile(
            specification=specification,
            context=context,
            profile_registry=self._registry,
        )
