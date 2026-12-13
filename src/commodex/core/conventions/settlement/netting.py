"""Gross and net settlement conventions with explicit contractual eligibility.

Obligations are never netted merely because their amounts or directions offset.
Netting requires explicit contractual permission on both the convention and each
participating obligation, an externally supplied legal enforceability
assumption (which this library never claims to determine), matching across all
applicable eligibility dimensions, and explicit conversion rules for
cross-currency or cross-unit physical quantity netting.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal
from enum import StrEnum
from types import MappingProxyType
from typing import cast

from ...calendar.provenance import freeze_audit_value
from ..enums import RoundingMode
from ..types import ConventionId, ConventionMetadata, ConventionVersion
from .types import CashObligation, PhysicalObligation, SettlementObligation

__all__ = [
    "CrossCurrencyNettingRule",
    "LegalEnforceabilityAssumption",
    "NettingConvention",
    "NettingDimension",
    "NettingEligibilityDecision",
    "NettingEntry",
    "NettingGroupResult",
    "NettingMode",
    "NettingResult",
    "PhysicalQuantityConversionRule",
    "check_netting_eligibility",
    "net_obligations",
]


class NettingMode(StrEnum):
    """Gross or net discharge mode for a settlement convention."""

    GROSS = "gross"
    """Discharge each obligation individually without netting."""

    NET_CASH = "net_cash"
    """Payment netting of eligible monetary obligations."""

    NET_PHYSICAL = "net_physical"
    """Quantity netting of eligible physical delivery obligations."""

    NET_BOTH = "net_both"
    """Separate payment netting for cash and quantity netting for physical obligations."""


class LegalEnforceabilityAssumption(StrEnum):
    """Externally supplied assumption regarding legal enforceability of netting.

    Commodex never determines legal enforceability; callers must supply this
    assumption explicitly based on external legal review or agreement terms.
    """

    NOT_ASSUMED = "not_assumed"
    """No external enforceability assumption supplied; netting is prohibited."""

    ASSUMED_ENFORCEABLE = "assumed_enforceable"
    """External assumption that netting is legally enforceable under the applicable agreement."""

    NOT_ENFORCEABLE = "not_enforceable"
    """External determination that netting is not enforceable; obligations remain gross."""


class NettingDimension(StrEnum):
    """Contractual and operational dimensions governing netting eligibility."""

    COUNTERPARTY = "counterparty"
    LEGAL_AGREEMENT = "legal_agreement"
    NETTING_SET = "netting_set"
    SETTLEMENT_DATE = "settlement_date"
    CURRENCY = "currency"
    COMMODITY = "commodity"
    PRODUCT = "product"
    DELIVERY_LOCATION = "delivery_location"
    DELIVERY_PERIOD = "delivery_period"
    CLEARING_ARRANGEMENT = "clearing_arrangement"
    CONTRACTUAL_PERMISSION = "contractual_permission"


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


def _freeze(data: Mapping[str, object]) -> Mapping[str, object]:
    if not isinstance(data, Mapping):
        raise TypeError("Expected a mapping")
    return cast(Mapping[str, object], freeze_audit_value(data))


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
class CrossCurrencyNettingRule:
    """Explicit contractual FX conversion rule for cross-currency payment netting."""

    settlement_currency: str
    fx_rates: Mapping[str, Decimal]
    rounding_mode: RoundingMode | str = RoundingMode.HALF_UP
    decimal_places: int | None = None
    fx_reference_id: str | None = None
    fx_date: date | None = None

    def __post_init__(self) -> None:
        target = _text(self.settlement_currency, "settlement_currency")
        object.__setattr__(self, "settlement_currency", target)
        if not isinstance(self.fx_rates, Mapping):
            raise TypeError("fx_rates must be a mapping of currency to positive Decimal rate")
        cleaned: dict[str, Decimal] = {target: Decimal(1)}
        for ccy, rate in self.fx_rates.items():
            key = _text(ccy, "currency")
            val = _decimal(rate, f"fx_rates[{key!r}]", allow_negative=False, allow_zero=False)
            if key == target and val != Decimal(1):
                raise ValueError("FX rate for settlement_currency itself must equal 1")
            cleaned[key] = val
        object.__setattr__(self, "fx_rates", MappingProxyType(cleaned))
        object.__setattr__(self, "rounding_mode", RoundingMode(self.rounding_mode))
        if self.decimal_places is not None:
            _exact_int(self.decimal_places, "decimal_places", allow_negative=False)
        object.__setattr__(self, "fx_reference_id", _opt_text(self.fx_reference_id, "fx_reference_id"))
        if self.fx_date is not None:
            _exact_date(self.fx_date, "fx_date")

    def supports_currency(self, currency: str) -> bool:
        return currency in self.fx_rates

    def convert(self, amount: Decimal, currency: str) -> Decimal:
        """Convert ``amount`` from ``currency`` into ``settlement_currency``."""
        if currency not in self.fx_rates:
            raise ValueError(
                f"No contractual FX conversion rate configured for currency {currency!r}"
            )
        return _decimal(amount, "amount") * self.fx_rates[currency]


@dataclass(frozen=True, slots=True)
class PhysicalQuantityConversionRule:
    """Explicit contractual unit conversion rule for physical quantity netting."""

    target_unit: str
    unit_factors: Mapping[str, Decimal]
    rounding_mode: RoundingMode | str = RoundingMode.HALF_UP
    decimal_places: int | None = None
    conversion_reference: str | None = None

    def __post_init__(self) -> None:
        target = _text(self.target_unit, "target_unit")
        object.__setattr__(self, "target_unit", target)
        if not isinstance(self.unit_factors, Mapping):
            raise TypeError("unit_factors must be a mapping of unit to positive Decimal factor")
        cleaned: dict[str, Decimal] = {target: Decimal(1)}
        for unit, factor in self.unit_factors.items():
            key = _text(unit, "unit")
            val = _decimal(factor, f"unit_factors[{key!r}]", allow_negative=False, allow_zero=False)
            if key == target and val != Decimal(1):
                raise ValueError("Conversion factor for target_unit itself must equal 1")
            cleaned[key] = val
        object.__setattr__(self, "unit_factors", MappingProxyType(cleaned))
        object.__setattr__(self, "rounding_mode", RoundingMode(self.rounding_mode))
        if self.decimal_places is not None:
            _exact_int(self.decimal_places, "decimal_places", allow_negative=False)
        object.__setattr__(
            self, "conversion_reference", _opt_text(self.conversion_reference, "conversion_reference")
        )

    def supports_unit(self, unit: str) -> bool:
        return unit in self.unit_factors

    def convert(self, quantity: Decimal, unit: str) -> Decimal:
        """Convert ``quantity`` from ``unit`` into ``target_unit``."""
        if unit not in self.unit_factors:
            raise ValueError(
                f"No contractual physical unit conversion factor configured for unit {unit!r}"
            )
        return _decimal(quantity, "quantity", allow_negative=False) * self.unit_factors[unit]


@dataclass(frozen=True, slots=True)
class NettingEntry:
    """Settlement obligation paired with its contractual netting metadata."""

    obligation: SettlementObligation
    legal_agreement_id: str | None = None
    netting_set_id: str | None = None
    product_id: str | None = None
    clearing_arrangement_id: str | None = None
    contractually_permitted: bool = False
    parameters: Mapping[str, object] = field(default_factory=dict)

    def __post_init__(self) -> None:
        if not isinstance(self.obligation, SettlementObligation):
            raise TypeError("obligation must be a SettlementObligation")
        object.__setattr__(
            self, "legal_agreement_id", _opt_text(self.legal_agreement_id, "legal_agreement_id")
        )
        object.__setattr__(
            self, "netting_set_id", _opt_text(self.netting_set_id, "netting_set_id")
        )
        object.__setattr__(self, "product_id", _opt_text(self.product_id, "product_id"))
        object.__setattr__(
            self,
            "clearing_arrangement_id",
            _opt_text(self.clearing_arrangement_id, "clearing_arrangement_id"),
        )
        _exact_bool(self.contractually_permitted, "contractually_permitted")
        object.__setattr__(self, "parameters", _freeze(self.parameters))

    @property
    def counterparty_pair(self) -> tuple[str, str]:
        """Return canonical sorted counterparty pair ``(party_a, party_b)``."""
        a, b = self.obligation.payer_id, self.obligation.receiver_id
        return (a, b) if a <= b else (b, a)


@dataclass(frozen=True, slots=True)
class NettingConvention:
    """Gross or net settlement convention with explicit eligibility and enforceability controls."""

    convention_id: ConventionId | str
    version: ConventionVersion | str
    mode: NettingMode | str = NettingMode.GROSS
    contractual_permission: bool = False
    legal_enforceability_assumption: LegalEnforceabilityAssumption | str = (
        LegalEnforceabilityAssumption.NOT_ASSUMED
    )
    enforceability_source: str | None = None
    require_same_counterparty: bool = True
    require_same_legal_agreement: bool = True
    require_same_netting_set: bool = True
    require_same_settlement_date: bool = True
    require_same_currency: bool = True
    require_same_commodity: bool = True
    require_same_product: bool = False
    require_same_delivery_location: bool = True
    require_same_delivery_period: bool = True
    require_same_clearing_arrangement: bool = True
    allow_cross_currency_netting: bool = False
    cross_currency_rule: CrossCurrencyNettingRule | None = None
    allow_physical_quantity_netting: bool = False
    physical_conversion_rule: PhysicalQuantityConversionRule | None = None
    cash_rounding_mode: RoundingMode | str = RoundingMode.HALF_UP
    cash_decimal_places: int | None = None
    physical_rounding_mode: RoundingMode | str = RoundingMode.HALF_UP
    physical_decimal_places: int | None = None
    metadata: ConventionMetadata = ConventionMetadata()
    parameters: Mapping[str, object] = field(default_factory=dict)

    def __post_init__(self) -> None:
        object.__setattr__(self, "convention_id", ConventionId(self.convention_id))
        object.__setattr__(self, "version", ConventionVersion(self.version))
        mode = NettingMode(self.mode)
        object.__setattr__(self, "mode", mode)
        _exact_bool(self.contractual_permission, "contractual_permission")
        object.__setattr__(
            self,
            "legal_enforceability_assumption",
            LegalEnforceabilityAssumption(self.legal_enforceability_assumption),
        )
        object.__setattr__(
            self, "enforceability_source", _opt_text(self.enforceability_source, "enforceability_source")
        )
        for flag in (
            "require_same_counterparty",
            "require_same_legal_agreement",
            "require_same_netting_set",
            "require_same_settlement_date",
            "require_same_currency",
            "require_same_commodity",
            "require_same_product",
            "require_same_delivery_location",
            "require_same_delivery_period",
            "require_same_clearing_arrangement",
            "allow_cross_currency_netting",
            "allow_physical_quantity_netting",
        ):
            _exact_bool(getattr(self, flag), flag)

        if self.cross_currency_rule is not None and not isinstance(
            self.cross_currency_rule, CrossCurrencyNettingRule
        ):
            raise TypeError("cross_currency_rule must be a CrossCurrencyNettingRule")
        if self.allow_cross_currency_netting:
            if self.cross_currency_rule is None:
                raise ValueError(
                    "allow_cross_currency_netting=True requires an explicit CrossCurrencyNettingRule"
                )
            if self.require_same_currency:
                raise ValueError(
                    "allow_cross_currency_netting=True requires require_same_currency=False"
                )

        if self.physical_conversion_rule is not None and not isinstance(
            self.physical_conversion_rule, PhysicalQuantityConversionRule
        ):
            raise TypeError("physical_conversion_rule must be a PhysicalQuantityConversionRule")
        if mode in {NettingMode.NET_PHYSICAL, NettingMode.NET_BOTH} and not self.allow_physical_quantity_netting:
            raise ValueError(
                "Physical quantity netting requires explicit contractual eligibility "
                "(allow_physical_quantity_netting=True)"
            )

        object.__setattr__(self, "cash_rounding_mode", RoundingMode(self.cash_rounding_mode))
        if self.cash_decimal_places is not None:
            _exact_int(self.cash_decimal_places, "cash_decimal_places", allow_negative=False)
        object.__setattr__(self, "physical_rounding_mode", RoundingMode(self.physical_rounding_mode))
        if self.physical_decimal_places is not None:
            _exact_int(self.physical_decimal_places, "physical_decimal_places", allow_negative=False)
        if not isinstance(self.metadata, ConventionMetadata):
            raise TypeError("metadata must be ConventionMetadata")
        object.__setattr__(self, "parameters", _freeze(self.parameters))


@dataclass(frozen=True, slots=True)
class NettingEligibilityDecision:
    """Structured audit decision explaining whether obligations are eligible for netting."""

    eligible: bool
    reasons: tuple[str, ...] = ()
    failed_dimensions: tuple[NettingDimension, ...] = ()


@dataclass(frozen=True, slots=True)
class NettingGroupResult:
    """Outcome for a single candidate netting group."""

    group_key: str
    input_obligation_ids: tuple[str, ...]
    netted: bool
    output_obligations: tuple[SettlementObligation, ...]
    ineligibility_reasons: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class NettingResult:
    """Complete gross/net settlement result with per-group provenance."""

    convention_id: ConventionId
    reference_version: ConventionVersion
    mode: NettingMode
    legal_enforceability_assumption: LegalEnforceabilityAssumption
    groups: tuple[NettingGroupResult, ...]
    output_obligations: tuple[SettlementObligation, ...]
    gross_count: int
    net_count: int
    metadata: Mapping[str, object] = field(default_factory=dict)

    def __post_init__(self) -> None:
        object.__setattr__(self, "metadata", _freeze(self.metadata))

    @property
    def cash_obligations(self) -> tuple[CashObligation, ...]:
        return tuple(ob for ob in self.output_obligations if isinstance(ob, CashObligation))

    @property
    def physical_obligations(self) -> tuple[PhysicalObligation, ...]:
        return tuple(ob for ob in self.output_obligations if isinstance(ob, PhysicalObligation))


def check_netting_eligibility(
    convention: NettingConvention,
    entries: Iterable[NettingEntry],
) -> NettingEligibilityDecision:
    """Check whether a collection of :class:`NettingEntry` records may be netted together."""
    if not isinstance(convention, NettingConvention):
        raise TypeError("convention must be a NettingConvention")
    items = tuple(entries)
    if not all(isinstance(item, NettingEntry) for item in items):
        raise TypeError("entries must contain NettingEntry instances")

    reasons: list[str] = []
    failed: list[NettingDimension] = []

    if len(items) < 2:
        reasons.append("At least two obligations are required to net")
        return NettingEligibilityDecision(eligible=False, reasons=tuple(reasons))

    if convention.mode is NettingMode.GROSS:
        reasons.append("Convention mode is GROSS; netting is disabled")
        failed.append(NettingDimension.CONTRACTUAL_PERMISSION)

    if not convention.contractual_permission:
        reasons.append("Convention does not grant contractual_permission for netting")
        failed.append(NettingDimension.CONTRACTUAL_PERMISSION)

    if any(not item.contractually_permitted for item in items):
        reasons.append("One or more obligations do not carry contractual netting permission")
        failed.append(NettingDimension.CONTRACTUAL_PERMISSION)

    if convention.legal_enforceability_assumption is not LegalEnforceabilityAssumption.ASSUMED_ENFORCEABLE:
        reasons.append(
            f"External legal enforceability assumption is "
            f"{cast(LegalEnforceabilityAssumption, convention.legal_enforceability_assumption).value!r}; "
            "ASSUMED_ENFORCEABLE is required"
        )
        failed.append(NettingDimension.LEGAL_AGREEMENT)

    is_cash = [isinstance(item.obligation, CashObligation) for item in items]
    if any(is_cash) and not all(is_cash):
        reasons.append("CashObligation and PhysicalObligation cannot be netted against each other")
        return NettingEligibilityDecision(
            eligible=False, reasons=tuple(reasons), failed_dimensions=tuple(dict.fromkeys(failed))
        )

    all_cash = all(is_cash)
    if all_cash and convention.mode not in {NettingMode.NET_CASH, NettingMode.NET_BOTH}:
        reasons.append(f"Convention mode {convention.mode.value!r} does not permit cash netting")
        failed.append(NettingDimension.CONTRACTUAL_PERMISSION)
    if not all_cash:
        if convention.mode not in {NettingMode.NET_PHYSICAL, NettingMode.NET_BOTH} or not convention.allow_physical_quantity_netting:
            reasons.append("Physical quantity netting is not contractually permitted by convention")
            failed.append(NettingDimension.CONTRACTUAL_PERMISSION)

    if convention.require_same_counterparty:
        if len({item.counterparty_pair for item in items}) > 1:
            reasons.append("Obligations involve different counterparty pairs")
            failed.append(NettingDimension.COUNTERPARTY)

    if convention.require_same_legal_agreement:
        agreements = {item.legal_agreement_id for item in items}
        if None in agreements or len(agreements) > 1:
            reasons.append("Obligations must share a non-empty legal_agreement_id")
            failed.append(NettingDimension.LEGAL_AGREEMENT)

    if convention.require_same_netting_set:
        sets = {item.netting_set_id for item in items}
        if None in sets or len(sets) > 1:
            reasons.append("Obligations must share a non-empty netting_set_id")
            failed.append(NettingDimension.NETTING_SET)

    if convention.require_same_settlement_date:
        if len({item.obligation.due_date for item in items}) > 1:
            reasons.append("Obligations have different settlement due_dates")
            failed.append(NettingDimension.SETTLEMENT_DATE)

    if convention.require_same_product:
        products = {item.product_id for item in items}
        if None in products or len(products) > 1:
            reasons.append("Obligations must share a non-empty product_id")
            failed.append(NettingDimension.PRODUCT)

    if convention.require_same_clearing_arrangement:
        clearings = {item.clearing_arrangement_id for item in items}
        if len(clearings) > 1:
            reasons.append("Obligations belong to different clearing arrangements")
            failed.append(NettingDimension.CLEARING_ARRANGEMENT)

    if all_cash:
        currencies = {cast(CashObligation, item.obligation).currency for item in items}
        if len(currencies) > 1:
            if convention.require_same_currency or not convention.allow_cross_currency_netting:
                reasons.append("Cross-currency cash netting is not permitted")
                failed.append(NettingDimension.CURRENCY)
            elif convention.cross_currency_rule is None or any(
                not convention.cross_currency_rule.supports_currency(c) for c in currencies
            ):
                reasons.append("Cross-currency netting lacks FX conversion rates for all currencies")
                failed.append(NettingDimension.CURRENCY)
    else:
        phys_obs = [cast(PhysicalObligation, item.obligation) for item in items]
        if convention.require_same_commodity and len({ob.commodity_id for ob in phys_obs}) > 1:
            reasons.append("Physical obligations involve different commodities")
            failed.append(NettingDimension.COMMODITY)
        if convention.require_same_delivery_location and len({ob.delivery_location for ob in phys_obs}) > 1:
            reasons.append("Physical obligations have different delivery locations")
            failed.append(NettingDimension.DELIVERY_LOCATION)
        if convention.require_same_delivery_period and len({ob.delivery_period for ob in phys_obs}) > 1:
            reasons.append("Physical obligations have different delivery periods")
            failed.append(NettingDimension.DELIVERY_PERIOD)
        units = {ob.quantity_unit for ob in phys_obs}
        if len(units) > 1:
            if convention.physical_conversion_rule is None or any(
                not convention.physical_conversion_rule.supports_unit(u) for u in units
            ):
                reasons.append(
                    "Physical obligations use differing quantity units without explicit conversion factors"
                )
                failed.append(NettingDimension.COMMODITY)

    return NettingEligibilityDecision(
        eligible=not reasons,
        reasons=tuple(reasons),
        failed_dimensions=tuple(dict.fromkeys(failed)),
    )


def _bucket_key(convention: NettingConvention, entry: NettingEntry, idx: int) -> tuple[object, ...]:
    ob = entry.obligation
    # Non-permitted obligations never share a bucket with any other obligation.
    if not entry.contractually_permitted:
        return ("gross_only", idx)

    parts: list[object] = [ob.obligation_type]
    if convention.require_same_counterparty:
        parts.append(entry.counterparty_pair)
    if convention.require_same_legal_agreement:
        if entry.legal_agreement_id is None:
            return ("missing_agreement", idx)
        parts.append(entry.legal_agreement_id)
    if convention.require_same_netting_set:
        if entry.netting_set_id is None:
            return ("missing_netting_set", idx)
        parts.append(entry.netting_set_id)
    if convention.require_same_settlement_date:
        parts.append(ob.due_date)
    if convention.require_same_product:
        if entry.product_id is None:
            return ("missing_product", idx)
        parts.append(entry.product_id)
    if convention.require_same_clearing_arrangement:
        parts.append(entry.clearing_arrangement_id)

    if isinstance(ob, CashObligation):
        if convention.require_same_currency:
            parts.append(ob.currency)
    else:
        assert isinstance(ob, PhysicalObligation)
        if convention.require_same_commodity:
            parts.append(ob.commodity_id)
        if convention.require_same_delivery_location:
            parts.append(ob.delivery_location)
        if convention.require_same_delivery_period:
            parts.append(ob.delivery_period)
        if convention.physical_conversion_rule is None:
            parts.append(ob.quantity_unit)
    return tuple(parts)


def net_obligations(
    convention: NettingConvention,
    entries: Iterable[NettingEntry],
    *,
    strict: bool = False,
    emit_zero_obligation: bool = False,
) -> NettingResult:
    """Apply gross or net settlement convention to ``entries``.

    Never nets obligations when contractual permission or an external
    ``ASSUMED_ENFORCEABLE`` legal assumption is absent. When ``strict=True``,
    ineligible obligations raise ``ValueError``; otherwise they pass through
    gross with explicit provenance in ``NettingGroupResult.ineligibility_reasons``.
    """
    if not isinstance(convention, NettingConvention):
        raise TypeError("convention must be a NettingConvention")
    _exact_bool(strict, "strict")
    _exact_bool(emit_zero_obligation, "emit_zero_obligation")

    items = tuple(entries)
    if not all(isinstance(item, NettingEntry) for item in items):
        raise TypeError("entries must contain NettingEntry instances")

    # Global preconditions: GROSS mode, missing contractual permission, or missing enforceability assumption
    global_reasons: list[str] = []
    if convention.mode is NettingMode.GROSS:
        global_reasons.append("Convention mode is GROSS")
    else:
        if not convention.contractual_permission:
            global_reasons.append("Convention does not grant contractual_permission for netting")
        if (
            convention.legal_enforceability_assumption
            is not LegalEnforceabilityAssumption.ASSUMED_ENFORCEABLE
        ):
            global_reasons.append(
                f"External legal enforceability assumption is "
                f"{cast(LegalEnforceabilityAssumption, convention.legal_enforceability_assumption).value!r}"
            )

    if global_reasons:
        if strict and convention.mode is not NettingMode.GROSS:
            raise ValueError("; ".join(global_reasons))
        groups = tuple(
            NettingGroupResult(
                group_key=f"gross:{item.obligation.obligation_id}",
                input_obligation_ids=(item.obligation.obligation_id,),
                netted=False,
                output_obligations=(item.obligation,),
                ineligibility_reasons=tuple(global_reasons),
            )
            for item in items
        )
        outs = tuple(item.obligation for item in items)
        return NettingResult(
            convention_id=cast(ConventionId, convention.convention_id),
            reference_version=cast(ConventionVersion, convention.version),
            mode=cast(NettingMode, convention.mode),
            legal_enforceability_assumption=cast(
                LegalEnforceabilityAssumption, convention.legal_enforceability_assumption
            ),
            groups=groups,
            output_obligations=outs,
            gross_count=len(items),
            net_count=len(outs),
            metadata={"global_gross_fallback": True},
        )

    # Partition into candidate buckets preserving encounter order
    buckets: dict[tuple[object, ...], list[NettingEntry]] = {}
    for idx, item in enumerate(items):
        key = _bucket_key(convention, item, idx)
        buckets.setdefault(key, []).append(item)

    group_results: list[NettingGroupResult] = []
    all_outputs: list[SettlementObligation] = []

    for bucket_idx, bucket_items in enumerate(buckets.values()):
        input_ids = tuple(item.obligation.obligation_id for item in bucket_items)
        if len(bucket_items) == 1:
            only = bucket_items[0]
            reasons = (
                ()
                if only.contractually_permitted
                else ("Obligation does not carry contractual netting permission",)
            )
            if strict and reasons:
                raise ValueError("; ".join(reasons))
            group_results.append(
                NettingGroupResult(
                    group_key=f"group-{bucket_idx}",
                    input_obligation_ids=input_ids,
                    netted=False,
                    output_obligations=(only.obligation,),
                    ineligibility_reasons=reasons,
                )
            )
            all_outputs.append(only.obligation)
            continue

        decision = check_netting_eligibility(convention, bucket_items)
        if not decision.eligible:
            if strict:
                raise ValueError("; ".join(decision.reasons))
            obs = tuple(item.obligation for item in bucket_items)
            group_results.append(
                NettingGroupResult(
                    group_key=f"group-{bucket_idx}",
                    input_obligation_ids=input_ids,
                    netted=False,
                    output_obligations=obs,
                    ineligibility_reasons=decision.reasons,
                )
            )
            all_outputs.extend(obs)
            continue

        # Eligible netting group of >= 2 obligations
        first_ob = bucket_items[0].obligation
        party_a, party_b = bucket_items[0].counterparty_pair
        net_ob_id = f"net:{convention.convention_id}:{bucket_idx}:{first_ob.due_date.isoformat()}"
        contract_ids = {item.obligation.contract_id for item in bucket_items}
        net_contract_id = (
            next(iter(contract_ids))
            if len(contract_ids) == 1
            else f"NET:{bucket_items[0].netting_set_id or bucket_idx}"
        )

        if isinstance(first_ob, CashObligation):
            if convention.allow_cross_currency_netting and convention.cross_currency_rule is not None:
                ccy_rule = convention.cross_currency_rule
                target_ccy = ccy_rule.settlement_currency
                net_signed = Decimal(0)
                for item in bucket_items:
                    cob = cast(CashObligation, item.obligation)
                    converted = ccy_rule.convert(cob.amount, cob.currency)
                    net_signed += converted if cob.payer_id == party_a else -converted
                round_mode = ccy_rule.rounding_mode
                round_places = (
                    ccy_rule.decimal_places
                    if ccy_rule.decimal_places is not None
                    else convention.cash_decimal_places
                )
            else:
                target_ccy = first_ob.currency
                net_signed = Decimal(0)
                for item in bucket_items:
                    cob = cast(CashObligation, item.obligation)
                    net_signed += cob.amount if cob.payer_id == party_a else -cob.amount
                round_mode = convention.cash_rounding_mode
                round_places = convention.cash_decimal_places

            rounded_net = _round_decimal(net_signed, round_mode, round_places)
            if rounded_net == 0 and not emit_zero_obligation:
                out_obs: tuple[SettlementObligation, ...] = ()
            else:
                if rounded_net >= 0:
                    payer, receiver, mag = party_a, party_b, rounded_net
                else:
                    payer, receiver, mag = party_b, party_a, -rounded_net
                out_obs = (
                    CashObligation(
                        obligation_id=net_ob_id,
                        contract_id=net_contract_id,
                        payer_id=payer,
                        receiver_id=receiver,
                        due_date=first_ob.due_date,
                        convention_id=convention.convention_id,
                        reference_version=convention.version,
                        amount=mag,
                        currency=target_ccy,
                    ),
                )
        else:
            assert isinstance(first_ob, PhysicalObligation)
            if convention.physical_conversion_rule is not None:
                phys_rule = convention.physical_conversion_rule
                target_unit = phys_rule.target_unit
                net_signed_qty = Decimal(0)
                for item in bucket_items:
                    pob = cast(PhysicalObligation, item.obligation)
                    converted_qty = phys_rule.convert(pob.quantity, pob.quantity_unit)
                    net_signed_qty += converted_qty if pob.payer_id == party_a else -converted_qty
                round_mode = phys_rule.rounding_mode
                round_places = (
                    phys_rule.decimal_places
                    if phys_rule.decimal_places is not None
                    else convention.physical_decimal_places
                )
            else:
                target_unit = first_ob.quantity_unit
                net_signed_qty = Decimal(0)
                for item in bucket_items:
                    pob = cast(PhysicalObligation, item.obligation)
                    net_signed_qty += pob.quantity if pob.payer_id == party_a else -pob.quantity
                round_mode = convention.physical_rounding_mode
                round_places = convention.physical_decimal_places

            rounded_qty = _round_decimal(net_signed_qty, round_mode, round_places)
            if rounded_qty == 0 and not emit_zero_obligation:
                out_obs = ()
            else:
                if rounded_qty >= 0:
                    payer, receiver, mag = party_a, party_b, rounded_qty
                else:
                    payer, receiver, mag = party_b, party_a, -rounded_qty
                out_obs = (
                    PhysicalObligation(
                        obligation_id=net_ob_id,
                        contract_id=net_contract_id,
                        payer_id=payer,
                        receiver_id=receiver,
                        due_date=first_ob.due_date,
                        convention_id=convention.convention_id,
                        reference_version=convention.version,
                        quantity=mag,
                        quantity_unit=target_unit,
                        commodity_id=first_ob.commodity_id,
                        delivery_location=first_ob.delivery_location,
                        delivery_period=first_ob.delivery_period,
                    ),
                )

        group_results.append(
            NettingGroupResult(
                group_key=f"group-{bucket_idx}",
                input_obligation_ids=input_ids,
                netted=True,
                output_obligations=out_obs,
            )
        )
        all_outputs.extend(out_obs)

    return NettingResult(
        convention_id=cast(ConventionId, convention.convention_id),
        reference_version=cast(ConventionVersion, convention.version),
        mode=cast(NettingMode, convention.mode),
        legal_enforceability_assumption=cast(
            LegalEnforceabilityAssumption, convention.legal_enforceability_assumption
        ),
        groups=tuple(group_results),
        output_obligations=tuple(all_outputs),
        gross_count=len(items),
        net_count=len(all_outputs),
        metadata={
            "enforceability_source": convention.enforceability_source,
            "netted_group_count": sum(1 for g in group_results if g.netted),
        },
    )
