"""Daily and final settlement price observations preserving preliminary/final/actual/theoretical classes."""

from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal
from typing import Any

from ..enums import ObservationOrigin, ObservationStatus
from .enums import PriceSourceKind, PriceType, SettlementClassification
from .types import PriceObservation

__all__ = (
    "SettlementClassification",
    "create_settlement_price",
    "create_daily_settlement_price",
    "create_final_settlement_price",
    "is_preliminary_settlement",
    "is_final_settlement",
    "is_theoretical_settlement",
)


def create_settlement_price(
    observable_reference: Any,
    *,
    amount: Decimal | int | str,
    currency: str,
    quotation_unit: str,
    observation_date: date,
    price_type: PriceType | str = PriceType.SETTLEMENT,
    settlement_classification: SettlementClassification | str = SettlementClassification.FINAL,
    status: ObservationStatus | str | None = None,
    published_at: datetime | None = None,
    source_kind: PriceSourceKind | str | None = None,
    origin: ObservationOrigin | str | None = None,
    **kwargs: Any,
) -> PriceObservation:
    """Create a settlement :class:`PriceObservation` with explicit CME-style classification."""
    sc = SettlementClassification(str(settlement_classification).strip().lower())
    resolved_status = status
    if resolved_status is None:
        resolved_status = (
            ObservationStatus.PRELIMINARY
            if sc is SettlementClassification.PRELIMINARY
            else (
                ObservationStatus.PROVISIONAL
                if sc in {SettlementClassification.PROVISIONAL, SettlementClassification.ESTIMATED}
                else ObservationStatus.FINAL
            )
        )
    resolved_source = source_kind
    if resolved_source is None:
        resolved_source = (
            PriceSourceKind.MODEL_DERIVED
            if sc is SettlementClassification.THEORETICAL
            else PriceSourceKind.EXCHANGE_OFFICIAL
        )
    resolved_origin = origin
    if resolved_origin is None:
        resolved_origin = (
            ObservationOrigin.CALCULATED
            if sc is SettlementClassification.THEORETICAL
            else ObservationOrigin.OBSERVED
        )
    return PriceObservation(
        observable_reference=observable_reference,
        amount=amount,
        currency=currency,
        quotation_unit=quotation_unit,
        price_type=price_type,
        observation_date=observation_date,
        published_at=published_at,
        status=resolved_status,
        settlement_classification=sc,
        source_kind=resolved_source,
        origin=resolved_origin,
        **kwargs,
    )


def create_daily_settlement_price(
    observable_reference: Any,
    *,
    amount: Decimal | int | str,
    currency: str,
    quotation_unit: str,
    observation_date: date,
    settlement_classification: SettlementClassification | str = SettlementClassification.FINAL,
    **kwargs: Any,
) -> PriceObservation:
    """Create a daily variation settlement :class:`PriceObservation`."""
    return create_settlement_price(
        observable_reference,
        amount=amount,
        currency=currency,
        quotation_unit=quotation_unit,
        observation_date=observation_date,
        price_type=PriceType.DAILY_SETTLEMENT,
        settlement_classification=settlement_classification,
        **kwargs,
    )


def create_final_settlement_price(
    observable_reference: Any,
    *,
    amount: Decimal | int | str,
    currency: str,
    quotation_unit: str,
    observation_date: date,
    settlement_classification: SettlementClassification | str = SettlementClassification.FINAL,
    **kwargs: Any,
) -> PriceObservation:
    """Create an expiry / final settlement :class:`PriceObservation`."""
    return create_settlement_price(
        observable_reference,
        amount=amount,
        currency=currency,
        quotation_unit=quotation_unit,
        observation_date=observation_date,
        price_type=PriceType.FINAL_SETTLEMENT,
        settlement_classification=settlement_classification,
        **kwargs,
    )


def is_preliminary_settlement(obs: PriceObservation) -> bool:
    return (
        obs.settlement_classification is SettlementClassification.PRELIMINARY
        or obs.status is ObservationStatus.PRELIMINARY
    )


def is_final_settlement(obs: PriceObservation) -> bool:
    return (
        obs.settlement_classification in {SettlementClassification.FINAL, SettlementClassification.ACTUAL}
        and obs.status in {ObservationStatus.FINAL, ObservationStatus.CORRECTED}
    )


def is_theoretical_settlement(obs: PriceObservation) -> bool:
    return obs.settlement_classification is SettlementClassification.THEORETICAL
