"""Daily, intraday, final, and correction mark-to-market variation settlement.

For an unchanged linear futures position:

    VM_t = s * Q * (P_t - P_{t-1})

where ``s = +1`` for a long position and ``-1`` for a short position, ``Q`` is
the effective contract quantity (``quantity * contract_multiplier``), and
``P_t`` and ``P_{t-1}`` are the current and previous settlement references
expressed in the settlement currency via any applicable price quotation
conversion.

This module covers contractual variation settlement conventions only. Initial
margin calculations, clearing risk models and collateral optimisation belong
elsewhere.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal

from ...calendar.types import UTCTimestamp
from ..enums import RoundingMode
from .cash import CashReferencePrice, PositionSide
from .enums import SettlementEvent, SettlementMethod
from .types import (
    CashObligation,
    SettlementAdjustment,
    SettlementContext,
    SettlementConvention,
    SettlementResult,
)

__all__ = [
    "FuturesPosition",
    "PriceQuotationConversion",
    "VariationPriceReference",
    "daily_variation_settlement",
    "final_variation_settlement",
    "intraday_variation_settlement",
    "variation_correction_settlement",
    "variation_margin_amount",
]

_CASH_METHODS = frozenset(
    {
        SettlementMethod.CASH,
        SettlementMethod.NET_CASH,
        SettlementMethod.GROSS_CASH,
    }
)

_VARIATION_ALLOWED_METHODS = _CASH_METHODS | frozenset(
    {
        SettlementMethod.PHYSICAL,
        SettlementMethod.NET_PHYSICAL,
        SettlementMethod.GROSS_PHYSICAL,
        SettlementMethod.HYBRID,
    }
)


def _text(value: object, name: str) -> str:
    if not isinstance(value, str):
        raise TypeError(f"{name} must be a string")
    cleaned = value.strip()
    if not cleaned:
        raise ValueError(f"{name} cannot be blank")
    return cleaned


def _opt_text(value: object, name: str) -> str | None:
    if value is None:
        return None
    return _text(value, name)


def _exact_date(value: object, name: str) -> date:
    if type(value) is not date:
        raise TypeError(f"{name} must be an exact date")
    return value


def _exact_bool(value: object, name: str) -> bool:
    if type(value) is not bool:
        raise TypeError(f"{name} must be a bool")
    return value


def _exact_int(value: object, name: str, *, allow_negative: bool = True) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise TypeError(f"{name} must be an integer")
    if not allow_negative and value < 0:
        raise ValueError(f"{name} cannot be negative")
    return value


def _decimal(
    value: object,
    name: str,
    *,
    allow_negative: bool = True,
    allow_zero: bool = True,
) -> Decimal:
    if isinstance(value, bool) or not isinstance(value, (Decimal, int)):
        raise TypeError(f"{name} must be a Decimal or int")
    result = Decimal(value) if isinstance(value, int) else value
    if not result.is_finite():
        raise ValueError(f"{name} must be finite")
    if not allow_negative and result < 0:
        raise ValueError(f"{name} cannot be negative")
    if not allow_zero and result == 0:
        raise ValueError(f"{name} must be non-zero")
    return result


def _round_decimal(
    value: Decimal,
    rounding_mode: RoundingMode | str | None,
    decimal_places: int | None,
) -> Decimal:
    if decimal_places is None:
        return value
    places = _exact_int(decimal_places, "decimal_places", allow_negative=False)
    mode = RoundingMode.HALF_UP if rounding_mode is None else RoundingMode(rounding_mode)
    quantum = Decimal(1) if places == 0 else Decimal(1).scaleb(-places)
    return value.quantize(quantum, rounding=mode.decimal_rounding)


@dataclass(frozen=True, slots=True)
class VariationPriceReference:
    """Previous or current settlement price reference for mark-to-market variation."""

    price: Decimal
    reference_date: date | None = None
    as_of: datetime | None = None
    price_unit: str | None = None
    currency: str | None = None
    source: str | None = None
    is_official: bool = True

    def __post_init__(self) -> None:
        object.__setattr__(self, "price", _decimal(self.price, "price"))
        if self.reference_date is not None:
            _exact_date(self.reference_date, "reference_date")
        if self.as_of is not None:
            object.__setattr__(self, "as_of", UTCTimestamp(self.as_of).value)
        object.__setattr__(self, "price_unit", _opt_text(self.price_unit, "price_unit"))
        object.__setattr__(self, "currency", _opt_text(self.currency, "currency"))
        object.__setattr__(self, "source", _opt_text(self.source, "source"))
        _exact_bool(self.is_official, "is_official")

    @classmethod
    def from_cash_reference(
        cls,
        reference: CashReferencePrice,
        *,
        reference_date: date | None = None,
        as_of: datetime | None = None,
        source: str | None = None,
        is_official: bool = True,
    ) -> VariationPriceReference:
        """Create a variation reference from a resolved :class:`CashReferencePrice`."""
        if not isinstance(reference, CashReferencePrice):
            raise TypeError("reference must be a CashReferencePrice")
        return cls(
            price=reference.price,
            reference_date=reference_date,
            as_of=as_of,
            price_unit=reference.price_unit,
            currency=reference.currency,
            source=source or reference.benchmark_id,
            is_official=is_official,
        )


PriceInput = VariationPriceReference | CashReferencePrice | Decimal | int


def _coerce_price_reference(value: PriceInput, name: str) -> VariationPriceReference:
    if isinstance(value, VariationPriceReference):
        return value
    if isinstance(value, CashReferencePrice):
        return VariationPriceReference.from_cash_reference(value)
    return VariationPriceReference(price=_decimal(value, name))


@dataclass(frozen=True, slots=True)
class PriceQuotationConversion:
    """Explicit conversion from quoted price units into settlement currency units.

    Examples include subunit conversions such as ``USc/bu`` to ``USD/bu``
    (``price_factor=Decimal("0.01")``) or cross-currency conversions using an
    explicit ``fx_rate`` (settlement currency per unit of quote currency).
    """

    quote_currency: str
    settlement_currency: str
    price_factor: Decimal = Decimal(1)
    fx_rate: Decimal | None = None
    quote_price_unit: str | None = None
    settlement_price_unit: str | None = None

    def __post_init__(self) -> None:
        object.__setattr__(self, "quote_currency", _text(self.quote_currency, "quote_currency"))
        object.__setattr__(
            self, "settlement_currency", _text(self.settlement_currency, "settlement_currency")
        )
        object.__setattr__(
            self,
            "price_factor",
            _decimal(self.price_factor, "price_factor", allow_negative=False, allow_zero=False),
        )
        if self.fx_rate is not None:
            object.__setattr__(
                self,
                "fx_rate",
                _decimal(self.fx_rate, "fx_rate", allow_negative=False, allow_zero=False),
            )
        object.__setattr__(
            self, "quote_price_unit", _opt_text(self.quote_price_unit, "quote_price_unit")
        )
        object.__setattr__(
            self,
            "settlement_price_unit",
            _opt_text(self.settlement_price_unit, "settlement_price_unit"),
        )

    @property
    def effective_factor(self) -> Decimal:
        """Return the combined multiplicative factor applied to quoted prices."""
        return self.price_factor if self.fx_rate is None else self.price_factor * self.fx_rate

    def convert_price(self, price: Decimal | int) -> Decimal:
        """Convert a quoted price into settlement currency terms without rounding."""
        return _decimal(price, "price") * self.effective_factor

    @classmethod
    def identity(cls, currency: str, *, price_unit: str | None = None) -> PriceQuotationConversion:
        """Return a 1:1 quotation conversion when quote and settlement currencies match."""
        return cls(
            quote_currency=currency,
            settlement_currency=currency,
            price_factor=Decimal(1),
            quote_price_unit=price_unit,
            settlement_price_unit=price_unit,
        )

    @classmethod
    def subunit(
        cls,
        quote_currency: str,
        settlement_currency: str,
        *,
        divisor: Decimal | int = 100,
        quote_price_unit: str | None = None,
        settlement_price_unit: str | None = None,
    ) -> PriceQuotationConversion:
        """Create a subunit conversion such as ``USc -> USD`` or ``GBX -> GBP``."""
        div = _decimal(divisor, "divisor", allow_negative=False, allow_zero=False)
        return cls(
            quote_currency=quote_currency,
            settlement_currency=settlement_currency,
            price_factor=Decimal(1) / div,
            quote_price_unit=quote_price_unit,
            settlement_price_unit=settlement_price_unit,
        )


@dataclass(frozen=True, slots=True)
class FuturesPosition:
    """Unchanged linear futures position subject to variation settlement."""

    contract_id: str
    side: PositionSide | str
    quantity: Decimal
    holder_id: str
    counterparty_id: str
    contract_multiplier: Decimal = Decimal(1)

    def __post_init__(self) -> None:
        object.__setattr__(self, "contract_id", _text(self.contract_id, "contract_id"))
        object.__setattr__(self, "side", PositionSide(self.side))
        object.__setattr__(
            self, "quantity", _decimal(self.quantity, "quantity", allow_negative=False)
        )
        object.__setattr__(self, "holder_id", _text(self.holder_id, "holder_id"))
        object.__setattr__(self, "counterparty_id", _text(self.counterparty_id, "counterparty_id"))
        object.__setattr__(
            self,
            "contract_multiplier",
            _decimal(
                self.contract_multiplier,
                "contract_multiplier",
                allow_negative=False,
                allow_zero=False,
            ),
        )

    @property
    def effective_quantity(self) -> Decimal:
        """Return total contract quantity ``quantity * contract_multiplier``."""
        return self.quantity * self.contract_multiplier


def variation_margin_amount(
    side: PositionSide | str,
    quantity: Decimal | int,
    current_price: PriceInput,
    previous_price: PriceInput,
    *,
    contract_multiplier: Decimal | int = Decimal(1),
    quotation_conversion: PriceQuotationConversion | None = None,
    rounding_mode: RoundingMode | str | None = None,
    decimal_places: int | None = None,
) -> Decimal:
    """Compute signed variation settlement ``VM_t = s * Q * (P_t - P_{t-1})``.

    ``Q = quantity * contract_multiplier``. When ``quotation_conversion`` is
    provided, both prices are converted into settlement currency terms before
    multiplying and applying optional settlement rounding.
    """
    position_side = PositionSide(side)
    qty = _decimal(quantity, "quantity", allow_negative=False)
    mult = _decimal(
        contract_multiplier, "contract_multiplier", allow_negative=False, allow_zero=False
    )
    curr_ref = _coerce_price_reference(current_price, "current_price")
    prev_ref = _coerce_price_reference(previous_price, "previous_price")
    if quotation_conversion is not None and not isinstance(
        quotation_conversion, PriceQuotationConversion
    ):
        raise TypeError("quotation_conversion must be a PriceQuotationConversion")

    p_curr = (
        quotation_conversion.convert_price(curr_ref.price)
        if quotation_conversion is not None
        else curr_ref.price
    )
    p_prev = (
        quotation_conversion.convert_price(prev_ref.price)
        if quotation_conversion is not None
        else prev_ref.price
    )
    raw = Decimal(position_side.sign) * qty * mult * (p_curr - p_prev)
    return _round_decimal(raw, rounding_mode, decimal_places)


def _resolve_settlement_currency(
    *,
    currency: str | None,
    quotation_conversion: PriceQuotationConversion | None,
    convention: SettlementConvention,
    current_ref: VariationPriceReference,
    previous_ref: VariationPriceReference,
    context: SettlementContext | None,
) -> str:
    explicit = _opt_text(currency, "currency")
    conv_ccy = (
        convention.currency_rule.settlement_currency if convention.currency_rule is not None else None
    )
    quote_ccy = (
        quotation_conversion.settlement_currency if quotation_conversion is not None else None
    )
    candidates = [c for c in (explicit, quote_ccy, conv_ccy) if c is not None]
    if len(set(candidates)) > 1:
        raise ValueError(
            f"Conflicting settlement currencies specified: {', '.join(sorted(set(candidates)))}"
        )
    if candidates:
        return candidates[0]

    for fallback in (
        current_ref.currency,
        previous_ref.currency,
        context.currency if context is not None else None,
    ):
        if fallback is not None:
            return fallback
    raise ValueError("Settlement currency must be supplied or configured on the convention")


def _resolve_rounding(
    convention: SettlementConvention,
    rounding_mode: RoundingMode | str | None,
    decimal_places: int | None,
) -> tuple[RoundingMode | None, int | None]:
    eff_mode = (
        RoundingMode(rounding_mode)
        if rounding_mode is not None
        else (convention.currency_rule.rounding_mode if convention.currency_rule else None)
    )
    eff_places = (
        _exact_int(decimal_places, "decimal_places", allow_negative=False)
        if decimal_places is not None
        else (convention.currency_rule.decimal_places if convention.currency_rule else None)
    )
    return eff_mode, eff_places


def _resolve_multiplier(
    position: FuturesPosition,
    convention: SettlementConvention,
    contract_multiplier: Decimal | int | None,
) -> Decimal:
    if contract_multiplier is not None:
        return _decimal(
            contract_multiplier, "contract_multiplier", allow_negative=False, allow_zero=False
        )
    if position.contract_multiplier != Decimal(1):
        return position.contract_multiplier
    if convention.quantity_rule is not None and convention.quantity_rule.contract_size is not None:
        return convention.quantity_rule.contract_size
    return position.contract_multiplier


def _validate_variation_convention(convention: SettlementConvention) -> SettlementMethod:
    if not isinstance(convention, SettlementConvention):
        raise TypeError("convention must be a SettlementConvention")
    if convention.method not in _VARIATION_ALLOWED_METHODS:
        raise ValueError(
            f"SettlementConvention method {convention.method.value!r} cannot be used for "
            "monetary variation settlement"
        )
    if convention.method in _CASH_METHODS:
        return convention.method
    return SettlementMethod.CASH


def _evaluate_variation_event(
    convention: SettlementConvention,
    *,
    event: SettlementEvent,
    position: FuturesPosition,
    previous_price: PriceInput,
    current_price: PriceInput,
    settlement_date: date,
    contract_multiplier: Decimal | int | None = None,
    quotation_conversion: PriceQuotationConversion | None = None,
    currency: str | None = None,
    rounding_mode: RoundingMode | str | None = None,
    decimal_places: int | None = None,
    obligation_id: str | None = None,
    context: SettlementContext | None = None,
    adjustments: Iterable[SettlementAdjustment] = (),
    is_provisional: bool = False,
    emit_zero_obligation: bool = False,
    extra_metadata: dict[str, object] | None = None,
) -> SettlementResult:
    result_method = _validate_variation_convention(convention)
    if not isinstance(position, FuturesPosition):
        raise TypeError("position must be a FuturesPosition")
    if context is not None and not isinstance(context, SettlementContext):
        raise TypeError("context must be a SettlementContext")
    if quotation_conversion is not None and not isinstance(
        quotation_conversion, PriceQuotationConversion
    ):
        raise TypeError("quotation_conversion must be a PriceQuotationConversion")
    _exact_bool(is_provisional, "is_provisional")
    _exact_bool(emit_zero_obligation, "emit_zero_obligation")
    if is_provisional and not convention.allow_provisional:
        raise ValueError("Convention does not permit provisional settlement")

    due = _exact_date(settlement_date, "settlement_date")
    prev_ref = _coerce_price_reference(previous_price, "previous_price")
    curr_ref = _coerce_price_reference(current_price, "current_price")
    multiplier = _resolve_multiplier(position, convention, contract_multiplier)
    resolved_currency = _resolve_settlement_currency(
        currency=currency,
        quotation_conversion=quotation_conversion,
        convention=convention,
        current_ref=curr_ref,
        previous_ref=prev_ref,
        context=context,
    )
    eff_mode, eff_places = _resolve_rounding(convention, rounding_mode, decimal_places)

    unrounded_vm = variation_margin_amount(
        side=position.side,
        quantity=position.quantity,
        current_price=curr_ref,
        previous_price=prev_ref,
        contract_multiplier=multiplier,
        quotation_conversion=quotation_conversion,
    )

    adjustment_tuple = tuple(adjustments)
    adjustment_total = Decimal(0)
    for adj in adjustment_tuple:
        if not isinstance(adj, SettlementAdjustment):
            raise TypeError("adjustments must contain SettlementAdjustment instances")
        if adj.amount is None or adj.currency is None:
            raise ValueError(
                "Variation settlement adjustments must carry a monetary amount and currency"
            )
        if adj.currency != resolved_currency:
            raise ValueError(
                f"Adjustment currency {adj.currency!r} does not match settlement currency "
                f"{resolved_currency!r}"
            )
        adjustment_total += adj.amount

    unrounded_total = unrounded_vm + adjustment_total
    signed_total = _round_decimal(unrounded_total, eff_mode, eff_places)

    obligations: tuple[CashObligation, ...]
    if signed_total == 0 and not emit_zero_obligation:
        obligations = ()
    else:
        ob_id = (
            _text(obligation_id, "obligation_id")
            if obligation_id is not None
            else f"{position.contract_id}:{event.value}:{due.isoformat()}:cash"
        )
        if signed_total >= 0:
            payer, receiver, magnitude = position.counterparty_id, position.holder_id, signed_total
        else:
            payer, receiver, magnitude = position.holder_id, position.counterparty_id, -signed_total
        obligations = (
            CashObligation(
                obligation_id=ob_id,
                contract_id=position.contract_id,
                payer_id=payer,
                receiver_id=receiver,
                due_date=due,
                convention_id=convention.convention_id,
                reference_version=convention.version,
                amount=magnitude,
                currency=resolved_currency,
            ),
        )

    metadata: dict[str, object] = {
        "previous_price": prev_ref.price,
        "current_price": curr_ref.price,
        "side": position.side.value,
        "quantity": position.quantity,
        "contract_multiplier": multiplier,
        "effective_quantity": position.quantity * multiplier,
        "unrounded_variation": unrounded_vm,
        "adjustment_total": adjustment_total,
        "unrounded_amount": unrounded_total,
        "signed_amount": signed_total,
        "currency": resolved_currency,
    }
    if quotation_conversion is not None:
        metadata["quote_currency"] = quotation_conversion.quote_currency
        metadata["quotation_factor"] = quotation_conversion.effective_factor
    if convention.method is not result_method:
        metadata["convention_method"] = convention.method.value
    if prev_ref.reference_date is not None:
        metadata["previous_reference_date"] = prev_ref.reference_date
    if curr_ref.reference_date is not None:
        metadata["current_reference_date"] = curr_ref.reference_date
    if extra_metadata:
        metadata.update(extra_metadata)

    return SettlementResult(
        convention_id=convention.convention_id,
        reference_version=convention.version,
        event=event,
        method=result_method,
        settlement_date=due,
        obligations=obligations,
        adjustments=adjustment_tuple,
        is_provisional=is_provisional,
        settlement_period=context.settlement_period if context is not None else None,
        metadata=metadata,
    )


def daily_variation_settlement(
    convention: SettlementConvention,
    *,
    position: FuturesPosition,
    previous_price: PriceInput,
    current_price: PriceInput,
    settlement_date: date,
    contract_multiplier: Decimal | int | None = None,
    quotation_conversion: PriceQuotationConversion | None = None,
    currency: str | None = None,
    rounding_mode: RoundingMode | str | None = None,
    decimal_places: int | None = None,
    obligation_id: str | None = None,
    context: SettlementContext | None = None,
    adjustments: Iterable[SettlementAdjustment] = (),
    is_provisional: bool = False,
    emit_zero_obligation: bool = False,
) -> SettlementResult:
    """Evaluate daily mark-to-market variation settlement (:attr:`SettlementEvent.DAILY_VARIATION`)."""
    return _evaluate_variation_event(
        convention,
        event=SettlementEvent.DAILY_VARIATION,
        position=position,
        previous_price=previous_price,
        current_price=current_price,
        settlement_date=settlement_date,
        contract_multiplier=contract_multiplier,
        quotation_conversion=quotation_conversion,
        currency=currency,
        rounding_mode=rounding_mode,
        decimal_places=decimal_places,
        obligation_id=obligation_id,
        context=context,
        adjustments=adjustments,
        is_provisional=is_provisional,
        emit_zero_obligation=emit_zero_obligation,
    )


def intraday_variation_settlement(
    convention: SettlementConvention,
    *,
    position: FuturesPosition,
    previous_price: PriceInput,
    current_price: PriceInput,
    settlement_date: date,
    intraday_cutoff: datetime | None = None,
    contract_multiplier: Decimal | int | None = None,
    quotation_conversion: PriceQuotationConversion | None = None,
    currency: str | None = None,
    rounding_mode: RoundingMode | str | None = None,
    decimal_places: int | None = None,
    obligation_id: str | None = None,
    context: SettlementContext | None = None,
    adjustments: Iterable[SettlementAdjustment] = (),
    is_provisional: bool = False,
    emit_zero_obligation: bool = False,
) -> SettlementResult:
    """Evaluate intraday variation settlement (:attr:`SettlementEvent.INTRADAY_VARIATION`)."""
    extra: dict[str, object] = {}
    if intraday_cutoff is not None:
        extra["intraday_cutoff"] = UTCTimestamp(intraday_cutoff).value
    return _evaluate_variation_event(
        convention,
        event=SettlementEvent.INTRADAY_VARIATION,
        position=position,
        previous_price=previous_price,
        current_price=current_price,
        settlement_date=settlement_date,
        contract_multiplier=contract_multiplier,
        quotation_conversion=quotation_conversion,
        currency=currency,
        rounding_mode=rounding_mode,
        decimal_places=decimal_places,
        obligation_id=obligation_id,
        context=context,
        adjustments=adjustments,
        is_provisional=is_provisional,
        emit_zero_obligation=emit_zero_obligation,
        extra_metadata=extra,
    )


def final_variation_settlement(
    convention: SettlementConvention,
    *,
    position: FuturesPosition,
    last_settled_price: PriceInput,
    final_settlement_price: PriceInput,
    settlement_date: date,
    contract_multiplier: Decimal | int | None = None,
    quotation_conversion: PriceQuotationConversion | None = None,
    currency: str | None = None,
    rounding_mode: RoundingMode | str | None = None,
    decimal_places: int | None = None,
    obligation_id: str | None = None,
    context: SettlementContext | None = None,
    adjustments: Iterable[SettlementAdjustment] = (),
    is_provisional: bool = False,
    emit_zero_obligation: bool = False,
) -> SettlementResult:
    """Evaluate final variation settlement against the last settled reference (:attr:`SettlementEvent.FINAL_SETTLEMENT`)."""
    return _evaluate_variation_event(
        convention,
        event=SettlementEvent.FINAL_SETTLEMENT,
        position=position,
        previous_price=last_settled_price,
        current_price=final_settlement_price,
        settlement_date=settlement_date,
        contract_multiplier=contract_multiplier,
        quotation_conversion=quotation_conversion,
        currency=currency,
        rounding_mode=rounding_mode,
        decimal_places=decimal_places,
        obligation_id=obligation_id,
        context=context,
        adjustments=adjustments,
        is_provisional=is_provisional,
        emit_zero_obligation=emit_zero_obligation,
    )


def variation_correction_settlement(
    convention: SettlementConvention,
    *,
    position: FuturesPosition,
    original_price: PriceInput,
    corrected_price: PriceInput,
    settlement_date: date,
    reason: str,
    previous_price: PriceInput | None = None,
    original_settled_amount: Decimal | int | None = None,
    reference_obligation_id: str | None = None,
    contract_multiplier: Decimal | int | None = None,
    quotation_conversion: PriceQuotationConversion | None = None,
    currency: str | None = None,
    rounding_mode: RoundingMode | str | None = None,
    decimal_places: int | None = None,
    obligation_id: str | None = None,
    adjustment_id: str | None = None,
    context: SettlementContext | None = None,
    emit_zero_obligation: bool = False,
) -> SettlementResult:
    """Compute a variation settlement correction after a price restatement (:attr:`SettlementEvent.CORRECTION_SETTLEMENT`).

    When ``previous_price`` is supplied, the correction reconciles the rounded
    variation at ``corrected_price`` against the rounded variation originally
    settled at ``original_price`` (or against ``original_settled_amount`` if
    explicitly supplied), avoiding rounding drift. When ``previous_price`` is
    omitted, computes the incremental variation directly from
    ``original_price`` to ``corrected_price``.
    """
    result_method = _validate_variation_convention(convention)
    if not isinstance(position, FuturesPosition):
        raise TypeError("position must be a FuturesPosition")
    if context is not None and not isinstance(context, SettlementContext):
        raise TypeError("context must be a SettlementContext")
    if quotation_conversion is not None and not isinstance(
        quotation_conversion, PriceQuotationConversion
    ):
        raise TypeError("quotation_conversion must be a PriceQuotationConversion")
    _exact_bool(emit_zero_obligation, "emit_zero_obligation")

    due = _exact_date(settlement_date, "settlement_date")
    cleaned_reason = _text(reason, "reason")
    orig_ref = _coerce_price_reference(original_price, "original_price")
    corr_ref = _coerce_price_reference(corrected_price, "corrected_price")
    multiplier = _resolve_multiplier(position, convention, contract_multiplier)
    resolved_currency = _resolve_settlement_currency(
        currency=currency,
        quotation_conversion=quotation_conversion,
        convention=convention,
        current_ref=corr_ref,
        previous_ref=orig_ref,
        context=context,
    )
    eff_mode, eff_places = _resolve_rounding(convention, rounding_mode, decimal_places)

    if original_settled_amount is not None and previous_price is None:
        raise ValueError("original_settled_amount requires previous_price to reconcile against")

    if previous_price is not None:
        prev_ref = _coerce_price_reference(previous_price, "previous_price")
        corrected_total = variation_margin_amount(
            side=position.side,
            quantity=position.quantity,
            current_price=corr_ref,
            previous_price=prev_ref,
            contract_multiplier=multiplier,
            quotation_conversion=quotation_conversion,
            rounding_mode=eff_mode,
            decimal_places=eff_places,
        )
        if original_settled_amount is not None:
            prior_settled = _decimal(original_settled_amount, "original_settled_amount")
        else:
            prior_settled = variation_margin_amount(
                side=position.side,
                quantity=position.quantity,
                current_price=orig_ref,
                previous_price=prev_ref,
                contract_multiplier=multiplier,
                quotation_conversion=quotation_conversion,
                rounding_mode=eff_mode,
                decimal_places=eff_places,
            )
        delta_amount = corrected_total - prior_settled
    else:
        prior_settled = None
        corrected_total = None
        delta_amount = variation_margin_amount(
            side=position.side,
            quantity=position.quantity,
            current_price=corr_ref,
            previous_price=orig_ref,
            contract_multiplier=multiplier,
            quotation_conversion=quotation_conversion,
            rounding_mode=eff_mode,
            decimal_places=eff_places,
        )

    adj_id = (
        _text(adjustment_id, "adjustment_id")
        if adjustment_id is not None
        else f"{position.contract_id}:correction:{due.isoformat()}"
    )
    adjustment = SettlementAdjustment(
        adjustment_id=adj_id,
        adjustment_type="correction",
        amount=delta_amount,
        currency=resolved_currency,
        reason=cleaned_reason,
        effective_date=due,
        reference_obligation_id=reference_obligation_id,
        parameters={
            "original_price": orig_ref.price,
            "corrected_price": corr_ref.price,
        },
    )

    obligations: tuple[CashObligation, ...]
    if delta_amount == 0 and not emit_zero_obligation:
        obligations = ()
    else:
        ob_id = (
            _text(obligation_id, "obligation_id")
            if obligation_id is not None
            else f"{position.contract_id}:{SettlementEvent.CORRECTION_SETTLEMENT.value}:{due.isoformat()}:cash"
        )
        if delta_amount >= 0:
            payer, receiver, magnitude = position.counterparty_id, position.holder_id, delta_amount
        else:
            payer, receiver, magnitude = position.holder_id, position.counterparty_id, -delta_amount
        obligations = (
            CashObligation(
                obligation_id=ob_id,
                contract_id=position.contract_id,
                payer_id=payer,
                receiver_id=receiver,
                due_date=due,
                convention_id=convention.convention_id,
                reference_version=convention.version,
                amount=magnitude,
                currency=resolved_currency,
            ),
        )

    metadata: dict[str, object] = {
        "original_price": orig_ref.price,
        "corrected_price": corr_ref.price,
        "side": position.side.value,
        "quantity": position.quantity,
        "contract_multiplier": multiplier,
        "effective_quantity": position.quantity * multiplier,
        "signed_amount": delta_amount,
        "currency": resolved_currency,
        "reason": cleaned_reason,
    }
    if prior_settled is not None and corrected_total is not None:
        metadata["original_settled_amount"] = prior_settled
        metadata["corrected_settled_amount"] = corrected_total
    if quotation_conversion is not None:
        metadata["quote_currency"] = quotation_conversion.quote_currency
        metadata["quotation_factor"] = quotation_conversion.effective_factor

    return SettlementResult(
        convention_id=convention.convention_id,
        reference_version=convention.version,
        event=SettlementEvent.CORRECTION_SETTLEMENT,
        method=result_method,
        settlement_date=due,
        obligations=obligations,
        adjustments=(adjustment,),
        is_provisional=False,
        settlement_period=context.settlement_period if context is not None else None,
        metadata=metadata,
    )
