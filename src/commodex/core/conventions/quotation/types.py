"""Core quotation convention types and canonical market quotation presets.

Covers all 14 canonical commodity quotation conventions—including currency minor
unit scales (such as ``US cents/bushel`` vs ``USD/bushel`` and ``GBp/therm`` vs
``GBP/therm``), capacity charges, charter rates, lot quotes, benchmark
differentials, index points, percentages of benchmark, and basis points.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import Decimal
from typing import cast

from ...calendar.provenance import freeze_audit_value
from ...calendar.types import UTCTimestamp
from ..enums import RoundingMode
from ..types import (
    ConventionContext,
    ConventionId,
    ConventionMetadata,
    ConventionReference,
    ConventionVersion,
    EffectivePeriod,
)
from .enums import (
    NegativePricePolicy,
    PriceBasisKind,
    PriceDirection,
    QuotationBasisType,
    QuotationFormatStyle,
    QuotationPreset,
    QuotationStyle,
)
from .negative_prices import PriceBounds, validate_price_bounds
from .price_basis import PriceBasisRule
from .price_direction import PriceDirectionRule
from .price_scale import PriceScale, from_major_currency_price, to_major_currency_price
from .quotation_basis import QuotationBasis
from .quotation_format import QuotationFormat
from .rounding import QuotationRoundingRule, round_quote_price
from .tick_size import TickSizeRule, derive_tick_value

__all__ = [
    "NegativePricePolicy",
    "PriceBasisKind",
    "PriceDirection",
    "QuotationBasisType",
    "QuotationContext",
    "QuotationConvention",
    "QuotationFormatStyle",
    "QuotationPreset",
    "QuotationReference",
    "QuotationStyle",
    "default_quotation_convention",
]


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


def _freeze(data: Mapping[str, object]) -> Mapping[str, object]:
    if not isinstance(data, Mapping):
        raise TypeError("Expected a mapping")
    return cast(Mapping[str, object], freeze_audit_value(data))


@dataclass(frozen=True, slots=True)
class QuotationReference:
    """Explicit identifier and optional version for a quotation convention."""

    convention_id: ConventionId | str
    version: ConventionVersion | str | None = None

    def __post_init__(self) -> None:
        object.__setattr__(self, "convention_id", ConventionId(self.convention_id))
        if self.version is not None:
            object.__setattr__(self, "version", ConventionVersion(self.version))

    def to_convention_reference(self) -> ConventionReference:
        return ConventionReference(self.convention_id, self.version)


@dataclass(frozen=True, slots=True)
class QuotationContext:
    """Market context for resolving or applying a quotation convention."""

    commodity_id: str | None = None
    product_id: str | None = None
    exchange_id: str | None = None
    market_id: str | None = None
    delivery_location: str | None = None
    currency: str | None = None
    effective_date: date | None = None
    as_of: datetime | None = None
    convention_context: ConventionContext | None = None
    parameters: Mapping[str, object] = field(default_factory=dict)

    def __post_init__(self) -> None:
        for attr in (
            "commodity_id",
            "product_id",
            "exchange_id",
            "market_id",
            "delivery_location",
            "currency",
        ):
            object.__setattr__(self, attr, _opt_text(getattr(self, attr), attr))
        if self.effective_date is not None:
            _exact_date(self.effective_date, "effective_date")
        if self.as_of is not None:
            object.__setattr__(self, "as_of", UTCTimestamp(self.as_of).value)
        if self.convention_context is not None and not isinstance(
            self.convention_context, ConventionContext
        ):
            raise TypeError("convention_context must be a ConventionContext")
        object.__setattr__(self, "parameters", _freeze(self.parameters))


@dataclass(frozen=True, slots=True)
class QuotationConvention:
    """Commercial and market interpretation of a commodity quotation.

    Dimensional conversion is delegated to :mod:`commodex.core.units` through
    :attr:`price_scale` and :attr:`pint_unit_expression`, while this record
    governs quote scale, tick size, tick value, display precision, currency,
    unit interpretation, direction, and price bounds.
    """

    convention_id: ConventionId | str
    version: ConventionVersion | str
    quotation_label: str
    style: QuotationStyle | str
    price_scale: PriceScale
    price_basis: PriceBasisRule
    quotation_basis: QuotationBasis
    tick_size_rule: TickSizeRule
    price_direction: PriceDirectionRule
    price_bounds: PriceBounds
    quotation_format: QuotationFormat
    rounding_rule: QuotationRoundingRule
    quotation_currency: str | None = None
    major_currency: str | None = None
    quotation_unit: str | None = None
    pint_unit_expression: str | None = None
    contract_size: Decimal | None = None
    effective_period: EffectivePeriod = EffectivePeriod()
    metadata: ConventionMetadata = ConventionMetadata()
    parameters: Mapping[str, object] = field(default_factory=dict)

    def __post_init__(self) -> None:
        object.__setattr__(self, "convention_id", ConventionId(self.convention_id))
        object.__setattr__(self, "version", ConventionVersion(self.version))
        object.__setattr__(self, "quotation_label", _text(self.quotation_label, "quotation_label"))
        object.__setattr__(self, "style", QuotationStyle(self.style))
        if not isinstance(self.price_scale, PriceScale):
            raise TypeError("price_scale must be a PriceScale")
        if not isinstance(self.price_basis, PriceBasisRule):
            raise TypeError("price_basis must be a PriceBasisRule")
        if not isinstance(self.quotation_basis, QuotationBasis):
            raise TypeError("quotation_basis must be a QuotationBasis")
        if not isinstance(self.tick_size_rule, TickSizeRule):
            raise TypeError("tick_size_rule must be a TickSizeRule")
        if not isinstance(self.price_direction, PriceDirectionRule):
            raise TypeError("price_direction must be a PriceDirectionRule")
        if not isinstance(self.price_bounds, PriceBounds):
            raise TypeError("price_bounds must be a PriceBounds")
        if not isinstance(self.quotation_format, QuotationFormat):
            raise TypeError("quotation_format must be a QuotationFormat")
        if not isinstance(self.rounding_rule, QuotationRoundingRule):
            raise TypeError("rounding_rule must be a QuotationRoundingRule")

        q_ccy = _opt_text(self.quotation_currency, "quotation_currency")
        m_ccy = _opt_text(self.major_currency, "major_currency")
        if q_ccy is None and self.price_scale.quote_currency is not None:
            q_ccy = self.price_scale.quote_currency
        if m_ccy is None and self.price_scale.major_currency is not None:
            m_ccy = self.price_scale.major_currency
        if (
            self.price_scale.quote_currency is not None
            and q_ccy != self.price_scale.quote_currency
        ):
            raise ValueError(
                f"quotation_currency {q_ccy!r} conflicts with price_scale.quote_currency "
                f"{self.price_scale.quote_currency!r}"
            )
        if (
            self.price_scale.major_currency is not None
            and m_ccy != self.price_scale.major_currency
        ):
            raise ValueError(
                f"major_currency {m_ccy!r} conflicts with price_scale.major_currency "
                f"{self.price_scale.major_currency!r}"
            )
        object.__setattr__(self, "quotation_currency", q_ccy)
        object.__setattr__(self, "major_currency", m_ccy)
        object.__setattr__(self, "quotation_unit", _opt_text(self.quotation_unit, "quotation_unit"))
        object.__setattr__(
            self,
            "pint_unit_expression",
            _opt_text(self.pint_unit_expression, "pint_unit_expression")
            or self.price_scale.pint_quote_unit,
        )
        if self.contract_size is not None:
            object.__setattr__(
                self,
                "contract_size",
                _decimal(self.contract_size, "contract_size", allow_negative=False, allow_zero=False),
            )
        if not isinstance(self.effective_period, EffectivePeriod):
            raise TypeError("effective_period must be an EffectivePeriod")
        if not isinstance(self.metadata, ConventionMetadata):
            raise TypeError("metadata must be ConventionMetadata")
        object.__setattr__(self, "parameters", _freeze(self.parameters))

    @property
    def reference(self) -> QuotationReference:
        return QuotationReference(self.convention_id, self.version)

    @property
    def display_precision(self) -> int:
        return self.quotation_format.display_precision

    @property
    def minimum_price_increment(self) -> Decimal:
        return self.tick_size_rule.tick_size

    def tick_value(
        self,
        contract_size: Decimal | int | None = None,
        *,
        price: Decimal | int | None = None,
    ) -> Decimal:
        """Derive the monetary tick value in major currency for ``contract_size``."""
        size = contract_size if contract_size is not None else self.contract_size
        if size is None:
            raise ValueError("contract_size must be supplied or configured on the convention")
        tick = self.tick_size_rule.increment_for(price)
        return derive_tick_value(tick, size, price_scale=self.price_scale)

    def to_major_currency(self, quoted_price: Decimal | int) -> Decimal:
        """Convert a quoted price to major-currency terms via ``commodex.core.units``."""
        return to_major_currency_price(quoted_price, self.price_scale)

    def from_major_currency(self, major_price: Decimal | int) -> Decimal:
        """Convert a major-currency price into this convention's quoted scale."""
        return from_major_currency_price(major_price, self.price_scale)

    def round_price(self, price: Decimal | int) -> Decimal:
        """Align ``price`` to this convention's tick and display rounding rule."""
        return round_quote_price(price, self.rounding_rule)

    def format_price(self, price: Decimal | int, *, include_suffix: bool = True) -> str:
        """Render ``price`` using this convention's display format."""
        return self.quotation_format.format_quote(
            price,
            rounding_mode=self.rounding_rule.mode,
            include_suffix=include_suffix,
        )

    def validate_price(
        self,
        price: Decimal | int,
        *,
        check_tick: bool = True,
        check_bounds: bool = True,
    ) -> None:
        """Validate ``price`` against this convention's bounds and minimum increment."""
        if check_bounds:
            validate_price_bounds(price, self.price_bounds)
        if check_tick and not self.tick_size_rule.is_valid_tick(price):
            tick = self.tick_size_rule.increment_for(price)
            raise ValueError(
                f"Quoted price {price} is not an integer multiple of tick size {tick}"
            )


def default_quotation_convention(
    preset: QuotationPreset | str,
    *,
    convention_id: ConventionId | str | None = None,
    version: ConventionVersion | str = "1",
    contract_size: Decimal | int | None = None,
    benchmark_id: str | None = None,
) -> QuotationConvention:
    """Build a canonical :class:`QuotationConvention` for any of the 14 supported presets."""
    p = QuotationPreset(preset)
    cid = convention_id if convention_id is not None else f"QUOTE-{p.value.upper()}"

    if p is QuotationPreset.USD_PER_BBL:
        return QuotationConvention(
            convention_id=cid,
            version=version,
            quotation_label="USD/bbl",
            style=QuotationStyle.CURRENCY_PER_UNIT,
            quotation_currency="USD",
            major_currency="USD",
            quotation_unit="bbl",
            pint_unit_expression="USD/bbl",
            price_scale=PriceScale.major("USD", scale_label="USD/bbl", pint_unit="USD/bbl"),
            price_basis=PriceBasisRule(PriceBasisKind.OUTRIGHT, description="Currency per petroleum barrel"),
            quotation_basis=QuotationBasis(QuotationBasisType.FLAT_PRICE),
            tick_size_rule=TickSizeRule(Decimal("0.01"), unit_label="USD/bbl"),
            price_direction=PriceDirectionRule(PriceDirection.STANDARD),
            price_bounds=PriceBounds(NegativePricePolicy.ALLOWED),
            quotation_format=QuotationFormat(display_precision=2, unit_suffix="USD/bbl"),
            rounding_rule=QuotationRoundingRule(RoundingMode.HALF_UP, tick_size=Decimal("0.01"), display_precision=2),
            contract_size=contract_size,
        )

    if p is QuotationPreset.USD_PER_MMBTU:
        return QuotationConvention(
            convention_id=cid,
            version=version,
            quotation_label="USD/MMBtu",
            style=QuotationStyle.CURRENCY_PER_UNIT,
            quotation_currency="USD",
            major_currency="USD",
            quotation_unit="MMBtu",
            pint_unit_expression="USD/MMBtu",
            price_scale=PriceScale.major("USD", scale_label="USD/MMBtu", pint_unit="USD/MMBtu"),
            price_basis=PriceBasisRule(PriceBasisKind.OUTRIGHT, description="Currency per energy quantity"),
            quotation_basis=QuotationBasis(QuotationBasisType.HUB),
            tick_size_rule=TickSizeRule(Decimal("0.001"), unit_label="USD/MMBtu"),
            price_direction=PriceDirectionRule(PriceDirection.STANDARD),
            price_bounds=PriceBounds(NegativePricePolicy.ALLOWED),
            quotation_format=QuotationFormat(display_precision=3, unit_suffix="USD/MMBtu"),
            rounding_rule=QuotationRoundingRule(RoundingMode.HALF_UP, tick_size=Decimal("0.001"), display_precision=3),
            contract_size=contract_size,
        )

    if p is QuotationPreset.EUR_PER_MWH:
        return QuotationConvention(
            convention_id=cid,
            version=version,
            quotation_label="EUR/MWh",
            style=QuotationStyle.CURRENCY_PER_UNIT,
            quotation_currency="EUR",
            major_currency="EUR",
            quotation_unit="MWh",
            pint_unit_expression="EUR/MWh",
            price_scale=PriceScale.major("EUR", scale_label="EUR/MWh", pint_unit="EUR/MWh"),
            price_basis=PriceBasisRule(PriceBasisKind.OUTRIGHT, description="Currency per delivered energy"),
            quotation_basis=QuotationBasis(QuotationBasisType.DELIVERED),
            tick_size_rule=TickSizeRule(Decimal("0.01"), unit_label="EUR/MWh"),
            price_direction=PriceDirectionRule(PriceDirection.STANDARD),
            price_bounds=PriceBounds(NegativePricePolicy.ALLOWED),
            quotation_format=QuotationFormat(display_precision=2, unit_suffix="EUR/MWh"),
            rounding_rule=QuotationRoundingRule(RoundingMode.HALF_UP, tick_size=Decimal("0.01"), display_precision=2),
            contract_size=contract_size,
        )

    if p is QuotationPreset.GBP_PENCE_PER_THERM:
        return QuotationConvention(
            convention_id=cid,
            version=version,
            quotation_label="GBp/therm",
            style=QuotationStyle.CURRENCY_PER_UNIT,
            quotation_currency="GBp",
            major_currency="GBP",
            quotation_unit="therm",
            pint_unit_expression="GBp/therm",
            price_scale=PriceScale.minor(
                "GBp",
                "GBP",
                divisor=100,
                scale_label="GBp/therm",
                pint_quote_unit="GBp/therm",
                pint_major_unit="GBP/therm",
            ),
            price_basis=PriceBasisRule(
                PriceBasisKind.OUTRIGHT, description="Currency minor unit per thermal unit"
            ),
            quotation_basis=QuotationBasis(QuotationBasisType.HUB),
            tick_size_rule=TickSizeRule(Decimal("0.01"), unit_label="GBp/therm"),
            price_direction=PriceDirectionRule(PriceDirection.STANDARD),
            price_bounds=PriceBounds(NegativePricePolicy.ALLOWED),
            quotation_format=QuotationFormat(display_precision=2, unit_suffix="GBp/therm"),
            rounding_rule=QuotationRoundingRule(RoundingMode.HALF_UP, tick_size=Decimal("0.01"), display_precision=2),
            contract_size=contract_size,
        )

    if p is QuotationPreset.US_CENTS_PER_BUSHEL:
        return QuotationConvention(
            convention_id=cid,
            version=version,
            quotation_label="US cents/bushel",
            style=QuotationStyle.CURRENCY_PER_UNIT,
            quotation_currency="USc",
            major_currency="USD",
            quotation_unit="bushel",
            pint_unit_expression="USD_cent/bushel",
            price_scale=PriceScale.minor(
                "USc",
                "USD",
                divisor=100,
                scale_label="US cents/bushel",
                pint_quote_unit="USD_cent/bushel",
                pint_major_unit="USD/bushel",
            ),
            price_basis=PriceBasisRule(PriceBasisKind.OUTRIGHT, description="Agricultural quotation"),
            quotation_basis=QuotationBasis(QuotationBasisType.FLAT_PRICE),
            tick_size_rule=TickSizeRule(Decimal("0.25"), unit_label="US cents/bushel"),
            price_direction=PriceDirectionRule(PriceDirection.STANDARD),
            price_bounds=PriceBounds(NegativePricePolicy.PROHIBITED, allow_zero=False),
            quotation_format=QuotationFormat(display_precision=2, unit_suffix="US cents/bushel"),
            rounding_rule=QuotationRoundingRule(RoundingMode.HALF_UP, tick_size=Decimal("0.25"), display_precision=2),
            contract_size=contract_size,
        )

    if p is QuotationPreset.USD_PER_TONNE:
        return QuotationConvention(
            convention_id=cid,
            version=version,
            quotation_label="USD/tonne",
            style=QuotationStyle.CURRENCY_PER_UNIT,
            quotation_currency="USD",
            major_currency="USD",
            quotation_unit="tonne",
            pint_unit_expression="USD/tonne",
            price_scale=PriceScale.major("USD", scale_label="USD/tonne", pint_unit="USD/tonne"),
            price_basis=PriceBasisRule(PriceBasisKind.OUTRIGHT, description="Mass-based quotation"),
            quotation_basis=QuotationBasis(QuotationBasisType.WAREHOUSE),
            tick_size_rule=TickSizeRule(Decimal("0.25"), unit_label="USD/tonne"),
            price_direction=PriceDirectionRule(PriceDirection.STANDARD),
            price_bounds=PriceBounds(NegativePricePolicy.PROHIBITED, allow_zero=False),
            quotation_format=QuotationFormat(display_precision=2, unit_suffix="USD/tonne"),
            rounding_rule=QuotationRoundingRule(RoundingMode.HALF_UP, tick_size=Decimal("0.25"), display_precision=2),
            contract_size=contract_size,
        )

    if p is QuotationPreset.USD_PER_TROY_OUNCE:
        return QuotationConvention(
            convention_id=cid,
            version=version,
            quotation_label="USD/troy ounce",
            style=QuotationStyle.CURRENCY_PER_UNIT,
            quotation_currency="USD",
            major_currency="USD",
            quotation_unit="troy_ounce",
            pint_unit_expression="USD/troy_ounce",
            price_scale=PriceScale.major("USD", scale_label="USD/troy ounce", pint_unit="USD/troy_ounce"),
            price_basis=PriceBasisRule(PriceBasisKind.OUTRIGHT, description="Precious metals quotation"),
            quotation_basis=QuotationBasis(QuotationBasisType.FLAT_PRICE),
            tick_size_rule=TickSizeRule(Decimal("0.10"), unit_label="USD/troy ounce"),
            price_direction=PriceDirectionRule(PriceDirection.STANDARD),
            price_bounds=PriceBounds(NegativePricePolicy.PROHIBITED, allow_zero=False),
            quotation_format=QuotationFormat(display_precision=2, unit_suffix="USD/troy ounce"),
            rounding_rule=QuotationRoundingRule(RoundingMode.HALF_UP, tick_size=Decimal("0.10"), display_precision=2),
            contract_size=contract_size,
        )

    if p is QuotationPreset.USD_PER_DAY:
        return QuotationConvention(
            convention_id=cid,
            version=version,
            quotation_label="USD/day",
            style=QuotationStyle.CURRENCY_PER_TIME,
            quotation_currency="USD",
            major_currency="USD",
            quotation_unit="day",
            pint_unit_expression="USD/day",
            price_scale=PriceScale.major("USD", scale_label="USD/day", pint_unit="USD/day"),
            price_basis=PriceBasisRule(PriceBasisKind.CHARTER_RATE, description="Freight or charter quotation"),
            quotation_basis=QuotationBasis(QuotationBasisType.TIME_CHARTER),
            tick_size_rule=TickSizeRule(Decimal("1"), unit_label="USD/day"),
            price_direction=PriceDirectionRule(PriceDirection.STANDARD),
            price_bounds=PriceBounds(NegativePricePolicy.ZERO_FLOOR),
            quotation_format=QuotationFormat(display_precision=0, unit_suffix="USD/day"),
            rounding_rule=QuotationRoundingRule(RoundingMode.HALF_UP, tick_size=Decimal("1"), display_precision=0),
            contract_size=contract_size,
        )

    if p is QuotationPreset.USD_PER_LOT:
        return QuotationConvention(
            convention_id=cid,
            version=version,
            quotation_label="USD/lot",
            style=QuotationStyle.CURRENCY_PER_LOT,
            quotation_currency="USD",
            major_currency="USD",
            quotation_unit="lot",
            pint_unit_expression=None,
            price_scale=PriceScale.major("USD", scale_label="USD/lot"),
            price_basis=PriceBasisRule(PriceBasisKind.LOT_PRICE, description="Contract lot quotation"),
            quotation_basis=QuotationBasis(QuotationBasisType.FLAT_PRICE),
            tick_size_rule=TickSizeRule(Decimal("0.01"), unit_label="USD/lot"),
            price_direction=PriceDirectionRule(PriceDirection.STANDARD),
            price_bounds=PriceBounds(NegativePricePolicy.ALLOWED),
            quotation_format=QuotationFormat(display_precision=2, unit_suffix="USD/lot"),
            rounding_rule=QuotationRoundingRule(RoundingMode.HALF_UP, tick_size=Decimal("0.01"), display_precision=2),
            contract_size=contract_size,
        )

    if p is QuotationPreset.EUR_PER_MW_PER_MONTH:
        return QuotationConvention(
            convention_id=cid,
            version=version,
            quotation_label="EUR/MW/month",
            style=QuotationStyle.CAPACITY_CHARGE,
            quotation_currency="EUR",
            major_currency="EUR",
            quotation_unit="MW/month",
            pint_unit_expression="EUR/MW/month",
            price_scale=PriceScale.major("EUR", scale_label="EUR/MW/month", pint_unit="EUR/MW/month"),
            price_basis=PriceBasisRule(PriceBasisKind.CAPACITY, description="Capacity charge quotation"),
            quotation_basis=QuotationBasis(QuotationBasisType.CAPACITY_RESERVATION),
            tick_size_rule=TickSizeRule(Decimal("0.01"), unit_label="EUR/MW/month"),
            price_direction=PriceDirectionRule(PriceDirection.STANDARD),
            price_bounds=PriceBounds(NegativePricePolicy.ZERO_FLOOR),
            quotation_format=QuotationFormat(display_precision=2, unit_suffix="EUR/MW/month"),
            rounding_rule=QuotationRoundingRule(RoundingMode.HALF_UP, tick_size=Decimal("0.01"), display_precision=2),
            contract_size=contract_size,
        )

    if p is QuotationPreset.USD_PER_MMBTU_PREMIUM:
        return QuotationConvention(
            convention_id=cid,
            version=version,
            quotation_label="USD/MMBtu premium",
            style=QuotationStyle.BENCHMARK_DIFFERENTIAL,
            quotation_currency="USD",
            major_currency="USD",
            quotation_unit="MMBtu",
            pint_unit_expression="USD/MMBtu",
            price_scale=PriceScale.major("USD", scale_label="USD/MMBtu premium", pint_unit="USD/MMBtu"),
            price_basis=PriceBasisRule(
                PriceBasisKind.DIFFERENTIAL,
                benchmark_id=benchmark_id,
                reference_unit="USD/MMBtu",
                description="Benchmark differential",
            ),
            quotation_basis=QuotationBasis(
                QuotationBasisType.BENCHMARK_PLUS_DIFFERENTIAL, benchmark_id=benchmark_id
            ),
            tick_size_rule=TickSizeRule(Decimal("0.0025"), unit_label="USD/MMBtu"),
            price_direction=PriceDirectionRule(PriceDirection.PREMIUM_DISCOUNT),
            price_bounds=PriceBounds(NegativePricePolicy.ALLOWED),
            quotation_format=QuotationFormat(
                display_precision=4, unit_suffix="USD/MMBtu", show_sign=True
            ),
            rounding_rule=QuotationRoundingRule(RoundingMode.HALF_UP, tick_size=Decimal("0.0025"), display_precision=4),
            contract_size=contract_size,
        )

    if p is QuotationPreset.INDEX_POINTS:
        return QuotationConvention(
            convention_id=cid,
            version=version,
            quotation_label="Index points",
            style=QuotationStyle.INDEX_POINTS,
            quotation_currency=None,
            major_currency=None,
            quotation_unit="index_point",
            pint_unit_expression=None,
            price_scale=PriceScale.dimensionless("Index points"),
            price_basis=PriceBasisRule(
                PriceBasisKind.INDEX_POINTS, benchmark_id=benchmark_id, description="Index-based quotation"
            ),
            quotation_basis=QuotationBasis(QuotationBasisType.INDEX_LEVEL, benchmark_id=benchmark_id),
            tick_size_rule=TickSizeRule(Decimal("0.01"), unit_label="pts"),
            price_direction=PriceDirectionRule(PriceDirection.STANDARD),
            price_bounds=PriceBounds(NegativePricePolicy.ZERO_FLOOR),
            quotation_format=QuotationFormat(
                display_precision=2, style=QuotationFormatStyle.POINTS, unit_suffix="pts"
            ),
            rounding_rule=QuotationRoundingRule(RoundingMode.HALF_UP, tick_size=Decimal("0.01"), display_precision=2),
            contract_size=contract_size,
        )

    if p is QuotationPreset.PERCENTAGE_OF_BENCHMARK:
        return QuotationConvention(
            convention_id=cid,
            version=version,
            quotation_label="Percentage of benchmark",
            style=QuotationStyle.PERCENTAGE_OF_BENCHMARK,
            quotation_currency=None,
            major_currency=None,
            quotation_unit="percent",
            pint_unit_expression=None,
            price_scale=PriceScale.dimensionless("Percentage of benchmark", factor=Decimal("0.01")),
            price_basis=PriceBasisRule(
                PriceBasisKind.RELATIVE_PERCENTAGE,
                benchmark_id=benchmark_id,
                description="Relative quotation expressed as percentage of benchmark",
            ),
            quotation_basis=QuotationBasis(
                QuotationBasisType.PERCENTAGE_PAYABILITY, benchmark_id=benchmark_id
            ),
            tick_size_rule=TickSizeRule(Decimal("0.01"), unit_label="%"),
            price_direction=PriceDirectionRule(PriceDirection.STANDARD),
            price_bounds=PriceBounds(NegativePricePolicy.ZERO_FLOOR),
            quotation_format=QuotationFormat(
                display_precision=2, style=QuotationFormatStyle.PERCENTAGE
            ),
            rounding_rule=QuotationRoundingRule(RoundingMode.HALF_UP, tick_size=Decimal("0.01"), display_precision=2),
            contract_size=contract_size,
        )

    # QuotationPreset.BASIS_POINTS
    return QuotationConvention(
        convention_id=cid,
        version=version,
        quotation_label="Basis points",
        style=QuotationStyle.BASIS_POINTS,
        quotation_currency=None,
        major_currency=None,
        quotation_unit="bps",
        pint_unit_expression=None,
        price_scale=PriceScale.dimensionless("Basis points", factor=Decimal("0.0001")),
        price_basis=PriceBasisRule(
            PriceBasisKind.BASIS_POINTS,
            benchmark_id=benchmark_id,
            description="Applicable financial spread quotation",
        ),
        quotation_basis=QuotationBasis(
            QuotationBasisType.BASIS_POINT_SPREAD, benchmark_id=benchmark_id
        ),
        tick_size_rule=TickSizeRule(Decimal("0.5"), unit_label="bps"),
        price_direction=PriceDirectionRule(PriceDirection.PREMIUM_DISCOUNT),
        price_bounds=PriceBounds(NegativePricePolicy.ALLOWED),
        quotation_format=QuotationFormat(
            display_precision=1, style=QuotationFormatStyle.BASIS_POINTS, unit_suffix="bps", show_sign=True
        ),
        rounding_rule=QuotationRoundingRule(RoundingMode.HALF_UP, tick_size=Decimal("0.5"), display_precision=1),
        contract_size=contract_size,
    )
