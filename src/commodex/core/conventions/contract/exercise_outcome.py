"""Contractual exercise outcome conventions (cash, physical, or underlying position)."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal

from .enums import ExerciseOutcomeType

__all__ = [
    "ExerciseOutcomeConvention",
    "cash_exercise_outcome",
    "futures_exercise_outcome",
    "physical_exercise_outcome",
]


def _opt_text(value: object, name: str) -> str | None:
    if value is None:
        return None
    if not isinstance(value, str):
        raise TypeError(f"{name} must be a string")
    cleaned = value.strip()
    if not cleaned:
        raise ValueError(f"{name} cannot be blank")
    return cleaned


def _decimal(value: object, name: str) -> Decimal:
    if isinstance(value, bool) or isinstance(value, float):
        raise TypeError(f"{name} must be Decimal, int, or str (not {type(value).__name__})")
    if isinstance(value, Decimal):
        result = value
    elif isinstance(value, (int, str)):
        result = Decimal(value)
    else:
        raise TypeError(f"{name} must be Decimal, int, or str (not {type(value).__name__})")
    if not result.is_finite():
        raise ValueError(f"{name} must be finite")
    return result


_POSITION_CREATING_OUTCOMES = frozenset(
    {
        ExerciseOutcomeType.FUTURES_POSITION,
        ExerciseOutcomeType.FORWARD_POSITION,
        ExerciseOutcomeType.SWAP_POSITION,
    }
)


@dataclass(frozen=True, slots=True)
class ExerciseOutcomeConvention:
    """Defines what contractual obligation or position is generated upon exercise."""

    outcome_type: ExerciseOutcomeType
    settlement_convention_id: str | None = None
    underlying_contract_reference: str | None = None
    position_ratio: Decimal = Decimal("1")
    settlement_currency: str | None = None
    delivery_convention_id: str | None = None
    payment_convention_id: str | None = None
    notes: str = ""

    def __post_init__(self) -> None:
        outcome = ExerciseOutcomeType(self.outcome_type)
        ratio = _decimal(self.position_ratio, "position_ratio")
        if ratio <= 0:
            raise ValueError("position_ratio must be positive")
        if not isinstance(self.notes, str):
            raise TypeError("notes must be a string")

        object.__setattr__(self, "outcome_type", outcome)
        object.__setattr__(
            self,
            "settlement_convention_id",
            _opt_text(self.settlement_convention_id, "settlement_convention_id"),
        )
        object.__setattr__(
            self,
            "underlying_contract_reference",
            _opt_text(self.underlying_contract_reference, "underlying_contract_reference"),
        )
        object.__setattr__(self, "position_ratio", ratio)
        object.__setattr__(
            self,
            "settlement_currency",
            _opt_text(self.settlement_currency, "settlement_currency"),
        )
        object.__setattr__(
            self,
            "delivery_convention_id",
            _opt_text(self.delivery_convention_id, "delivery_convention_id"),
        )
        object.__setattr__(
            self,
            "payment_convention_id",
            _opt_text(self.payment_convention_id, "payment_convention_id"),
        )

    @property
    def creates_underlying_position(self) -> bool:
        """Return True when exercise spawns a futures, forward, or swap position."""
        return self.outcome_type in _POSITION_CREATING_OUTCOMES


def cash_exercise_outcome(
    *,
    settlement_currency: str | None = None,
    settlement_convention_id: str | None = None,
    payment_convention_id: str | None = None,
) -> ExerciseOutcomeConvention:
    """Build a cash-payment exercise outcome convention."""
    return ExerciseOutcomeConvention(
        outcome_type=ExerciseOutcomeType.CASH_PAYMENT,
        settlement_currency=settlement_currency,
        settlement_convention_id=settlement_convention_id,
        payment_convention_id=payment_convention_id,
    )


def physical_exercise_outcome(
    *,
    delivery_convention_id: str | None = None,
    settlement_convention_id: str | None = None,
    payment_convention_id: str | None = None,
) -> ExerciseOutcomeConvention:
    """Build a physical-obligation exercise outcome convention."""
    return ExerciseOutcomeConvention(
        outcome_type=ExerciseOutcomeType.PHYSICAL_OBLIGATION,
        delivery_convention_id=delivery_convention_id,
        settlement_convention_id=settlement_convention_id,
        payment_convention_id=payment_convention_id,
    )


def futures_exercise_outcome(
    underlying_contract_reference: str,
    *,
    position_ratio: Decimal = Decimal("1"),
    settlement_convention_id: str | None = None,
) -> ExerciseOutcomeConvention:
    """Build an exercise outcome convention that creates an underlying futures position."""
    return ExerciseOutcomeConvention(
        outcome_type=ExerciseOutcomeType.FUTURES_POSITION,
        underlying_contract_reference=underlying_contract_reference,
        position_ratio=position_ratio,
        settlement_convention_id=settlement_convention_id,
    )
