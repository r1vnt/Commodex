"""Commodity spread quotation conventions: leg signs, bases, ratios and unit relationships.

Covers all 11 spread quotation types (calendar, location, quality, basis,
crack, spark, dark, clean spark, clean dark, crush, and ratio spreads). This
module defines contractual spread structure—leg signs, quotation bases, ratios,
and unit relationships—leaving actual spread pricing and valuation to
downstream infrastructure.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from decimal import Decimal
from typing import Literal, cast

from ...calendar.provenance import freeze_audit_value
from ..types import ConventionId, ConventionMetadata, ConventionVersion, EffectivePeriod
from .enums import QuotationBasisType, SpreadQuotationMode, SpreadType
from .quotation_basis import QuotationBasis
from .tick_size import TickSizeRule

__all__ = [
    "SpreadLegConvention",
    "SpreadQuotationConvention",
    "UnitRelationship",
    "default_spread_convention",
]


def _text(value: object, name: str) -> str:
    if not isinstance(value, str):
        raise TypeError(f"{name} must be a string")
    cleaned = value.strip()
    if not cleaned:
        raise ValueError(f"{name} cannot be blank")
    return cleaned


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
class SpreadLegConvention:
    """Declarative specification of one leg within a commodity spread quotation."""

    leg_id: str
    role: str
    sign: Literal[1, -1]
    quotation_unit: str
    ratio: Decimal = Decimal(1)
    quotation_basis: QuotationBasis = QuotationBasis()
    unit_conversion_note: str = ""
    parameters: Mapping[str, object] = field(default_factory=dict)

    def __post_init__(self) -> None:
        object.__setattr__(self, "leg_id", _text(self.leg_id, "leg_id"))
        object.__setattr__(self, "role", _text(self.role, "role"))
        if type(self.sign) is not int or self.sign not in (1, -1):
            raise ValueError("sign must be +1 or -1")
        object.__setattr__(self, "quotation_unit", _text(self.quotation_unit, "quotation_unit"))
        object.__setattr__(
            self, "ratio", _decimal(self.ratio, "ratio", allow_negative=False, allow_zero=False)
        )
        if not isinstance(self.quotation_basis, QuotationBasis):
            raise TypeError("quotation_basis must be a QuotationBasis")
        if not isinstance(self.unit_conversion_note, str):
            raise TypeError("unit_conversion_note must be a string")
        object.__setattr__(self, "parameters", _freeze(self.parameters))


@dataclass(frozen=True, slots=True)
class UnitRelationship:
    """Declarative unit/yield/efficiency relationship linking two spread legs."""

    from_leg_id: str
    to_leg_id: str
    from_unit: str
    to_unit: str
    relationship_name: str
    default_factor: Decimal | None = None
    description: str = ""

    def __post_init__(self) -> None:
        object.__setattr__(self, "from_leg_id", _text(self.from_leg_id, "from_leg_id"))
        object.__setattr__(self, "to_leg_id", _text(self.to_leg_id, "to_leg_id"))
        object.__setattr__(self, "from_unit", _text(self.from_unit, "from_unit"))
        object.__setattr__(self, "to_unit", _text(self.to_unit, "to_unit"))
        object.__setattr__(
            self, "relationship_name", _text(self.relationship_name, "relationship_name")
        )
        if self.default_factor is not None:
            object.__setattr__(
                self,
                "default_factor",
                _decimal(self.default_factor, "default_factor", allow_negative=False, allow_zero=False),
            )
        if not isinstance(self.description, str):
            raise TypeError("description must be a string")


@dataclass(frozen=True, slots=True)
class SpreadQuotationConvention:
    """Declarative spread quotation convention defining leg signs, ratios, bases, and unit links."""

    convention_id: ConventionId | str
    version: ConventionVersion | str
    spread_type: SpreadType | str
    quotation_mode: SpreadQuotationMode | str
    output_quotation_unit: str
    legs: Iterable[SpreadLegConvention]
    unit_relationships: Iterable[UnitRelationship] = ()
    allows_negative: bool = True
    tick_size_rule: TickSizeRule | None = None
    description: str = ""
    effective_period: EffectivePeriod = EffectivePeriod()
    metadata: ConventionMetadata = ConventionMetadata()
    parameters: Mapping[str, object] = field(default_factory=dict)

    def __post_init__(self) -> None:
        object.__setattr__(self, "convention_id", ConventionId(self.convention_id))
        object.__setattr__(self, "version", ConventionVersion(self.version))
        spread_type = SpreadType(self.spread_type)
        mode = SpreadQuotationMode(self.quotation_mode)
        object.__setattr__(self, "spread_type", spread_type)
        object.__setattr__(self, "quotation_mode", mode)
        object.__setattr__(
            self, "output_quotation_unit", _text(self.output_quotation_unit, "output_quotation_unit")
        )

        leg_tuple = tuple(self.legs)
        if len(leg_tuple) < 2:
            raise ValueError("SpreadQuotationConvention requires at least two legs")
        if not all(isinstance(leg, SpreadLegConvention) for leg in leg_tuple):
            raise TypeError("legs must contain SpreadLegConvention instances")
        leg_ids: set[str] = set()
        for leg in leg_tuple:
            if leg.leg_id in leg_ids:
                raise ValueError(f"Duplicate spread leg_id {leg.leg_id!r}")
            leg_ids.add(leg.leg_id)
        if not any(leg.sign == 1 for leg in leg_tuple) or not any(leg.sign == -1 for leg in leg_tuple):
            raise ValueError("SpreadQuotationConvention requires both positive (+1) and negative (-1) legs")
        object.__setattr__(self, "legs", leg_tuple)

        rel_tuple = tuple(self.unit_relationships)
        if not all(isinstance(rel, UnitRelationship) for rel in rel_tuple):
            raise TypeError("unit_relationships must contain UnitRelationship instances")
        for rel in rel_tuple:
            if rel.from_leg_id not in leg_ids or rel.to_leg_id not in leg_ids:
                raise ValueError(
                    f"UnitRelationship {rel.relationship_name!r} references unknown leg_id"
                )
        object.__setattr__(self, "unit_relationships", rel_tuple)

        if type(self.allows_negative) is not bool:
            raise TypeError("allows_negative must be a bool")
        if self.tick_size_rule is not None and not isinstance(self.tick_size_rule, TickSizeRule):
            raise TypeError("tick_size_rule must be a TickSizeRule")
        if not isinstance(self.description, str):
            raise TypeError("description must be a string")
        if not isinstance(self.effective_period, EffectivePeriod):
            raise TypeError("effective_period must be an EffectivePeriod")
        if not isinstance(self.metadata, ConventionMetadata):
            raise TypeError("metadata must be ConventionMetadata")
        object.__setattr__(self, "parameters", _freeze(self.parameters))

    @property
    def long_legs(self) -> tuple[SpreadLegConvention, ...]:
        """Return legs with sign ``+1`` (outputs / primary / numerator)."""
        return tuple(leg for leg in self.legs if leg.sign == 1)

    @property
    def short_legs(self) -> tuple[SpreadLegConvention, ...]:
        """Return legs with sign ``-1`` (inputs / reference / denominator)."""
        return tuple(leg for leg in self.legs if leg.sign == -1)

    @property
    def leg_ratio_summary(self) -> tuple[tuple[str, Literal[1, -1], Decimal], ...]:
        """Return ``(leg_id, sign, ratio)`` tuples in declaration order."""
        return tuple((leg.leg_id, leg.sign, leg.ratio) for leg in self.legs)


def default_spread_convention(
    spread_type: SpreadType | str,
    *,
    convention_id: ConventionId | str | None = None,
    version: ConventionVersion | str = "1",
    output_quotation_unit: str | None = None,
) -> SpreadQuotationConvention:
    """Build a canonical :class:`SpreadQuotationConvention` for any of the 11 spread types."""
    st = SpreadType(spread_type)
    cid = convention_id if convention_id is not None else f"SPREAD-{st.value.upper()}"

    if st is SpreadType.CALENDAR_SPREAD:
        unit = output_quotation_unit or "USD/bbl"
        return SpreadQuotationConvention(
            convention_id=cid,
            version=version,
            spread_type=st,
            quotation_mode=SpreadQuotationMode.DIFFERENCE,
            output_quotation_unit=unit,
            legs=(
                SpreadLegConvention("near_period", "near_delivery_period", 1, unit),
                SpreadLegConvention("far_period", "far_delivery_period", -1, unit),
            ),
            description="Difference between near and far delivery periods",
        )

    if st is SpreadType.LOCATION_SPREAD:
        unit = output_quotation_unit or "USD/bbl"
        return SpreadQuotationConvention(
            convention_id=cid,
            version=version,
            spread_type=st,
            quotation_mode=SpreadQuotationMode.DIFFERENCE,
            output_quotation_unit=unit,
            legs=(
                SpreadLegConvention(
                    "target_location",
                    "target_delivery_location",
                    1,
                    unit,
                    quotation_basis=QuotationBasis(QuotationBasisType.HUB),
                ),
                SpreadLegConvention(
                    "reference_location",
                    "reference_delivery_location",
                    -1,
                    unit,
                    quotation_basis=QuotationBasis(QuotationBasisType.HUB),
                ),
            ),
            description="Difference between two delivery locations",
        )

    if st is SpreadType.QUALITY_SPREAD:
        unit = output_quotation_unit or "USD/bbl"
        return SpreadQuotationConvention(
            convention_id=cid,
            version=version,
            spread_type=st,
            quotation_mode=SpreadQuotationMode.DIFFERENCE,
            output_quotation_unit=unit,
            legs=(
                SpreadLegConvention("target_grade", "subject_commodity_grade", 1, unit),
                SpreadLegConvention("benchmark_grade", "reference_commodity_grade", -1, unit),
            ),
            description="Difference between commodity quality grades",
        )

    if st is SpreadType.BASIS_SPREAD:
        unit = output_quotation_unit or "USD/MMBtu"
        return SpreadQuotationConvention(
            convention_id=cid,
            version=version,
            spread_type=st,
            quotation_mode=SpreadQuotationMode.DIFFERENCE,
            output_quotation_unit=unit,
            legs=(
                SpreadLegConvention(
                    "local_index",
                    "local_physical_index",
                    1,
                    unit,
                    quotation_basis=QuotationBasis(QuotationBasisType.HUB),
                ),
                SpreadLegConvention(
                    "reference_benchmark",
                    "benchmark_futures_or_index",
                    -1,
                    unit,
                    quotation_basis=QuotationBasis(QuotationBasisType.FLAT_PRICE),
                ),
            ),
            description="Local commodity price relative to reference benchmark",
        )

    if st is SpreadType.CRACK_SPREAD:
        unit = output_quotation_unit or "USD/bbl"
        return SpreadQuotationConvention(
            convention_id=cid,
            version=version,
            spread_type=st,
            quotation_mode=SpreadQuotationMode.DIFFERENCE,
            output_quotation_unit=unit,
            legs=(
                SpreadLegConvention(
                    "gasoline",
                    "refined_gasoline_output",
                    1,
                    "USD/gal",
                    ratio=Decimal("2"),
                    unit_conversion_note="Multiply USD/gal by 42 gal/bbl to express in USD/bbl",
                ),
                SpreadLegConvention(
                    "distillate",
                    "refined_distillate_output",
                    1,
                    "USD/gal",
                    ratio=Decimal("1"),
                    unit_conversion_note="Multiply USD/gal by 42 gal/bbl to express in USD/bbl",
                ),
                SpreadLegConvention(
                    "crude_oil",
                    "crude_oil_feedstock",
                    -1,
                    "USD/bbl",
                    ratio=Decimal("3"),
                ),
            ),
            unit_relationships=(
                UnitRelationship(
                    "gasoline",
                    "crude_oil",
                    "USD/gal",
                    "USD/bbl",
                    "petroleum_gal_per_bbl",
                    default_factor=Decimal("42"),
                    description="42 US gallons per petroleum barrel",
                ),
                UnitRelationship(
                    "distillate",
                    "crude_oil",
                    "USD/gal",
                    "USD/bbl",
                    "petroleum_gal_per_bbl",
                    default_factor=Decimal("42"),
                    description="42 US gallons per petroleum barrel",
                ),
            ),
            description="Canonical 3:2:1 petroleum crack spread (refined products vs crude oil)",
        )

    if st is SpreadType.SPARK_SPREAD:
        unit = output_quotation_unit or "EUR/MWh"
        return SpreadQuotationConvention(
            convention_id=cid,
            version=version,
            spread_type=st,
            quotation_mode=SpreadQuotationMode.DIFFERENCE,
            output_quotation_unit=unit,
            legs=(
                SpreadLegConvention(
                    "electricity",
                    "power_output",
                    1,
                    unit,
                    quotation_basis=QuotationBasis(QuotationBasisType.DELIVERED),
                ),
                SpreadLegConvention(
                    "natural_gas",
                    "gas_fuel_input",
                    -1,
                    "EUR/MWh_th",
                    quotation_basis=QuotationBasis(QuotationBasisType.HUB),
                    unit_conversion_note="Scale thermal gas price by heat rate (1 / thermal efficiency)",
                ),
            ),
            unit_relationships=(
                UnitRelationship(
                    "natural_gas",
                    "electricity",
                    "EUR/MWh_th",
                    unit,
                    "plant_heat_rate",
                    default_factor=None,
                    description="Plant thermal heat rate (MWh_th / MWh_e) supplied by downstream valuation",
                ),
            ),
            description="Electricity output relative to natural gas thermal input",
        )

    if st is SpreadType.DARK_SPREAD:
        unit = output_quotation_unit or "EUR/MWh"
        return SpreadQuotationConvention(
            convention_id=cid,
            version=version,
            spread_type=st,
            quotation_mode=SpreadQuotationMode.DIFFERENCE,
            output_quotation_unit=unit,
            legs=(
                SpreadLegConvention(
                    "electricity",
                    "power_output",
                    1,
                    unit,
                    quotation_basis=QuotationBasis(QuotationBasisType.DELIVERED),
                ),
                SpreadLegConvention(
                    "coal",
                    "coal_fuel_input",
                    -1,
                    "USD/tonne",
                    quotation_basis=QuotationBasis(QuotationBasisType.CIF),
                    unit_conversion_note="Convert USD/tonne via FX, calorific value, and plant efficiency",
                ),
            ),
            unit_relationships=(
                UnitRelationship(
                    "coal",
                    "electricity",
                    "USD/tonne",
                    unit,
                    "coal_heat_rate_and_fx",
                    default_factor=None,
                    description="Coal calorific value (MWh_th/t), plant efficiency, and USD/EUR FX",
                ),
            ),
            description="Electricity output relative to coal fuel input",
        )

    if st is SpreadType.CLEAN_SPARK_SPREAD:
        unit = output_quotation_unit or "EUR/MWh"
        return SpreadQuotationConvention(
            convention_id=cid,
            version=version,
            spread_type=st,
            quotation_mode=SpreadQuotationMode.DIFFERENCE,
            output_quotation_unit=unit,
            legs=(
                SpreadLegConvention(
                    "electricity",
                    "power_output",
                    1,
                    unit,
                    quotation_basis=QuotationBasis(QuotationBasisType.DELIVERED),
                ),
                SpreadLegConvention(
                    "natural_gas",
                    "gas_fuel_input",
                    -1,
                    "EUR/MWh_th",
                    quotation_basis=QuotationBasis(QuotationBasisType.HUB),
                ),
                SpreadLegConvention(
                    "carbon_emissions",
                    "emissions_allowance_cost",
                    -1,
                    "EUR/tCO2e",
                    unit_conversion_note="Multiply EUA price by gas-fired emissions intensity (tCO2e/MWh_e)",
                ),
            ),
            unit_relationships=(
                UnitRelationship(
                    "natural_gas",
                    "electricity",
                    "EUR/MWh_th",
                    unit,
                    "plant_heat_rate",
                    default_factor=None,
                ),
                UnitRelationship(
                    "carbon_emissions",
                    "electricity",
                    "EUR/tCO2e",
                    unit,
                    "gas_emissions_intensity",
                    default_factor=None,
                    description="tCO2e emitted per MWh_e generated",
                ),
            ),
            description="Spark spread incorporating carbon emissions allowance cost",
        )

    if st is SpreadType.CLEAN_DARK_SPREAD:
        unit = output_quotation_unit or "EUR/MWh"
        return SpreadQuotationConvention(
            convention_id=cid,
            version=version,
            spread_type=st,
            quotation_mode=SpreadQuotationMode.DIFFERENCE,
            output_quotation_unit=unit,
            legs=(
                SpreadLegConvention(
                    "electricity",
                    "power_output",
                    1,
                    unit,
                    quotation_basis=QuotationBasis(QuotationBasisType.DELIVERED),
                ),
                SpreadLegConvention(
                    "coal",
                    "coal_fuel_input",
                    -1,
                    "USD/tonne",
                    quotation_basis=QuotationBasis(QuotationBasisType.CIF),
                ),
                SpreadLegConvention(
                    "carbon_emissions",
                    "emissions_allowance_cost",
                    -1,
                    "EUR/tCO2e",
                    unit_conversion_note="Multiply EUA price by coal-fired emissions intensity (tCO2e/MWh_e)",
                ),
            ),
            unit_relationships=(
                UnitRelationship(
                    "coal",
                    "electricity",
                    "USD/tonne",
                    unit,
                    "coal_heat_rate_and_fx",
                    default_factor=None,
                ),
                UnitRelationship(
                    "carbon_emissions",
                    "electricity",
                    "EUR/tCO2e",
                    unit,
                    "coal_emissions_intensity",
                    default_factor=None,
                    description="tCO2e emitted per MWh_e generated",
                ),
            ),
            description="Dark spread incorporating carbon emissions allowance cost",
        )

    if st is SpreadType.CRUSH_SPREAD:
        unit = output_quotation_unit or "USD/bushel"
        return SpreadQuotationConvention(
            convention_id=cid,
            version=version,
            spread_type=st,
            quotation_mode=SpreadQuotationMode.DIFFERENCE,
            output_quotation_unit=unit,
            legs=(
                SpreadLegConvention(
                    "soybean_meal",
                    "processed_meal_output",
                    1,
                    "USD/short_ton",
                    ratio=Decimal("0.022"),
                    unit_conversion_note="44 lb meal per bushel = 0.022 short tons per bushel",
                ),
                SpreadLegConvention(
                    "soybean_oil",
                    "processed_oil_output",
                    1,
                    "US cents/lb",
                    ratio=Decimal("11"),
                    unit_conversion_note="11 lb oil per bushel; convert US cents/lb to USD/lb via 0.01",
                ),
                SpreadLegConvention(
                    "soybeans",
                    "oilseed_input",
                    -1,
                    "US cents/bushel",
                    ratio=Decimal("1"),
                    unit_conversion_note="Convert US cents/bushel to USD/bushel via 0.01",
                ),
            ),
            unit_relationships=(
                UnitRelationship(
                    "soybean_meal",
                    "soybeans",
                    "USD/short_ton",
                    unit,
                    "soybean_meal_yield_short_ton_per_bushel",
                    default_factor=Decimal("0.022"),
                ),
                UnitRelationship(
                    "soybean_oil",
                    "soybeans",
                    "US cents/lb",
                    unit,
                    "soybean_oil_yield_and_cents_to_usd",
                    default_factor=Decimal("0.11"),
                    description="11 lb/bushel * 0.01 USD/cent = 0.11",
                ),
                UnitRelationship(
                    "soybeans",
                    "soybeans",
                    "US cents/bushel",
                    unit,
                    "cents_to_usd",
                    default_factor=Decimal("0.01"),
                ),
            ),
            description="Board soybean crush spread (meal and oil outputs vs soybean input)",
        )

    # SpreadType.RATIO_SPREAD
    unit = output_quotation_unit or "dimensionless_ratio"
    return SpreadQuotationConvention(
        convention_id=cid,
        version=version,
        spread_type=st,
        quotation_mode=SpreadQuotationMode.RATIO,
        output_quotation_unit=unit,
        legs=(
            SpreadLegConvention("numerator_leg", "numerator_commodity", 1, "USD/unit"),
            SpreadLegConvention("denominator_leg", "denominator_commodity", -1, "USD/unit"),
        ),
        allows_negative=False,
        description="Quotation expressed as ratio of numerator leg to denominator leg",
    )
