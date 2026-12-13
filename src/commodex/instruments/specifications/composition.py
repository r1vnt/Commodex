"""Cross-component specification composition and dependency validation (Section 19.3)."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from ...core.units.registry import parse_unit
from ._common import SpecificationReference
from .base import ProductSpecification
from .commodity_profiles.base import CommodityProfile, _infer_settlement_type
from .commodity_profiles.registry import get_commodity_profile
from .delivery import DeliverySpecification
from .enums import InstrumentType, MarketType, SettlementType
from .instrument_profiles.base import ComposedSpecificationProfile, InstrumentProfile
from .instrument_profiles.registry import get_instrument_profile
from .lifecycle import LifecycleSpecification
from .pricing import PricingSpecification
from .quality import QualitySpecification
from .quantity import QuantitySpecification
from .quotation import QuotationSpecification
from .settlement import SettlementSpecification
from .underlying import UnderlyingSchedule, UnderlyingSpecification

__all__ = [
    "compose_specification",
    "validate_composed_specification",
]


def _extract_quotation_denominator(quotation: Any) -> str | None:
    if isinstance(quotation, QuotationSpecification):
        unit = getattr(quotation, "price_unit", None)
        if unit is not None and getattr(unit, "denominator_unit", None):
            return str(unit.denominator_unit)
        return None
    if isinstance(quotation, Mapping):
        raw = quotation.get("unit") or quotation.get("quotation_unit") or quotation.get("denominator_unit")
        if isinstance(raw, str) and raw.strip():
            text = raw.strip()
            if "/" in text:
                return text.split("/", 1)[1].strip()
            return text
    return None


def _extract_quantity_unit(quantity: Any) -> str | None:
    if isinstance(quantity, QuantitySpecification):
        lot = getattr(quantity, "lot_size", None)
        if lot is not None and getattr(lot, "unit", None):
            return str(lot.unit)
        if getattr(quantity, "unit", None):
            return str(quantity.unit)
        return None
    if isinstance(quantity, Mapping):
        raw = quantity.get("unit") or quantity.get("quantity_unit")
        if isinstance(raw, str) and raw.strip():
            return raw.strip()
    return None


def _extract_pricing_unit(pricing: Any) -> str | None:
    if isinstance(pricing, PricingSpecification):
        return pricing.quotation_unit
    if isinstance(pricing, Mapping):
        raw = pricing.get("quotation_unit") or pricing.get("unit")
        if isinstance(raw, str) and raw.strip():
            return raw.strip()
    return None


def _check_unit_dimensional_compatibility(unit_a: str, unit_b: str, label: str) -> None:
    try:
        pa = parse_unit(unit_a)
        pb = parse_unit(unit_b)
    except Exception:
        # Non-physical abstract units such as index_point / lot are skipped unless both parse in Units
        return
    if not pa.is_compatible_with(pb):
        raise ValueError(
            f"Incompatible {label} dimensions: {unit_a!r} is not dimensionally compatible with {unit_b!r}"
        )


def validate_composed_specification(
    spec: ProductSpecification,
    *,
    commodity_profile: CommodityProfile | None = None,
    instrument_profile: InstrumentProfile | None = None,
    settlement_type: SettlementType | str | None = None,
    registry: Any | None = None,
) -> None:
    """Validate all cross-component dependencies on a composed :class:`ProductSpecification`."""
    if not isinstance(spec, ProductSpecification):
        raise TypeError("spec must be a ProductSpecification")
    settle = SettlementType(settlement_type) if settlement_type is not None else _infer_settlement_type(spec)

    # 1. Quotation denominator must be compatible with contractual quantity
    quote_denom = _extract_quotation_denominator(spec.quotation)
    qty_unit = _extract_quantity_unit(spec.quantity)
    if quote_denom is not None and qty_unit is not None:
        _check_unit_dimensional_compatibility(quote_denom, qty_unit, "quotation denominator vs quantity")

    # 2. Delivery mechanism must be compatible with settlement method
    if settle is SettlementType.CASH and spec.delivery is not None:
        if isinstance(spec.delivery, DeliverySpecification):
            raise ValueError("Cash-settled specification cannot declare a physical DeliverySpecification")
        if isinstance(spec.delivery, Mapping) and (
            spec.delivery.get("delivery_mechanism") or spec.delivery.get("mechanism")
        ):
            raise ValueError("Cash-settled specification cannot declare a physical delivery mechanism")
    if settle is SettlementType.PHYSICAL and isinstance(spec.settlement, SettlementSpecification):
        if not spec.settlement.requires_delivery and spec.delivery is not None:
            raise ValueError("Settlement specification does not permit physical delivery")

    # 3. Grade must belong to an eligible commodity
    if isinstance(spec.quality, QualitySpecification):
        if spec.quality.grade.commodity_id != spec.commodity_id:
            raise ValueError(
                f"Quality grade commodity {spec.quality.grade.commodity_id!r} does not match "
                f"specification commodity {spec.commodity_id!r}"
            )
    elif isinstance(spec.quality, Mapping):
        q_comm = spec.quality.get("commodity_id")
        if q_comm is not None and str(q_comm) != str(spec.commodity_id):
            raise ValueError(
                f"Quality commodity {q_comm!r} does not match specification commodity {spec.commodity_id!r}"
            )

    # 4. Delivery location must support the commodity or entitlement
    if isinstance(spec.delivery, Mapping):
        supported = spec.delivery.get("supported_commodities")
        if supported is not None:
            allowed = {str(c) for c in supported}
            if str(spec.commodity_id) not in allowed:
                raise ValueError(
                    f"Delivery location does not support commodity {spec.commodity_id!r} (supported: {sorted(allowed)})"
                )
        d_comm = spec.delivery.get("commodity_id")
        if d_comm is not None and str(d_comm) != str(spec.commodity_id):
            raise ValueError(
                f"Delivery specification commodity {d_comm!r} does not match {spec.commodity_id!r}"
            )

    # 5. Contract cycle must be compatible with the instrument type
    if spec.instrument_type is InstrumentType.FUTURE:
        if isinstance(spec.lifecycle, Mapping):
            cycle = spec.lifecycle.get("listing_cycle") or spec.lifecycle.get("contract_cycle")
            if isinstance(cycle, str) and cycle.strip().lower() == "spot_only":
                raise ValueError("Spot-only contract cycle is incompatible with InstrumentType.FUTURE")
        elif isinstance(spec.lifecycle, LifecycleSpecification):
            if spec.lifecycle.product_id != spec.product_id:
                raise ValueError("Lifecycle product_id disagrees with specification product_id")
    if spec.instrument_type is InstrumentType.SPOT and isinstance(spec.lifecycle, Mapping):
        cycle = spec.lifecycle.get("listing_cycle")
        if isinstance(cycle, str) and cycle.strip().lower() == "quarterly_futures_strip":
            raise ValueError("Futures strip listing cycle is incompatible with InstrumentType.SPOT")

    # 6. Benchmark / pricing references must be dimensionally compatible with quotation
    pricing_unit = _extract_pricing_unit(spec.pricing)
    if pricing_unit is not None and quote_denom is not None:
        _check_unit_dimensional_compatibility(pricing_unit, quote_denom, "benchmark pricing vs quotation")

    # 7. Option underlying references must be resolvable
    if spec.instrument_type is InstrumentType.OPTION:
        if spec.underlying is None:
            raise ValueError("Option specification requires an explicit underlying reference")
        if registry is not None:
            if isinstance(spec.underlying, SpecificationReference):
                if not registry.contains(spec.underlying):
                    raise ValueError(f"Option underlying reference {spec.underlying!r} is not resolvable in registry")
            elif isinstance(spec.underlying, (UnderlyingSpecification, UnderlyingSchedule)):
                for dep in spec.underlying.dependencies():
                    if not registry.contains(dep):
                        raise ValueError(f"Option underlying dependency {dep!r} is not resolvable in registry")
            elif isinstance(spec.underlying, Mapping):
                ref = spec.underlying.get("specification_reference")
                if isinstance(ref, SpecificationReference) and not registry.contains(ref):
                    raise ValueError(f"Option underlying reference {ref!r} is not resolvable in registry")

    # Profile-axis validation if profiles supplied
    if commodity_profile is not None and instrument_profile is not None:
        ComposedSpecificationProfile(commodity_profile, instrument_profile).validate_specification(
            spec, settlement_type=settle, raise_on_error=True
        )
    elif commodity_profile is not None:
        commodity_profile.validate_specification(spec, settlement_type=settle, raise_on_error=True)
    elif instrument_profile is not None:
        instrument_profile.validate_specification(spec, settlement_type=settle, raise_on_error=True)


def compose_specification(
    *,
    commodity_profile: CommodityProfile | str,
    instrument_profile: InstrumentProfile | str,
    specification_id: str,
    version: str,
    product_id: str,
    commodity_id: str,
    name: str,
    market_type: MarketType | str,
    instrument_type: InstrumentType | str | None = None,
    settlement_type: SettlementType | str | None = None,
    quotation: Any = None,
    quantity: Any = None,
    settlement: Any = None,
    lifecycle: Any = None,
    underlying: Any = None,
    delivery: Any = None,
    quality: Any = None,
    trading: Any = None,
    pricing: Any = None,
    currency: Any = None,
    contractual: Any = None,
    regulatory: Any = None,
    venue_id: str | None = None,
    parameters: Mapping[str, object] | None = None,
    conventions: Mapping[str, Any] | None = None,
    references: tuple[SpecificationReference, ...] = (),
    registry: Any | None = None,
    **extra: Any,
) -> ProductSpecification:
    """Compose commodity + instrument profiles and component sections into one validated product."""
    c_prof = (
        commodity_profile
        if isinstance(commodity_profile, CommodityProfile)
        else get_commodity_profile(commodity_profile)
    )
    i_prof = (
        instrument_profile
        if isinstance(instrument_profile, InstrumentProfile)
        else get_instrument_profile(instrument_profile)
    )
    composed_profile = ComposedSpecificationProfile(c_prof, i_prof)
    spec = composed_profile.compose(
        specification_id=specification_id,
        version=version,
        product_id=product_id,
        commodity_id=commodity_id,
        name=name,
        market_type=market_type,
        instrument_type=instrument_type,
        settlement_type=settlement_type,
        quotation=quotation,
        quantity=quantity,
        settlement=settlement,
        lifecycle=lifecycle,
        underlying=underlying,
        delivery=delivery,
        quality=quality,
        trading=trading,
        pricing=pricing,
        currency=currency,
        contractual=contractual,
        regulatory=regulatory,
        venue_id=venue_id,
        parameters=parameters,
        conventions=conventions or {},
        references=references,
        validate=True,
        **extra,
    )
    validate_composed_specification(
        spec,
        commodity_profile=c_prof,
        instrument_profile=i_prof,
        settlement_type=settlement_type,
        registry=registry,
    )
    return spec
