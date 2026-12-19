"""Consistent, non-interchangeable direction and sign conventions (Section 14).

Models all nine independent commodity direction domains:
- Trade direction (``BUY``, ``SELL``)
- Position direction (``LONG``, ``SHORT``, ``FLAT``)
- Cash-flow direction (``RECEIVE``, ``PAY``)
- Physical direction (``TAKE_DELIVERY``, ``DELIVER``)
- Financing direction (``BORROW``, ``LEND``)
- Option direction (``HOLDER``, ``WRITER``)
- Storage direction (``INJECT``, ``WITHDRAW``)
- Transportation direction (``ENTRY``, ``EXIT``)
- Entitlement direction (``RECEIVE``, ``TRANSFER``)

Enforces reporting-party sign conventions (Section 14.2) and prevents accidental
double-negation by requiring unsigned non-negative magnitudes when combining
a magnitude with an explicit direction.
"""

from __future__ import annotations

from decimal import Decimal
from enum import Enum, StrEnum
from fractions import Fraction
from typing import Literal, TypeVar

from ...core.units.types import ExposureQuantity, PhysicalQuantity
from ..specifications.identifiers import _text
from .context import _coerce_ratio
from .enums import (
    CashFlowDirection,
    PhysicalDirection,
    PositionDirection,
    TradeDirection,
    ValidationSeverity,
)
from .types import InstrumentValidationIssue, InstrumentValidationResult

__all__ = (
    # Section 14.1 — All 9 independent direction enums
    "TradeDirection",
    "PositionDirection",
    "CashFlowDirection",
    "PhysicalDirection",
    "FinancingDirection",
    "OptionDirection",
    "StorageDirection",
    "TransportationDirection",
    "EntitlementDirection",
    "DirectionType",
    "ALL_DIRECTION_ENUMS",
    # Section 14.3 — All 9 required public functions
    "get_direction_sign",
    "to_signed_quantity",
    "to_unsigned_quantity",
    "reverse_direction",
    "normalise_trade_direction",
    "normalise_position_direction",
    "get_cashflow_direction",
    "get_physical_direction",
    "validate_direction",
)


class FinancingDirection(StrEnum):
    """Commodity financing credit/borrowing direction."""

    LEND = "lend"
    BORROW = "borrow"

    @property
    def sign(self) -> Literal[1, -1]:
        """``+1`` for LEND (asset/claim), ``-1`` for BORROW (liability)."""
        return 1 if self is FinancingDirection.LEND else -1


class OptionDirection(StrEnum):
    """Option contractual exposure direction (distinct from underlying exercise direction)."""

    HOLDER = "holder"
    WRITER = "writer"

    @property
    def sign(self) -> Literal[1, -1]:
        """``+1`` for HOLDER (long optionality), ``-1`` for WRITER (short optionality)."""
        return 1 if self is OptionDirection.HOLDER else -1


class StorageDirection(StrEnum):
    """Physical commodity storage inventory movement direction."""

    INJECT = "inject"
    WITHDRAW = "withdraw"

    @property
    def sign(self) -> Literal[1, -1]:
        """``+1`` for INJECT (inventory increase), ``-1`` for WITHDRAW (inventory decrease)."""
        return 1 if self is StorageDirection.INJECT else -1


class TransportationDirection(StrEnum):
    """Pipeline, grid, or network capacity flow direction."""

    ENTRY = "entry"
    EXIT = "exit"

    @property
    def sign(self) -> Literal[1, -1]:
        """``+1`` for ENTRY, ``-1`` for EXIT."""
        return 1 if self is TransportationDirection.ENTRY else -1


class EntitlementDirection(StrEnum):
    """Transferable commodity certificate, warrant, or allowance direction."""

    RECEIVE = "receive"
    TRANSFER = "transfer"

    @property
    def sign(self) -> Literal[1, -1]:
        """``+1`` for RECEIVE (inflow), ``-1`` for TRANSFER (outflow)."""
        return 1 if self is EntitlementDirection.RECEIVE else -1


DirectionType = (
    TradeDirection
    | PositionDirection
    | CashFlowDirection
    | PhysicalDirection
    | FinancingDirection
    | OptionDirection
    | StorageDirection
    | TransportationDirection
    | EntitlementDirection
)

ALL_DIRECTION_ENUMS: tuple[type[StrEnum], ...] = (
    TradeDirection,
    PositionDirection,
    CashFlowDirection,
    PhysicalDirection,
    FinancingDirection,
    OptionDirection,
    StorageDirection,
    TransportationDirection,
    EntitlementDirection,
)

_POSITIVE_MEMBER: dict[type[StrEnum], StrEnum] = {
    TradeDirection: TradeDirection.BUY,
    PositionDirection: PositionDirection.LONG,
    CashFlowDirection: CashFlowDirection.RECEIVE,
    PhysicalDirection: PhysicalDirection.TAKE_DELIVERY,
    FinancingDirection: FinancingDirection.LEND,
    OptionDirection: OptionDirection.HOLDER,
    StorageDirection: StorageDirection.INJECT,
    TransportationDirection: TransportationDirection.ENTRY,
    EntitlementDirection: EntitlementDirection.RECEIVE,
}

_NEGATIVE_MEMBER: dict[type[StrEnum], StrEnum] = {
    TradeDirection: TradeDirection.SELL,
    PositionDirection: PositionDirection.SHORT,
    CashFlowDirection: CashFlowDirection.PAY,
    PhysicalDirection: PhysicalDirection.DELIVER,
    FinancingDirection: FinancingDirection.BORROW,
    OptionDirection: OptionDirection.WRITER,
    StorageDirection: StorageDirection.WITHDRAW,
    TransportationDirection: TransportationDirection.EXIT,
    EntitlementDirection: EntitlementDirection.TRANSFER,
}

_D = TypeVar("_D", bound=StrEnum)


def _ensure_direction_enum(direction: object) -> DirectionType:
    if isinstance(direction, ALL_DIRECTION_ENUMS):
        return direction  # type: ignore[return-value]
    raise TypeError(
        f"Expected a typed Commodex direction enum (one of {[e.__name__ for e in ALL_DIRECTION_ENUMS]}), "
        f"got {type(direction).__name__}"
    )


# ---------------------------------------------------------------------------
# Section 14.3 — All 9 required public functions
# ---------------------------------------------------------------------------


def get_direction_sign(direction: DirectionType) -> Literal[1, -1, 0]:
    """Return the canonical reporting-party sign (``+1``, ``-1``, or ``0``) for a typed direction."""
    d = _ensure_direction_enum(direction)
    return d.sign  # type: ignore[return-value]


def to_signed_quantity(
    magnitude: Decimal | Fraction | int | str | PhysicalQuantity,
    direction: DirectionType,
) -> Decimal | Fraction | ExposureQuantity:
    """Derive a signed quantity from an unsigned non-negative ``magnitude`` and explicit ``direction``.

    Rejects negative ``magnitude`` inputs to guarantee against accidental double-negation.
    """
    d = _ensure_direction_enum(direction)
    sign = get_direction_sign(d)

    if isinstance(magnitude, PhysicalQuantity):
        raw_mag = _coerce_ratio(magnitude.magnitude, "magnitude")
        assert raw_mag is not None
        if raw_mag < 0:
            raise ValueError(
                "Unsigned magnitude must be non-negative; do not pass a negative quantity alongside a direction"
            )
        return ExposureQuantity(
            raw_mag * sign,
            magnitude.units,
            risk_factor=magnitude.commodity_id,
        )

    val = _coerce_ratio(magnitude, "magnitude")
    if val is None:
        raise ValueError("magnitude is required")
    if val < 0:
        raise ValueError(
            "Unsigned magnitude must be non-negative; do not pass a negative quantity alongside a direction"
        )
    if sign == 0:
        return Decimal("0") if isinstance(val, Decimal) else Fraction(0, 1)
    return val * sign


def to_unsigned_quantity(
    signed_quantity: Decimal | Fraction | int | str | ExposureQuantity,
    *,
    direction_type: type[_D] = PositionDirection,  # type: ignore[assignment]
) -> tuple[Decimal | Fraction, _D]:
    """Decompose a signed quantity into ``(unsigned_magnitude, explicit_direction)``."""
    if direction_type not in _POSITIVE_MEMBER:
        raise TypeError(
            f"direction_type must be one of {[e.__name__ for e in ALL_DIRECTION_ENUMS]}, got {direction_type!r}"
        )

    if isinstance(signed_quantity, ExposureQuantity):
        val = _coerce_ratio(signed_quantity.magnitude, "signed_quantity")
    else:
        val = _coerce_ratio(signed_quantity, "signed_quantity")
    if val is None:
        raise ValueError("signed_quantity is required")

    if val > 0:
        return val, _POSITIVE_MEMBER[direction_type]  # type: ignore[return-value]
    if val < 0:
        return abs(val), _NEGATIVE_MEMBER[direction_type]  # type: ignore[return-value]
    if direction_type is PositionDirection:
        return val, PositionDirection.FLAT  # type: ignore[return-value]
    raise ValueError(
        f"Zero signed quantity cannot unambiguously determine a {direction_type.__name__}"
    )


def reverse_direction(direction: _D) -> _D:
    """Return the exact opposite direction within the same direction domain."""
    d = _ensure_direction_enum(direction)
    # StrEnum members from different domains can compare equal.
    if not d.sign:
        return d
    opposite = _NEGATIVE_MEMBER if d.sign > 0 else _POSITIVE_MEMBER
    return opposite[type(d)]  # type: ignore[return-value]


def normalise_trade_direction(value: TradeDirection | str) -> TradeDirection:
    """Normalise to :class:`TradeDirection`, rejecting unrelated direction enums."""
    if isinstance(value, TradeDirection):
        return value
    if isinstance(value, Enum):
        raise TypeError(
            f"Cannot treat {type(value).__name__} as TradeDirection; direction domains are not interchangeable"
        )
    text = _text(str(value), "trade_direction").lower()
    aliases = {"b": "buy", "s": "sell", "purchase": "buy", "sale": "sell"}
    return TradeDirection(aliases.get(text, text))


def normalise_position_direction(
    value: PositionDirection | str,
    *,
    allow_flat: bool = True,
) -> PositionDirection:
    """Normalise to :class:`PositionDirection`, rejecting unrelated direction enums."""
    if isinstance(value, PositionDirection):
        if not allow_flat and value is PositionDirection.FLAT:
            raise ValueError("FLAT position direction is not permitted when allow_flat=False")
        return value
    if isinstance(value, Enum):
        raise TypeError(
            f"Cannot treat {type(value).__name__} as PositionDirection; direction domains are not interchangeable"
        )
    text = _text(str(value), "position_direction").lower()
    pos = PositionDirection(text)
    if not allow_flat and pos is PositionDirection.FLAT:
        raise ValueError("FLAT position direction is not permitted when allow_flat=False")
    return pos


def get_cashflow_direction(
    value: CashFlowDirection | TradeDirection | Decimal | Fraction | int | str,
) -> CashFlowDirection:
    """Resolve the reporting-party :class:`CashFlowDirection` (``RECEIVE`` or ``PAY``).

    - ``CashFlowDirection`` / ``"pay"`` / ``"receive"`` -> returned directly.
    - Signed numeric amount -> positive is ``RECEIVE``, negative is ``PAY``.
    - ``TradeDirection`` -> ``BUY`` pays purchase consideration (``PAY``), ``SELL`` receives (``RECEIVE``).
    - Other direction enums (e.g., ``OptionDirection``, ``StorageDirection``) are rejected to prevent
      invalid cross-domain assumptions.
    """
    if isinstance(value, CashFlowDirection):
        return value
    if isinstance(value, TradeDirection):
        return CashFlowDirection.PAY if value is TradeDirection.BUY else CashFlowDirection.RECEIVE
    if isinstance(value, Enum):
        raise TypeError(
            f"Cannot infer CashFlowDirection directly from {type(value).__name__}; specify cash-flow direction explicitly"
        )
    if isinstance(value, (Decimal, Fraction, int)) and not isinstance(value, bool):
        amt = _coerce_ratio(value, "amount")
        assert amt is not None
        if amt > 0:
            return CashFlowDirection.RECEIVE
        if amt < 0:
            return CashFlowDirection.PAY
        raise ValueError("Zero cash amount has no unambiguous CashFlowDirection")
    text = _text(str(value), "cashflow_direction").lower()
    return CashFlowDirection(text)


def get_physical_direction(
    value: PhysicalDirection | TradeDirection | Decimal | Fraction | int | str,
) -> PhysicalDirection:
    """Resolve the reporting-party :class:`PhysicalDirection` (``TAKE_DELIVERY`` or ``DELIVER``).

    - ``PhysicalDirection`` / ``"deliver"`` / ``"take_delivery"`` -> returned directly.
    - Signed physical flow quantity -> positive is ``TAKE_DELIVERY``, negative is ``DELIVER``.
    - ``TradeDirection`` -> ``BUY`` takes delivery (``TAKE_DELIVERY``), ``SELL`` delivers (``DELIVER``).
    - ``OptionDirection`` and other non-physical direction enums are rejected because exercise outcomes
      depend on option right and settlement terms.
    """
    if isinstance(value, PhysicalDirection):
        return value
    if isinstance(value, TradeDirection):
        return PhysicalDirection.TAKE_DELIVERY if value is TradeDirection.BUY else PhysicalDirection.DELIVER
    if isinstance(value, Enum):
        raise TypeError(
            f"Cannot infer PhysicalDirection directly from {type(value).__name__}; specify physical direction explicitly"
        )
    if isinstance(value, (Decimal, Fraction, int)) and not isinstance(value, bool):
        qty = _coerce_ratio(value, "quantity")
        assert qty is not None
        if qty > 0:
            return PhysicalDirection.TAKE_DELIVERY
        if qty < 0:
            return PhysicalDirection.DELIVER
        raise ValueError("Zero physical quantity has no unambiguous PhysicalDirection")
    text = _text(str(value), "physical_direction").lower()
    return PhysicalDirection(text)


def validate_direction(
    direction: object,
    *,
    expected_type: type[StrEnum] | None = None,
    magnitude: Decimal | Fraction | int | None = None,
) -> InstrumentValidationResult:
    """Validate that ``direction`` belongs to the expected domain and does not risk double-negation."""
    issues: list[InstrumentValidationIssue] = []

    if expected_type is not None:
        if expected_type not in ALL_DIRECTION_ENUMS:
            raise TypeError(f"expected_type must be a Commodex direction enum, got {expected_type!r}")
        if not isinstance(direction, expected_type):
            issues.append(
                InstrumentValidationIssue(
                    code="DIR_WRONG_DOMAIN",
                    severity=ValidationSeverity.ERROR,
                    message=(
                        f"Expected {expected_type.__name__}, got {type(direction).__name__} ({direction!r}); "
                        f"direction domains are not interchangeable"
                    ),
                    field_path="direction",
                )
            )
    elif not isinstance(direction, ALL_DIRECTION_ENUMS):
        issues.append(
            InstrumentValidationIssue(
                code="DIR_INVALID_TYPE",
                severity=ValidationSeverity.ERROR,
                message=f"Expected a typed Commodex direction enum, got {type(direction).__name__} ({direction!r})",
                field_path="direction",
            )
        )

    if magnitude is not None:
        try:
            mag = _coerce_ratio(magnitude, "magnitude")
        except (TypeError, ValueError) as exc:
            issues.append(
                InstrumentValidationIssue(
                    code="DIR_INVALID_MAGNITUDE",
                    severity=ValidationSeverity.ERROR,
                    message=str(exc),
                    field_path="magnitude",
                )
            )
        else:
            if mag is not None and mag < 0:
                issues.append(
                    InstrumentValidationIssue(
                        code="DIR_NEGATIVE_MAGNITUDE_DOUBLE_SIGN",
                        severity=ValidationSeverity.ERROR,
                        message=(
                            "Negative magnitude paired with explicit direction risks double-negation; "
                            "store unsigned magnitude >= 0 alongside explicit direction"
                        ),
                        field_path="magnitude",
                    )
                )

    has_errors = any(i.severity is ValidationSeverity.ERROR for i in issues)
    return InstrumentValidationResult(is_valid=not has_errors, issues=tuple(issues))
