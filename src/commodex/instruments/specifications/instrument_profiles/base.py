"""Base schema, validation, and two-axis composition for instrument profiles.

Commodity profiles describe the underlying commodity; instrument profiles describe
the financial or commercial structure. Together they form two orthogonal composition
axes that compose into a single validated :class:`ProductSpecification` without
requiring Cartesian product subclasses like ``CrudeOilFutureSpecification``.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from types import MappingProxyType
from typing import Any, cast

from ....core.calendar.provenance import freeze_audit_value
from ..base import ProductSpecification
from ..commodity_profiles.base import (
    ALL_SETTLEMENTS,
    CommodityProfile,
    ProfileValidationIssue,
    ProfileValidationResult,
    _extract_keys_from_obj,
    _infer_settlement_type,
)
from ..enums import CommoditySector, InstrumentType, MarketType, SettlementType
from ..identifiers import _text

__all__ = [
    "ALL_MARKETS",
    "ComposedSpecificationProfile",
    "ComposedValidationResult",
    "InstrumentAttributeRequirement",
    "InstrumentProfile",
    "check_profile_compatibility",
    "compose_product_specification",
    "make_instrument_profile",
]

ALL_MARKETS: frozenset[MarketType] = frozenset(MarketType)


@dataclass(frozen=True, slots=True)
class InstrumentAttributeRequirement:
    """Declarative structural requirement for an instrument profile."""

    name: str
    description: str
    section: str = "parameters"
    aliases: tuple[str, ...] = ()
    required_for_settlements: frozenset[SettlementType] = frozenset()
    always_required: bool = True

    def __post_init__(self) -> None:
        object.__setattr__(self, "name", _text(self.name, "name").lower())
        object.__setattr__(self, "description", _text(self.description, "description"))
        object.__setattr__(self, "section", _text(self.section, "section").lower())
        object.__setattr__(
            self,
            "aliases",
            tuple(dict.fromkeys(_text(a, "aliases[]").lower() for a in self.aliases)),
        )
        object.__setattr__(
            self,
            "required_for_settlements",
            frozenset(SettlementType(s) for s in self.required_for_settlements),
        )
        if type(self.always_required) is not bool:
            raise TypeError("always_required must be bool")

    @property
    def accepted_names(self) -> frozenset[str]:
        return frozenset((self.name, *self.aliases))

    def applies_to(self, settlement_type: SettlementType | None) -> bool:
        if self.always_required and not self.required_for_settlements:
            return True
        if self.required_for_settlements:
            return settlement_type is not None and settlement_type in self.required_for_settlements
        return self.always_required


@dataclass(frozen=True, slots=True)
class InstrumentProfile:
    """Reusable financial or commercial instrument structure schema and validator."""

    profile_id: str
    instrument_family: str
    default_instrument_type: InstrumentType | str
    description: str
    attributes: tuple[InstrumentAttributeRequirement, ...]
    allowed_instrument_types: frozenset[InstrumentType] = frozenset()
    supported_settlements: frozenset[SettlementType] = ALL_SETTLEMENTS
    supported_markets: frozenset[MarketType] = ALL_MARKETS
    disallowed_sectors: frozenset[CommoditySector] = frozenset()
    required_sections: frozenset[str] = frozenset()
    required_sections_by_settlement: Mapping[SettlementType, frozenset[str]] = field(default_factory=dict)
    metadata: Mapping[str, object] = field(default_factory=dict)

    def __post_init__(self) -> None:
        object.__setattr__(self, "profile_id", _text(self.profile_id, "profile_id").upper())
        object.__setattr__(self, "instrument_family", _text(self.instrument_family, "instrument_family").lower())
        default_inst = InstrumentType(self.default_instrument_type)
        object.__setattr__(self, "default_instrument_type", default_inst)
        object.__setattr__(self, "description", _text(self.description, "description"))
        attrs = tuple(self.attributes)
        if any(not isinstance(a, InstrumentAttributeRequirement) for a in attrs):
            raise TypeError("attributes must contain InstrumentAttributeRequirement instances")
        if len({a.name for a in attrs}) != len(attrs):
            raise ValueError("Instrument profile attribute names must be unique")
        object.__setattr__(self, "attributes", attrs)

        allowed = frozenset(InstrumentType(i) for i in self.allowed_instrument_types) or frozenset({default_inst})
        if default_inst not in allowed:
            allowed = allowed | frozenset({default_inst})
        object.__setattr__(self, "allowed_instrument_types", allowed)
        object.__setattr__(
            self,
            "supported_settlements",
            frozenset(SettlementType(s) for s in self.supported_settlements),
        )
        object.__setattr__(
            self,
            "supported_markets",
            frozenset(MarketType(m) for m in self.supported_markets),
        )
        object.__setattr__(
            self,
            "disallowed_sectors",
            frozenset(CommoditySector(s) for s in self.disallowed_sectors),
        )
        object.__setattr__(
            self,
            "required_sections",
            frozenset(_text(s, "required_sections[]").lower() for s in self.required_sections),
        )
        req_by_settle = {
            SettlementType(k): frozenset(_text(s, "section").lower() for s in v)
            for k, v in self.required_sections_by_settlement.items()
        }
        object.__setattr__(self, "required_sections_by_settlement", MappingProxyType(req_by_settle))
        if not isinstance(self.metadata, Mapping):
            raise TypeError("metadata must be a Mapping")
        object.__setattr__(self, "metadata", cast(Mapping[str, object], freeze_audit_value(self.metadata)))

    def validate_specification(
        self,
        spec: ProductSpecification,
        *,
        settlement_type: SettlementType | str | None = None,
        raise_on_error: bool = True,
    ) -> ProfileValidationResult:
        """Validate ``spec`` against this instrument profile's structural requirements."""
        if not isinstance(spec, ProductSpecification):
            raise TypeError("spec must be a ProductSpecification")
        settle = (
            SettlementType(settlement_type)
            if settlement_type is not None
            else _infer_settlement_type(spec)
        )
        issues: list[ProfileValidationIssue] = []

        if spec.instrument_type not in self.allowed_instrument_types:
            issues.append(
                ProfileValidationIssue(
                    profile_id=self.profile_id,
                    attribute="instrument_type",
                    section="classification",
                    message=(
                        f"Instrument type {spec.instrument_type.value!r} is not permitted by {self.profile_id}"
                    ),
                )
            )
        if spec.market_type is not None and spec.market_type not in self.supported_markets:
            issues.append(
                ProfileValidationIssue(
                    profile_id=self.profile_id,
                    attribute="market_type",
                    section="classification",
                    message=f"Market type {spec.market_type.value!r} is not permitted by {self.profile_id}",
                )
            )
        if spec.commodity_sector is not None and spec.commodity_sector in self.disallowed_sectors:
            issues.append(
                ProfileValidationIssue(
                    profile_id=self.profile_id,
                    attribute="commodity_sector",
                    section="classification",
                    message=(
                        f"Commodity sector {spec.commodity_sector.value!r} is incompatible with {self.profile_id}"
                    ),
                )
            )
        if settle is not None and settle not in self.supported_settlements:
            issues.append(
                ProfileValidationIssue(
                    profile_id=self.profile_id,
                    attribute="settlement_type",
                    section="settlement",
                    message=f"Settlement type {settle.value!r} is not supported by {self.profile_id}",
                )
            )

        required_secs = set(self.required_sections)
        if settle is not None and settle in self.required_sections_by_settlement:
            required_secs.update(self.required_sections_by_settlement[settle])
        for req_sec in sorted(required_secs):
            if getattr(spec, req_sec, None) is None:
                issues.append(
                    ProfileValidationIssue(
                        profile_id=self.profile_id,
                        attribute=req_sec,
                        section=req_sec,
                        message=f"Profile {self.profile_id} requires section {req_sec!r}",
                    )
                )

        all_keys: set[str] = _extract_keys_from_obj(spec.parameters)
        if spec.venue_id is not None:
            all_keys.update({"venue", "venue_id"})
        for sec_name in (
            "quotation",
            "quantity",
            "settlement",
            "lifecycle",
            "underlying",
            "delivery",
            "quality",
            "trading",
            "pricing",
            "currency",
            "contractual",
            "regulatory",
        ):
            sec_val = getattr(spec, sec_name, None)
            if sec_val is not None:
                all_keys.add(sec_name)
                all_keys.update(_extract_keys_from_obj(sec_val))

        checked: list[str] = []
        skipped: list[str] = []
        for req in self.attributes:
            if not req.applies_to(settle):
                skipped.append(req.name)
                continue
            checked.append(req.name)
            if not (req.accepted_names & all_keys):
                issues.append(
                    ProfileValidationIssue(
                        profile_id=self.profile_id,
                        attribute=req.name,
                        section=req.section,
                        message=(
                            f"Profile {self.profile_id} requires extension attribute {req.name!r} "
                            f"({req.description})"
                        ),
                    )
                )

        result = ProfileValidationResult(
            profile_id=self.profile_id,
            is_valid=not issues,
            issues=tuple(issues),
            checked_attributes=tuple(checked),
            skipped_attributes=tuple(skipped),
        )
        if raise_on_error and not result.is_valid:
            summary = "; ".join(i.message for i in issues)
            raise ValueError(f"Instrument profile validation failed ({self.profile_id}): {summary}")
        return result


@dataclass(frozen=True, slots=True)
class ComposedValidationResult:
    """Combined validation report across commodity and instrument profile axes."""

    commodity_result: ProfileValidationResult
    instrument_result: ProfileValidationResult

    @property
    def is_valid(self) -> bool:
        return self.commodity_result.is_valid and self.instrument_result.is_valid

    @property
    def issues(self) -> tuple[ProfileValidationIssue, ...]:
        return (*self.commodity_result.issues, *self.instrument_result.issues)


def check_profile_compatibility(
    commodity_profile: CommodityProfile,
    instrument_profile: InstrumentProfile,
) -> None:
    """Verify architectural compatibility between a commodity profile and an instrument profile."""
    if not isinstance(commodity_profile, CommodityProfile):
        raise TypeError("commodity_profile must be a CommodityProfile")
    if not isinstance(instrument_profile, InstrumentProfile):
        raise TypeError("instrument_profile must be an InstrumentProfile")
    if commodity_profile.sector in instrument_profile.disallowed_sectors:
        raise ValueError(
            f"Commodity profile {commodity_profile.profile_id} (sector={commodity_profile.sector.value!r}) "
            f"is incompatible with instrument profile {instrument_profile.profile_id}"
        )
    common_settlements = commodity_profile.supported_settlements & instrument_profile.supported_settlements
    if not common_settlements:
        raise ValueError(
            f"No compatible settlement types between {commodity_profile.profile_id} and {instrument_profile.profile_id}"
        )
    common_instruments = commodity_profile.supported_instruments & instrument_profile.allowed_instrument_types
    if not common_instruments:
        raise ValueError(
            f"No compatible instrument types between {commodity_profile.profile_id} and {instrument_profile.profile_id}"
        )


@dataclass(frozen=True, slots=True)
class ComposedSpecificationProfile:
    """Two-axis composition pairing one :class:`CommodityProfile` with one :class:`InstrumentProfile`."""

    commodity_profile: CommodityProfile
    instrument_profile: InstrumentProfile

    def __post_init__(self) -> None:
        check_profile_compatibility(self.commodity_profile, self.instrument_profile)

    @property
    def compatible_settlements(self) -> frozenset[SettlementType]:
        return self.commodity_profile.supported_settlements & self.instrument_profile.supported_settlements

    def validate_specification(
        self,
        spec: ProductSpecification,
        *,
        settlement_type: SettlementType | str | None = None,
        raise_on_error: bool = True,
    ) -> ComposedValidationResult:
        c_res = self.commodity_profile.validate_specification(
            spec, settlement_type=settlement_type, raise_on_error=False
        )
        i_res = self.instrument_profile.validate_specification(
            spec, settlement_type=settlement_type, raise_on_error=False
        )
        combined = ComposedValidationResult(commodity_result=c_res, instrument_result=i_res)
        if raise_on_error and not combined.is_valid:
            summary = "; ".join(issue.message for issue in combined.issues)
            raise ValueError(
                f"Composed specification validation failed "
                f"({self.commodity_profile.profile_id} x {self.instrument_profile.profile_id}): {summary}"
            )
        return combined

    def compose(
        self,
        *,
        specification_id: str,
        version: str,
        product_id: str,
        commodity_id: str,
        name: str,
        market_type: MarketType | str,
        instrument_type: InstrumentType | str | None = None,
        settlement_type: SettlementType | str | None = None,
        parameters: Mapping[str, object] | None = None,
        validate: bool = True,
        **sections: Any,
    ) -> ProductSpecification:
        """Compose and validate one :class:`ProductSpecification` from both profile axes."""
        resolved_inst = (
            InstrumentType(instrument_type)
            if instrument_type is not None
            else self.instrument_profile.default_instrument_type
        )
        params: dict[str, object] = dict(parameters or {})
        params.setdefault("commodity_profile_id", self.commodity_profile.profile_id)
        params.setdefault("instrument_profile_id", self.instrument_profile.profile_id)
        if settlement_type is not None:
            params.setdefault("settlement_type", SettlementType(settlement_type).value)
        spec = ProductSpecification(
            specification_id=specification_id,
            version=version,
            product_id=product_id,
            commodity_id=commodity_id,
            instrument_type=resolved_inst,
            name=name,
            market_type=MarketType(market_type),
            commodity_sector=self.commodity_profile.sector,
            parameters=params,
            **sections,
        )
        if validate:
            self.validate_specification(spec, settlement_type=settlement_type, raise_on_error=True)
        return spec


def compose_product_specification(
    commodity_profile: CommodityProfile,
    instrument_profile: InstrumentProfile,
    **kwargs: Any,
) -> ProductSpecification:
    """Convenience helper composing a validated :class:`ProductSpecification` across both axes."""
    return ComposedSpecificationProfile(commodity_profile, instrument_profile).compose(**kwargs)


def make_instrument_profile(
    *,
    profile_id: str,
    instrument_family: str,
    default_instrument_type: InstrumentType,
    description: str,
    attributes: Iterable[tuple[str, str, str, tuple[str, ...]]] = (),
    allowed_instrument_types: frozenset[InstrumentType] = frozenset(),
    supported_settlements: frozenset[SettlementType] = ALL_SETTLEMENTS,
    supported_markets: frozenset[MarketType] = ALL_MARKETS,
    disallowed_sectors: frozenset[CommoditySector] = frozenset(),
    required_sections: frozenset[str] = frozenset(),
    required_sections_by_settlement: Mapping[SettlementType, frozenset[str]] | None = None,
) -> InstrumentProfile:
    """Compact builder for declarative instrument profile schemas."""
    reqs = tuple(
        InstrumentAttributeRequirement(name=n, description=d, section=s, aliases=al)
        for n, d, s, al in attributes
    )
    return InstrumentProfile(
        profile_id=profile_id,
        instrument_family=instrument_family,
        default_instrument_type=default_instrument_type,
        description=description,
        attributes=reqs,
        allowed_instrument_types=allowed_instrument_types,
        supported_settlements=supported_settlements,
        supported_markets=supported_markets,
        disallowed_sectors=disallowed_sectors,
        required_sections=required_sections,
        required_sections_by_settlement=required_sections_by_settlement or {},
    )
