"""Shared price observable protocols, major-currency normalisation, and official-fixing guards (Section 7)."""

from __future__ import annotations

from dataclasses import replace
from decimal import Decimal
from typing import Protocol, runtime_checkable

from ....core.units.conversions import convert as convert_unit
from ....core.units.registry import Quantity
from .enums import ContractualFixingEligibility, PriceSourceKind, PriceType
from .types import PriceObservation

__all__ = (
    "PriceObservableProtocol",
    "normalise_to_major_currency",
    "convert_price_quotation_unit",
    "ensure_official_fixing",
)


@runtime_checkable
class PriceObservableProtocol(Protocol):
    """Structural protocol for objects convertible to a canonical :class:`PriceObservation`."""

    def to_price_observation(self) -> PriceObservation: ...


def normalise_to_major_currency(obs: PriceObservation) -> PriceObservation:
    """Return a new :class:`PriceObservation` scaled from minor currency units (e.g. USc, GBp) to major currency."""
    if not isinstance(obs, PriceObservation):
        raise TypeError("obs must be a PriceObservation")
    if not obs.is_minor_unit_quoted or obs.amount is None:
        return obs
    major_amt, major_ccy = obs.to_major_currency_amount()
    return replace(
        obs,
        amount=major_amt,
        currency=major_ccy,
        major_currency=major_ccy,
        price_scale=None,
        quotation_scale_factor=Decimal("1"),
    )


def convert_price_quotation_unit(obs: PriceObservation, target_unit: str) -> PriceObservation:
    """Convert a price observation's denominator unit using Core Units (e.g. USD/kWh -> USD/MWh)."""
    if not isinstance(obs, PriceObservation):
        raise TypeError("obs must be a PriceObservation")
    if obs.amount is None:
        raise ValueError("Cannot convert quotation unit of an unavailable PriceObservation")
    if obs.quotation_unit.lower() == target_unit.strip().lower():
        return obs
    # Price is currency PER unit, so converting from src_unit to target_unit multiplies by (target_unit / src_unit)
    factor = Decimal(str(convert_unit(Quantity(Decimal("1"), target_unit), obs.quotation_unit).magnitude))
    return replace(
        obs,
        amount=obs.amount * factor,
        quotation_unit=target_unit.strip(),
    )


def ensure_official_fixing(obs: PriceObservation, *, allow_provisional: bool = False) -> PriceObservation:
    """Verify that ``obs`` is eligible as an official contractual fixing.

    Explicitly rejects indicative quotes, model-derived prices, theoretical
    settlements, and withdrawn observations so a model-generated price can
    NEVER silently substitute for an official contractual fixing (Section 7.4).
    """
    if not isinstance(obs, PriceObservation):
        raise TypeError("obs must be a PriceObservation")
    elig = obs.fixing_eligibility
    if elig is ContractualFixingEligibility.OFFICIAL_ELIGIBLE:
        return obs
    if allow_provisional and elig is ContractualFixingEligibility.PROVISIONAL_ONLY:
        return obs
    raise ValueError(
        f"PriceObservation {obs.observation_id!r} (price_type={obs.price_type.value!r}, "
        f"source_kind={obs.source_kind.value!r}, eligibility={elig.value!r}) "
        "cannot substitute for an official contractual fixing"
    )
