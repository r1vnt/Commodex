"""Base schema, validation, and composition templates for commodity profiles.

Commodity profiles define reusable commodity-specific schemas, attribute rules,
and composition templates without hardcoding actual commercial exchange products.
Requirements are evaluated contextually against the instrument type and settlement
type (e.g. physically delivered copper requires different quality terms from a
cash-settled copper index swap).
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field, fields, is_dataclass
from types import MappingProxyType
from typing import Any, cast

from ....core.calendar.provenance import freeze_audit_value
from ....core.units.registry import parse_unit
from ..base import ProductSpecification
from ..enums import CommoditySector, InstrumentType, MarketType, SettlementType
from ..identifiers import _text
from ..settlement import SettlementMethod, SettlementSpecification

__all__ = [
    "CommodityProfile",
    "ProfileAttributeRequirement",
    "ProfileValidationIssue",
    "ProfileValidationResult",
]

ALL_INSTRUMENTS: frozenset[InstrumentType] = frozenset(InstrumentType)
PHYSICAL_SETTLEMENTS: frozenset[SettlementType] = frozenset(
    {SettlementType.PHYSICAL, SettlementType.HYBRID, SettlementType.OPTIONAL}
)
CASH_SETTLEMENTS: frozenset[SettlementType] = frozenset(
    {SettlementType.CASH, SettlementType.HYBRID, SettlementType.OPTIONAL}
)
ALL_SETTLEMENTS: frozenset[SettlementType] = frozenset(SettlementType)


def _infer_settlement_type(spec: ProductSpecification) -> SettlementType | None:
    sec = spec.settlement
    if isinstance(sec, SettlementSpecification):
        method = sec.final_settlement_method
        if isinstance(method, SettlementType):
            return method
        if method in (SettlementMethod.CASH, SettlementMethod.NET_CASH, SettlementMethod.GROSS_CASH):
            return SettlementType.CASH
        if method in (
            SettlementMethod.PHYSICAL,
            SettlementMethod.NET_PHYSICAL,
            SettlementMethod.GROSS_PHYSICAL,
            SettlementMethod.IN_KIND,
        ):
            return SettlementType.PHYSICAL
        if method is SettlementMethod.HYBRID:
            return SettlementType.HYBRID
        if method is SettlementMethod.OPTIONAL:
            return SettlementType.OPTIONAL
    elif isinstance(sec, Mapping):
        raw = sec.get("settlement_type") or sec.get("method")
        if isinstance(raw, SettlementType):
            return raw
        if isinstance(raw, str):
            low = raw.strip().lower()
            for st in SettlementType:
                if low == st.value:
                    return st
            if "cash" in low:
                return SettlementType.CASH
            if "physical" in low:
                return SettlementType.PHYSICAL
    raw_param = spec.parameters.get("settlement_type")
    if isinstance(raw_param, SettlementType):
        return raw_param
    if isinstance(raw_param, str):
        try:
            return SettlementType(raw_param.strip().lower())
        except ValueError:
            return None
    return None


def _extract_keys_from_obj(obj: Any, *, depth: int = 0) -> set[str]:
    if obj is None or depth > 4:
        return set()
    keys: set[str] = set()
    if isinstance(obj, Mapping):
        for k, v in obj.items():
            if v is not None and v != () and v != "":
                keys.add(str(k).strip().lower())
            if isinstance(v, (Mapping, tuple, list)) or is_dataclass(v):
                keys.update(_extract_keys_from_obj(v, depth=depth + 1))
        return keys
    if isinstance(obj, (tuple, list, frozenset, set)):
        for item in obj:
            keys.update(_extract_keys_from_obj(item, depth=depth + 1))
        return keys
    if is_dataclass(obj) and not isinstance(obj, type):
        for f in fields(obj):
            val = getattr(obj, f.name, None)
            if val is not None and val != () and val != "":
                keys.add(f.name.lower())
                if f.name in ("attribute_id", "name", "key", "code") and isinstance(val, str):
                    keys.add(val.strip().lower())
                if isinstance(val, (Mapping, tuple, list)) or is_dataclass(val):
                    keys.update(_extract_keys_from_obj(val, depth=depth + 1))
    return keys


@dataclass(frozen=True, slots=True)
class ProfileAttributeRequirement:
    """Declarative commodity attribute requirement scoped by instrument and settlement type."""

    name: str
    description: str
    section: str = "parameters"
    aliases: tuple[str, ...] = ()
    required_for_settlements: frozenset[SettlementType] = frozenset()
    required_for_instruments: frozenset[InstrumentType] = frozenset()
    always_required: bool = False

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
        object.__setattr__(
            self,
            "required_for_instruments",
            frozenset(InstrumentType(i) for i in self.required_for_instruments),
        )
        if type(self.always_required) is not bool:
            raise TypeError("always_required must be bool")

    @property
    def accepted_names(self) -> frozenset[str]:
        return frozenset((self.name, *self.aliases))

    def applies_to(
        self,
        instrument_type: InstrumentType,
        settlement_type: SettlementType | None,
    ) -> bool:
        if self.always_required:
            return True
        if self.required_for_instruments and instrument_type not in self.required_for_instruments:
            return False
        if self.required_for_settlements:
            if settlement_type is None:
                return False
            if settlement_type not in self.required_for_settlements:
                return False
        return bool(self.required_for_instruments or self.required_for_settlements)


@dataclass(frozen=True, slots=True)
class ProfileValidationIssue:
    """Single validation diagnostic produced by a :class:`CommodityProfile`."""

    profile_id: str
    attribute: str
    section: str
    message: str
    severity: str = "error"


@dataclass(frozen=True, slots=True)
class ProfileValidationResult:
    """Result of validating a :class:`ProductSpecification` against a :class:`CommodityProfile`."""

    profile_id: str
    is_valid: bool
    issues: tuple[ProfileValidationIssue, ...]
    checked_attributes: tuple[str, ...]
    skipped_attributes: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class CommodityProfile:
    """Reusable commodity-specific schema, validator, and composition template."""

    profile_id: str
    commodity_family: str
    sector: CommoditySector | str
    description: str
    attributes: tuple[ProfileAttributeRequirement, ...]
    supported_instruments: frozenset[InstrumentType] = ALL_INSTRUMENTS
    supported_settlements: frozenset[SettlementType] = ALL_SETTLEMENTS
    typical_quantity_units: tuple[str, ...] = ()
    typical_quotation_units: tuple[str, ...] = ()
    required_sections_by_settlement: Mapping[SettlementType, frozenset[str]] = field(default_factory=dict)
    optional_attributes: tuple[str, ...] = ()
    metadata: Mapping[str, object] = field(default_factory=dict)

    def __post_init__(self) -> None:
        object.__setattr__(self, "profile_id", _text(self.profile_id, "profile_id").upper())
        object.__setattr__(self, "commodity_family", _text(self.commodity_family, "commodity_family").lower())
        object.__setattr__(self, "sector", CommoditySector(self.sector))
        object.__setattr__(self, "description", _text(self.description, "description"))
        attrs = tuple(self.attributes)
        if any(not isinstance(a, ProfileAttributeRequirement) for a in attrs):
            raise TypeError("attributes must contain ProfileAttributeRequirement instances")
        if len({a.name for a in attrs}) != len(attrs):
            raise ValueError("Profile attribute names must be unique")
        object.__setattr__(self, "attributes", attrs)
        object.__setattr__(
            self,
            "supported_instruments",
            frozenset(InstrumentType(i) for i in self.supported_instruments),
        )
        object.__setattr__(
            self,
            "supported_settlements",
            frozenset(SettlementType(s) for s in self.supported_settlements),
        )
        q_units = tuple(dict.fromkeys(_text(u, "typical_quantity_units[]") for u in self.typical_quantity_units))
        for u in q_units:
            parse_unit(u)
        object.__setattr__(self, "typical_quantity_units", q_units)
        p_units = tuple(dict.fromkeys(_text(u, "typical_quotation_units[]") for u in self.typical_quotation_units))
        object.__setattr__(self, "typical_quotation_units", p_units)
        req_sec = {
            SettlementType(k): frozenset(_text(s, "section").lower() for s in v)
            for k, v in self.required_sections_by_settlement.items()
        }
        object.__setattr__(self, "required_sections_by_settlement", MappingProxyType(req_sec))
        object.__setattr__(
            self,
            "optional_attributes",
            tuple(dict.fromkeys(_text(a, "optional_attributes[]").lower() for a in self.optional_attributes)),
        )
        if not isinstance(self.metadata, Mapping):
            raise TypeError("metadata must be a Mapping")
        object.__setattr__(self, "metadata", cast(Mapping[str, object], freeze_audit_value(self.metadata)))

    def required_attributes_for(
        self,
        instrument_type: InstrumentType | str,
        settlement_type: SettlementType | str | None = None,
    ) -> tuple[ProfileAttributeRequirement, ...]:
        inst = InstrumentType(instrument_type)
        settle = SettlementType(settlement_type) if settlement_type is not None else None
        return tuple(a for a in self.attributes if a.applies_to(inst, settle))

    def validate_specification(
        self,
        spec: ProductSpecification,
        *,
        settlement_type: SettlementType | str | None = None,
        raise_on_error: bool = True,
    ) -> ProfileValidationResult:
        """Validate ``spec`` using only requirements applicable to its instrument and settlement type."""
        if not isinstance(spec, ProductSpecification):
            raise TypeError("spec must be a ProductSpecification")
        settle = (
            SettlementType(settlement_type)
            if settlement_type is not None
            else _infer_settlement_type(spec)
        )
        issues: list[ProfileValidationIssue] = []

        if spec.instrument_type not in self.supported_instruments:
            issues.append(
                ProfileValidationIssue(
                    profile_id=self.profile_id,
                    attribute="instrument_type",
                    section="classification",
                    message=(
                        f"Instrument type {spec.instrument_type.value!r} is not supported by profile {self.profile_id}"
                    ),
                )
            )
        if settle is not None and settle not in self.supported_settlements:
            issues.append(
                ProfileValidationIssue(
                    profile_id=self.profile_id,
                    attribute="settlement_type",
                    section="settlement",
                    message=(
                        f"Settlement type {settle.value!r} is not supported by profile {self.profile_id}"
                    ),
                )
            )

        if settle is not None and settle in self.required_sections_by_settlement:
            for req_sec in sorted(self.required_sections_by_settlement[settle]):
                if getattr(spec, req_sec, None) is None:
                    issues.append(
                        ProfileValidationIssue(
                            profile_id=self.profile_id,
                            attribute=req_sec,
                            section=req_sec,
                            message=(
                                f"Profile {self.profile_id} requires section {req_sec!r} for "
                                f"{settle.value} {spec.instrument_type.value}"
                            ),
                        )
                    )

        # Collect supplied keys across parameters and all specification sections
        all_keys: set[str] = _extract_keys_from_obj(spec.parameters)
        section_keys: dict[str, set[str]] = {}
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
                extracted = _extract_keys_from_obj(sec_val)
                section_keys[sec_name] = extracted
                all_keys.update(extracted)

        checked: list[str] = []
        skipped: list[str] = []
        for req in self.attributes:
            if not req.applies_to(spec.instrument_type, settle):
                skipped.append(req.name)
                continue
            checked.append(req.name)
            candidate_keys = set(all_keys)
            if req.section in section_keys:
                candidate_keys.update(section_keys[req.section])
            if not (req.accepted_names & candidate_keys):
                issues.append(
                    ProfileValidationIssue(
                        profile_id=self.profile_id,
                        attribute=req.name,
                        section=req.section,
                        message=(
                            f"Profile {self.profile_id} requires attribute {req.name!r} "
                            f"({req.description}) for {settle.value if settle else 'unspecified'} "
                            f"{spec.instrument_type.value}"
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
            raise ValueError(f"Commodity profile validation failed ({self.profile_id}): {summary}")
        return result

    def compose_template(
        self,
        *,
        specification_id: str,
        version: str,
        product_id: str,
        commodity_id: str,
        instrument_type: InstrumentType | str,
        settlement_type: SettlementType | str | None = None,
        market_type: MarketType | str | None = None,
        name: str | None = None,
        parameters: Mapping[str, object] | None = None,
        validate: bool = True,
        **sections: Any,
    ) -> ProductSpecification:
        """Compose a :class:`ProductSpecification` stamped with this profile's sector and rules."""
        params: dict[str, object] = dict(parameters or {})
        params.setdefault("commodity_profile_id", self.profile_id)
        if settlement_type is not None:
            params.setdefault("settlement_type", SettlementType(settlement_type).value)
        spec = ProductSpecification(
            specification_id=specification_id,
            version=version,
            product_id=product_id,
            commodity_id=commodity_id,
            instrument_type=InstrumentType(instrument_type),
            name=name,
            market_type=MarketType(market_type) if market_type is not None else None,
            commodity_sector=self.sector,
            parameters=params,
            **sections,
        )
        if validate:
            self.validate_specification(spec, settlement_type=settlement_type, raise_on_error=True)
        return spec


def make_profile(
    *,
    profile_id: str,
    commodity_family: str,
    sector: CommoditySector,
    description: str,
    physical_attributes: Iterable[tuple[str, str, str, tuple[str, ...]]] = (),
    cash_attributes: Iterable[tuple[str, str, str, tuple[str, ...]]] = (),
    common_attributes: Iterable[tuple[str, str, str, tuple[str, ...]]] = (),
    supported_instruments: frozenset[InstrumentType] = ALL_INSTRUMENTS,
    supported_settlements: frozenset[SettlementType] = ALL_SETTLEMENTS,
    typical_quantity_units: tuple[str, ...] = (),
    typical_quotation_units: tuple[str, ...] = (),
    required_sections_by_settlement: Mapping[SettlementType, frozenset[str]] | None = None,
    optional_attributes: tuple[str, ...] = (),
) -> CommodityProfile:
    """Compact declarative builder for thin commodity profile schemas."""
    reqs: list[ProfileAttributeRequirement] = []
    for name, desc, sec, aliases in common_attributes:
        reqs.append(
            ProfileAttributeRequirement(
                name=name,
                description=desc,
                section=sec,
                aliases=aliases,
                always_required=True,
            )
        )
    for name, desc, sec, aliases in physical_attributes:
        reqs.append(
            ProfileAttributeRequirement(
                name=name,
                description=desc,
                section=sec,
                aliases=aliases,
                required_for_settlements=PHYSICAL_SETTLEMENTS,
            )
        )
    for name, desc, sec, aliases in cash_attributes:
        reqs.append(
            ProfileAttributeRequirement(
                name=name,
                description=desc,
                section=sec,
                aliases=aliases,
                required_for_settlements=CASH_SETTLEMENTS,
            )
        )
    return CommodityProfile(
        profile_id=profile_id,
        commodity_family=commodity_family,
        sector=sector,
        description=description,
        attributes=tuple(reqs),
        supported_instruments=supported_instruments,
        supported_settlements=supported_settlements,
        typical_quantity_units=typical_quantity_units,
        typical_quotation_units=typical_quotation_units,
        required_sections_by_settlement=required_sections_by_settlement or {},
        optional_attributes=optional_attributes,
    )
