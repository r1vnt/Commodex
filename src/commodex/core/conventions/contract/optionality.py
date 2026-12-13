"""Contractual optionality conventions: quantity, delivery, quality, take-or-pay,
make-up rights, and swing rights.

Defines reusable contractual terms and bounds only. Valuation of embedded
optionality belongs in downstream pricing models.
"""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal

from .enums import (
    MakeUpPricingBasis,
    OptionHolder,
    SwingPeriodUnit,
    TakeOrPayShortfallTreatment,
)
from .notice_terms import NoticeRule

__all__ = [
    "ContractOptionalityConvention",
    "DeliveryOptionalityRule",
    "MakeUpRightsRule",
    "QualityOptionalityRule",
    "QuantityOptionalityRule",
    "SwingRightsRule",
    "TakeOrPayRule",
]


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


def _text_tuple(values: object, name: str) -> tuple[str, ...]:
    items = tuple(_text(v, f"{name}[]") for v in values)  # type: ignore[union-attr]
    return items


@dataclass(frozen=True, slots=True)
class QuantityOptionalityRule:
    """Contractual minimum/maximum delivery quantity rights (operational volume flexibility)."""

    option_holder: OptionHolder
    nominal_quantity: Decimal | None = None
    quantity_unit: str | None = None
    minimum_quantity: Decimal | None = None
    maximum_quantity: Decimal | None = None
    minimum_fraction: Decimal | None = None
    maximum_fraction: Decimal | None = None
    nomination_notice: NoticeRule | None = None
    quantity_convention_id: str | None = None
    notes: str = ""

    def __post_init__(self) -> None:
        holder = OptionHolder(self.option_holder)
        nom = (
            _decimal(self.nominal_quantity, "nominal_quantity")
            if self.nominal_quantity is not None
            else None
        )
        if nom is not None and nom <= 0:
            raise ValueError("nominal_quantity must be positive")

        min_q = (
            _decimal(self.minimum_quantity, "minimum_quantity")
            if self.minimum_quantity is not None
            else None
        )
        max_q = (
            _decimal(self.maximum_quantity, "maximum_quantity")
            if self.maximum_quantity is not None
            else None
        )
        if min_q is not None and min_q < 0:
            raise ValueError("minimum_quantity must be non-negative")
        if max_q is not None and max_q <= 0:
            raise ValueError("maximum_quantity must be positive")
        if min_q is not None and max_q is not None and min_q > max_q:
            raise ValueError("minimum_quantity must be <= maximum_quantity")

        min_f = (
            _decimal(self.minimum_fraction, "minimum_fraction")
            if self.minimum_fraction is not None
            else None
        )
        max_f = (
            _decimal(self.maximum_fraction, "maximum_fraction")
            if self.maximum_fraction is not None
            else None
        )
        if min_f is not None and min_f < 0:
            raise ValueError("minimum_fraction must be non-negative")
        if max_f is not None and max_f <= 0:
            raise ValueError("maximum_fraction must be positive")
        if min_f is not None and max_f is not None and min_f > max_f:
            raise ValueError("minimum_fraction must be <= maximum_fraction")

        if min_q is None and max_q is None and min_f is None and max_f is None:
            raise ValueError(
                "QuantityOptionalityRule requires at least one absolute or fractional bound"
            )
        if self.nomination_notice is not None and not isinstance(self.nomination_notice, NoticeRule):
            raise TypeError("nomination_notice must be a NoticeRule")
        if not isinstance(self.notes, str):
            raise TypeError("notes must be a string")

        object.__setattr__(self, "option_holder", holder)
        object.__setattr__(self, "nominal_quantity", nom)
        object.__setattr__(self, "quantity_unit", _opt_text(self.quantity_unit, "quantity_unit"))
        object.__setattr__(self, "minimum_quantity", min_q)
        object.__setattr__(self, "maximum_quantity", max_q)
        object.__setattr__(self, "minimum_fraction", min_f)
        object.__setattr__(self, "maximum_fraction", max_f)
        object.__setattr__(
            self,
            "quantity_convention_id",
            _opt_text(self.quantity_convention_id, "quantity_convention_id"),
        )

    def effective_bounds(
        self, nominal_quantity: Decimal | int | str | None = None
    ) -> tuple[Decimal | None, Decimal | None]:
        """Resolve ``(min_quantity, max_quantity)`` using absolute or fractional bounds."""
        ref = (
            _decimal(nominal_quantity, "nominal_quantity")
            if nominal_quantity is not None
            else self.nominal_quantity
        )
        lower = self.minimum_quantity
        if lower is None and self.minimum_fraction is not None and ref is not None:
            lower = ref * self.minimum_fraction
        upper = self.maximum_quantity
        if upper is None and self.maximum_fraction is not None and ref is not None:
            upper = ref * self.maximum_fraction
        return (lower, upper)


@dataclass(frozen=True, slots=True)
class DeliveryOptionalityRule:
    """Contractual rights to elect alternative delivery locations or delivery periods."""

    option_holder: OptionHolder
    primary_location: str | None = None
    alternative_locations: tuple[str, ...] = ()
    primary_period_reference: str | None = None
    alternative_period_references: tuple[str, ...] = ()
    location_differential_reference: str | None = None
    timing_differential_reference: str | None = None
    election_notice: NoticeRule | None = None
    delivery_convention_id: str | None = None
    notes: str = ""

    def __post_init__(self) -> None:
        holder = OptionHolder(self.option_holder)
        alt_locs = _text_tuple(self.alternative_locations, "alternative_locations")
        alt_periods = _text_tuple(
            self.alternative_period_references, "alternative_period_references"
        )
        if not alt_locs and not alt_periods:
            raise ValueError(
                "DeliveryOptionalityRule requires at least one alternative location or period"
            )
        if self.election_notice is not None and not isinstance(self.election_notice, NoticeRule):
            raise TypeError("election_notice must be a NoticeRule")
        if not isinstance(self.notes, str):
            raise TypeError("notes must be a string")

        object.__setattr__(self, "option_holder", holder)
        object.__setattr__(
            self, "primary_location", _opt_text(self.primary_location, "primary_location")
        )
        object.__setattr__(self, "alternative_locations", alt_locs)
        object.__setattr__(
            self,
            "primary_period_reference",
            _opt_text(self.primary_period_reference, "primary_period_reference"),
        )
        object.__setattr__(self, "alternative_period_references", alt_periods)
        object.__setattr__(
            self,
            "location_differential_reference",
            _opt_text(self.location_differential_reference, "location_differential_reference"),
        )
        object.__setattr__(
            self,
            "timing_differential_reference",
            _opt_text(self.timing_differential_reference, "timing_differential_reference"),
        )
        object.__setattr__(
            self,
            "delivery_convention_id",
            _opt_text(self.delivery_convention_id, "delivery_convention_id"),
        )


@dataclass(frozen=True, slots=True)
class QualityOptionalityRule:
    """Contractual right to deliver permitted substitute commodity grades."""

    option_holder: OptionHolder
    base_grade: str
    substitute_grades: tuple[str, ...]
    adjustment_reference: str | None = None
    quality_convention_id: str | None = None
    election_notice: NoticeRule | None = None
    notes: str = ""

    def __post_init__(self) -> None:
        holder = OptionHolder(self.option_holder)
        base = _text(self.base_grade, "base_grade")
        subs = _text_tuple(self.substitute_grades, "substitute_grades")
        if not subs:
            raise ValueError("substitute_grades must contain at least one permitted grade")
        if self.election_notice is not None and not isinstance(self.election_notice, NoticeRule):
            raise TypeError("election_notice must be a NoticeRule")
        if not isinstance(self.notes, str):
            raise TypeError("notes must be a string")

        object.__setattr__(self, "option_holder", holder)
        object.__setattr__(self, "base_grade", base)
        object.__setattr__(self, "substitute_grades", subs)
        object.__setattr__(
            self,
            "adjustment_reference",
            _opt_text(self.adjustment_reference, "adjustment_reference"),
        )
        object.__setattr__(
            self,
            "quality_convention_id",
            _opt_text(self.quality_convention_id, "quality_convention_id"),
        )

    def is_permitted_grade(self, grade: str) -> bool:
        """Return True if ``grade`` is the base grade or an approved substitute grade."""
        cleaned = _text(grade, "grade")
        return cleaned == self.base_grade or cleaned in self.substitute_grades


@dataclass(frozen=True, slots=True)
class TakeOrPayRule:
    """Contractual minimum take obligation (take-or-pay) and shortfall treatment."""

    minimum_take_fraction: Decimal | None = None
    minimum_take_quantity: Decimal | None = None
    contract_quantity_reference: str | None = None
    quantity_unit: str | None = None
    period_unit: SwingPeriodUnit = SwingPeriodUnit.ANNUAL
    shortfall_treatment: TakeOrPayShortfallTreatment = (
        TakeOrPayShortfallTreatment.CASH_SHORTFALL_PAYMENT
    )
    shortfall_price_fraction: Decimal = Decimal("1")
    shortfall_pricing_reference: str | None = None
    make_up_enabled: bool = False
    force_majeure_reduces_minimum: bool = True
    notes: str = ""

    def __post_init__(self) -> None:
        min_f = (
            _decimal(self.minimum_take_fraction, "minimum_take_fraction")
            if self.minimum_take_fraction is not None
            else None
        )
        min_q = (
            _decimal(self.minimum_take_quantity, "minimum_take_quantity")
            if self.minimum_take_quantity is not None
            else None
        )
        if min_f is None and min_q is None:
            raise ValueError(
                "TakeOrPayRule requires minimum_take_fraction or minimum_take_quantity"
            )
        if min_f is not None and (min_f <= 0 or min_f > Decimal("1")):
            raise ValueError("minimum_take_fraction must be in (0, 1]")
        if min_q is not None and min_q <= 0:
            raise ValueError("minimum_take_quantity must be positive")
        shortfall_frac = _decimal(self.shortfall_price_fraction, "shortfall_price_fraction")
        if shortfall_frac <= 0:
            raise ValueError("shortfall_price_fraction must be positive")
        if type(self.make_up_enabled) is not bool:
            raise TypeError("make_up_enabled must be bool")
        if type(self.force_majeure_reduces_minimum) is not bool:
            raise TypeError("force_majeure_reduces_minimum must be bool")
        if not isinstance(self.notes, str):
            raise TypeError("notes must be a string")

        object.__setattr__(self, "minimum_take_fraction", min_f)
        object.__setattr__(self, "minimum_take_quantity", min_q)
        object.__setattr__(
            self,
            "contract_quantity_reference",
            _opt_text(self.contract_quantity_reference, "contract_quantity_reference"),
        )
        object.__setattr__(self, "quantity_unit", _opt_text(self.quantity_unit, "quantity_unit"))
        object.__setattr__(self, "period_unit", SwingPeriodUnit(self.period_unit))
        object.__setattr__(
            self,
            "shortfall_treatment",
            TakeOrPayShortfallTreatment(self.shortfall_treatment),
        )
        object.__setattr__(self, "shortfall_price_fraction", shortfall_frac)
        object.__setattr__(
            self,
            "shortfall_pricing_reference",
            _opt_text(self.shortfall_pricing_reference, "shortfall_pricing_reference"),
        )

    def minimum_take_for(self, contract_quantity: Decimal | int | str | None = None) -> Decimal:
        """Determine contractual minimum take quantity for a period."""
        if self.minimum_take_quantity is not None:
            return self.minimum_take_quantity
        if contract_quantity is None:
            raise ValueError("contract_quantity is required when using minimum_take_fraction")
        cq = _decimal(contract_quantity, "contract_quantity")
        if cq <= 0:
            raise ValueError("contract_quantity must be positive")
        assert self.minimum_take_fraction is not None
        return cq * self.minimum_take_fraction

    def shortfall_quantity(
        self,
        taken_quantity: Decimal | int | str,
        contract_quantity: Decimal | int | str | None = None,
    ) -> Decimal:
        """Calculate take-or-pay shortfall quantity (zero when minimum take is met)."""
        taken = _decimal(taken_quantity, "taken_quantity")
        if taken < 0:
            raise ValueError("taken_quantity must be non-negative")
        minimum = self.minimum_take_for(contract_quantity)
        return max(Decimal("0"), minimum - taken)


@dataclass(frozen=True, slots=True)
class MakeUpRightsRule:
    """Contractually defined deferred entitlement to lift previously paid-for shortfall gas/volumes."""

    carry_forward_periods: int
    period_unit: SwingPeriodUnit = SwingPeriodUnit.ANNUAL
    enabled: bool = True
    maximum_makeup_fraction_per_period: Decimal | None = None
    maximum_makeup_quantity_per_period: Decimal | None = None
    quantity_unit: str | None = None
    pricing_basis: MakeUpPricingBasis = MakeUpPricingBasis.PRICE_DIFFERENTIAL_TRUE_UP
    pricing_reference: str | None = None
    requires_minimum_take_satisfied_first: bool = True
    expires_at_contract_end: bool = True
    extension_for_makeup_permitted: bool = False
    notice_rule: NoticeRule | None = None
    notes: str = ""

    def __post_init__(self) -> None:
        if (
            isinstance(self.carry_forward_periods, bool)
            or not isinstance(self.carry_forward_periods, int)
        ):
            raise TypeError("carry_forward_periods must be an int")
        if self.carry_forward_periods <= 0:
            raise ValueError("carry_forward_periods must be positive")
        for flag_name in (
            "enabled",
            "requires_minimum_take_satisfied_first",
            "expires_at_contract_end",
            "extension_for_makeup_permitted",
        ):
            if type(getattr(self, flag_name)) is not bool:
                raise TypeError(f"{flag_name} must be bool")
        max_f = (
            _decimal(self.maximum_makeup_fraction_per_period, "maximum_makeup_fraction_per_period")
            if self.maximum_makeup_fraction_per_period is not None
            else None
        )
        if max_f is not None and (max_f <= 0 or max_f > Decimal("1")):
            raise ValueError("maximum_makeup_fraction_per_period must be in (0, 1]")
        max_q = (
            _decimal(self.maximum_makeup_quantity_per_period, "maximum_makeup_quantity_per_period")
            if self.maximum_makeup_quantity_per_period is not None
            else None
        )
        if max_q is not None and max_q <= 0:
            raise ValueError("maximum_makeup_quantity_per_period must be positive")
        if self.notice_rule is not None and not isinstance(self.notice_rule, NoticeRule):
            raise TypeError("notice_rule must be a NoticeRule")
        if not isinstance(self.notes, str):
            raise TypeError("notes must be a string")

        object.__setattr__(self, "period_unit", SwingPeriodUnit(self.period_unit))
        object.__setattr__(self, "maximum_makeup_fraction_per_period", max_f)
        object.__setattr__(self, "maximum_makeup_quantity_per_period", max_q)
        object.__setattr__(self, "quantity_unit", _opt_text(self.quantity_unit, "quantity_unit"))
        object.__setattr__(self, "pricing_basis", MakeUpPricingBasis(self.pricing_basis))
        object.__setattr__(
            self, "pricing_reference", _opt_text(self.pricing_reference, "pricing_reference")
        )


@dataclass(frozen=True, slots=True)
class SwingRightsRule:
    """Contractual permitted variation in delivery quantities (per-period and aggregate bounds)."""

    quantity_unit: str
    min_period_quantity: Decimal
    max_period_quantity: Decimal
    option_holder: OptionHolder = OptionHolder.BUYER
    period_unit: SwingPeriodUnit = SwingPeriodUnit.DAILY
    aggregate_period_unit: SwingPeriodUnit = SwingPeriodUnit.ANNUAL
    base_period_quantity: Decimal | None = None
    min_aggregate_quantity: Decimal | None = None
    max_aggregate_quantity: Decimal | None = None
    max_up_swings: int | None = None
    max_down_swings: int | None = None
    max_total_swings: int | None = None
    nomination_notice: NoticeRule | None = None
    ratchet_rule_reference: str | None = None
    notes: str = ""

    def __post_init__(self) -> None:
        min_p = _decimal(self.min_period_quantity, "min_period_quantity")
        max_p = _decimal(self.max_period_quantity, "max_period_quantity")
        if min_p < 0:
            raise ValueError("min_period_quantity must be non-negative")
        if max_p <= 0:
            raise ValueError("max_period_quantity must be positive")
        if min_p > max_p:
            raise ValueError("min_period_quantity must be <= max_period_quantity")

        base_p = (
            _decimal(self.base_period_quantity, "base_period_quantity")
            if self.base_period_quantity is not None
            else None
        )
        if base_p is not None and not (min_p <= base_p <= max_p):
            raise ValueError(
                "base_period_quantity must lie within [min_period_quantity, max_period_quantity]"
            )

        min_a = (
            _decimal(self.min_aggregate_quantity, "min_aggregate_quantity")
            if self.min_aggregate_quantity is not None
            else None
        )
        max_a = (
            _decimal(self.max_aggregate_quantity, "max_aggregate_quantity")
            if self.max_aggregate_quantity is not None
            else None
        )
        if min_a is not None and min_a < 0:
            raise ValueError("min_aggregate_quantity must be non-negative")
        if max_a is not None and max_a <= 0:
            raise ValueError("max_aggregate_quantity must be positive")
        if min_a is not None and max_a is not None and min_a > max_a:
            raise ValueError("min_aggregate_quantity must be <= max_aggregate_quantity")

        for count_name in ("max_up_swings", "max_down_swings", "max_total_swings"):
            count_val = getattr(self, count_name)
            if count_val is not None:
                if isinstance(count_val, bool) or not isinstance(count_val, int):
                    raise TypeError(f"{count_name} must be an int")
                if count_val < 0:
                    raise ValueError(f"{count_name} must be non-negative")

        if self.nomination_notice is not None and not isinstance(self.nomination_notice, NoticeRule):
            raise TypeError("nomination_notice must be a NoticeRule")
        if not isinstance(self.notes, str):
            raise TypeError("notes must be a string")

        object.__setattr__(self, "quantity_unit", _text(self.quantity_unit, "quantity_unit"))
        object.__setattr__(self, "min_period_quantity", min_p)
        object.__setattr__(self, "max_period_quantity", max_p)
        object.__setattr__(self, "option_holder", OptionHolder(self.option_holder))
        object.__setattr__(self, "period_unit", SwingPeriodUnit(self.period_unit))
        object.__setattr__(
            self, "aggregate_period_unit", SwingPeriodUnit(self.aggregate_period_unit)
        )
        object.__setattr__(self, "base_period_quantity", base_p)
        object.__setattr__(self, "min_aggregate_quantity", min_a)
        object.__setattr__(self, "max_aggregate_quantity", max_a)
        object.__setattr__(
            self,
            "ratchet_rule_reference",
            _opt_text(self.ratchet_rule_reference, "ratchet_rule_reference"),
        )

    def is_period_quantity_within_bounds(self, quantity: Decimal | int | str) -> bool:
        """Check whether a nominated period quantity falls within contractual swing bounds."""
        q = _decimal(quantity, "quantity")
        return self.min_period_quantity <= q <= self.max_period_quantity

    def is_aggregate_quantity_within_bounds(self, quantity: Decimal | int | str) -> bool:
        """Check whether a cumulative period quantity respects aggregate swing bounds."""
        q = _decimal(quantity, "quantity")
        if self.min_aggregate_quantity is not None and q < self.min_aggregate_quantity:
            return False
        if self.max_aggregate_quantity is not None and q > self.max_aggregate_quantity:
            return False
        return True


@dataclass(frozen=True, slots=True)
class ContractOptionalityConvention:
    """Container combining reusable contractual optionality rules."""

    quantity_optionality: QuantityOptionalityRule | None = None
    delivery_optionality: DeliveryOptionalityRule | None = None
    quality_optionality: QualityOptionalityRule | None = None
    take_or_pay: TakeOrPayRule | None = None
    make_up_rights: MakeUpRightsRule | None = None
    swing_rights: SwingRightsRule | None = None
    notes: str = ""

    def __post_init__(self) -> None:
        checks = (
            ("quantity_optionality", QuantityOptionalityRule),
            ("delivery_optionality", DeliveryOptionalityRule),
            ("quality_optionality", QualityOptionalityRule),
            ("take_or_pay", TakeOrPayRule),
            ("make_up_rights", MakeUpRightsRule),
            ("swing_rights", SwingRightsRule),
        )
        for attr, expected in checks:
            val = getattr(self, attr)
            if val is not None and not isinstance(val, expected):
                raise TypeError(f"{attr} must be a {expected.__name__}")
        if not isinstance(self.notes, str):
            raise TypeError("notes must be a string")
