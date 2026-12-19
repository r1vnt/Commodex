"""Fundamental immutable abstractions for Commodex commodity instruments.

Establishes :class:`BaseInstrument`, capability-backed category markers for the
thirteen core instrument abstractions (Section 2.1), deterministic SHA-256
fingerprinting, semantic equivalence, and safe dictionary round-trip
serialisation. Shared data structures live in :mod:`.types` and are re-exported
here for convenience.

Design invariants:
- Instrument definitions and all nested contractual terms are strictly immutable.
- Market prices, valuation outputs, Greeks, position sizes, P&L, delivered
  quantities, settlement statuses, margin requirements, and account balances are
  explicitly prohibited from instrument definitions.
- No mutable registries, no network calls, and no dependencies on Pricing or
  Risk layers.
"""

from __future__ import annotations

from abc import ABC, ABCMeta
from collections.abc import Mapping
from dataclasses import dataclass, field
from decimal import Decimal
from fractions import Fraction
from typing import Any, ClassVar, Self

from ...core.calendar.lifecycle.types import content_hash
from ...core.conventions.types import ConventionReference
from ..lifecycle.types import LifecycleReference
from ..specifications.identifiers import ContractId, InstrumentId, ProductId, _text
from ..specifications.types import SpecificationReference
from .context import InstrumentExposureContext
from .enums import InstrumentType
from .exceptions import CircularInstrumentCompositionError, InstrumentSerialisationError
from .types import (
    CalendarReference,
    CashFlowReference,
    CashflowRequirement,
    FORBIDDEN_INSTRUMENT_ATTRIBUTES,
    INSTRUMENT_SCHEMA_VERSION,
    InstrumentCapabilities,
    InstrumentCapability,
    InstrumentDependency,
    InstrumentExposure,
    InstrumentIdentity,
    InstrumentMetadata,
    InstrumentNotional,
    InstrumentQuantity,
    InstrumentTerms,
    InstrumentVersion,
    ObservationRequirement,
    PayoffRequirement,
    QuantityDefinition,
    SettlementDefinition,
    UnderlyingReference,
    _check_finite_and_safe,
    _coerce_lifecycle_ref,
    _coerce_ratio,
    _coerce_spec_ref,
    _decode_value,
    _encode_lifecycle_ref,
    _encode_spec_ref,
    _encode_value,
    _freeze_mapping,
    _freeze_str_mapping,
)

__all__ = (
    # Constants
    "INSTRUMENT_SCHEMA_VERSION",
    "FORBIDDEN_INSTRUMENT_ATTRIBUTES",
    # Re-exported shared immutable types & capability enum
    "InstrumentVersion",
    "InstrumentCapability",
    "InstrumentCapabilities",
    "InstrumentIdentity",
    "CalendarReference",
    "UnderlyingReference",
    "InstrumentDependency",
    "ObservationRequirement",
    "PayoffRequirement",
    "CashFlowReference",
    "CashflowRequirement",
    "InstrumentQuantity",
    "QuantityDefinition",
    "SettlementDefinition",
    "InstrumentTerms",
    "InstrumentMetadata",
    # Section 2.1 instrument abstractions (13)
    "BaseInstrument",
    "FinancialInstrument",
    "PhysicalInstrument",
    "DerivativeInstrument",
    "LinearInstrument",
    "NonLinearInstrument",
    "SingleLegInstrument",
    "MultiLegInstrument",
    "CompositeInstrument",
    "ContingentInstrument",
    "EntitlementInstrument",
    "ServiceInstrument",
    "CustomInstrument",
    # Subclass registration helper for polymorphic from_dict()
    "register_instrument_class",
)


# ---------------------------------------------------------------------------
# Polymorphic subclass registry for safe BaseInstrument.from_dict()
# ---------------------------------------------------------------------------

_INSTRUMENT_CLASS_REGISTRY: dict[str, type[BaseInstrument]] = {}


def register_instrument_class(name: str, cls: type[BaseInstrument]) -> None:
    """Register a :class:`BaseInstrument` subclass for polymorphic ``from_dict()``."""
    key = _text(name, "name")
    if not (isinstance(cls, type) and issubclass(cls, BaseInstrument)):
        raise TypeError("cls must be a BaseInstrument subclass")
    _INSTRUMENT_CLASS_REGISTRY[key] = cls


# ---------------------------------------------------------------------------
# Section 2.1 — Capability-backed abstract category markers
# ---------------------------------------------------------------------------


class _CapabilityMarkerMeta(ABCMeta):
    """Metaclass allowing category markers to work both as mixins and capability checks."""

    _marker_capability: InstrumentCapability | None = None

    def __instancecheck__(cls, instance: Any) -> bool:
        if super().__instancecheck__(instance):
            return True
        cap = getattr(cls, "_marker_capability", None)
        if cap is not None and isinstance(instance, BaseInstrument):
            return cap in instance.get_capabilities()
        return False


class _InstrumentCategoryMarker(ABC, metaclass=_CapabilityMarkerMeta):
    """Pure capability-marker base with no instance state (safe for frozen dataclass MRO)."""

    __slots__ = ()
    _marker_capability: ClassVar[InstrumentCapability | None] = None


class FinancialInstrument(_InstrumentCategoryMarker):
    """Financial contractual exposure category marker."""

    __slots__ = ()
    _marker_capability: ClassVar[InstrumentCapability] = InstrumentCapability.FINANCIAL


class PhysicalInstrument(_InstrumentCategoryMarker):
    """Physical commodity delivery exposure category marker."""

    __slots__ = ()
    _marker_capability: ClassVar[InstrumentCapability] = InstrumentCapability.PHYSICAL


class DerivativeInstrument(_InstrumentCategoryMarker):
    """Instrument dependent on one or more underlying references."""

    __slots__ = ()
    _marker_capability: ClassVar[InstrumentCapability] = InstrumentCapability.DERIVATIVE


class LinearInstrument(_InstrumentCategoryMarker):
    """Linear contractual payoff structure category marker."""

    __slots__ = ()
    _marker_capability: ClassVar[InstrumentCapability] = InstrumentCapability.LINEAR


class NonLinearInstrument(_InstrumentCategoryMarker):
    """Non-linear or conditional payoff structure category marker."""

    __slots__ = ()
    _marker_capability: ClassVar[InstrumentCapability] = InstrumentCapability.NON_LINEAR


class SingleLegInstrument(_InstrumentCategoryMarker):
    """Single economic component category marker."""

    __slots__ = ()
    _marker_capability: ClassVar[InstrumentCapability] = InstrumentCapability.SINGLE_LEG


class MultiLegInstrument(_InstrumentCategoryMarker):
    """Multiple economic components category marker."""

    __slots__ = ()
    _marker_capability: ClassVar[InstrumentCapability] = InstrumentCapability.MULTI_LEG


class ContingentInstrument(_InstrumentCategoryMarker):
    """Obligations dependent on contractual conditions category marker."""

    __slots__ = ()
    _marker_capability: ClassVar[InstrumentCapability] = InstrumentCapability.CONTINGENT


class EntitlementInstrument(_InstrumentCategoryMarker):
    """Contractual rights or transferable entitlements category marker."""

    __slots__ = ()
    _marker_capability: ClassVar[InstrumentCapability] = InstrumentCapability.ENTITLEMENT


class ServiceInstrument(_InstrumentCategoryMarker):
    """Storage, capacity, or transportation service instrument category marker."""

    __slots__ = ()
    _marker_capability: ClassVar[InstrumentCapability] = InstrumentCapability.SERVICE


# ---------------------------------------------------------------------------
# Section 2.2 & 2.3 — BaseInstrument
# ---------------------------------------------------------------------------


@dataclass(frozen=True, kw_only=True)
class BaseInstrument(ABC):
    """Common immutable definition of a commodity instrument.

    Contains only static contractual definition, identity, specification and
    lifecycle references, explicit dependencies, and declarative requirements.
    Live market prices, valuation results, Greeks, positions, P&L, delivered
    quantities, settlement statuses, margins, and account balances are strictly
    excluded.
    """

    instrument_class_name: ClassVar[str] = "base_instrument"

    instrument_id: InstrumentId
    instrument_type: InstrumentType
    specification_reference: SpecificationReference
    version: InstrumentVersion
    terms: InstrumentTerms
    underlying_references: tuple[UnderlyingReference, ...] = ()
    lifecycle_reference: LifecycleReference | None = None
    metadata: InstrumentMetadata | None = None
    product_id: ProductId | None = None
    contract_id: ContractId | None = None
    external_identifiers: Mapping[str, str] = field(default_factory=dict)
    dependencies: tuple[InstrumentDependency, ...] = ()
    capabilities: frozenset[InstrumentCapability] = field(default_factory=frozenset)

    def __init_subclass__(cls, **kwargs: Any) -> None:
        super().__init_subclass__(**kwargs)
        # Enforce Section 2.4: reject forbidden runtime fields declared on subclasses
        annotations = getattr(cls, "__annotations__", {})
        for field_name in annotations:
            if field_name.strip().lower() in FORBIDDEN_INSTRUMENT_ATTRIBUTES:
                raise TypeError(
                    f"Instrument subclass {cls.__name__!r} cannot declare forbidden runtime attribute {field_name!r}"
                )
        key = getattr(cls, "instrument_class_name", None)
        if isinstance(key, str) and key.strip() and key != "base_instrument":
            _INSTRUMENT_CLASS_REGISTRY[key.strip()] = cls
        _INSTRUMENT_CLASS_REGISTRY[cls.__name__] = cls

    def __post_init__(self) -> None:
        object.__setattr__(self, "instrument_id", InstrumentId(self.instrument_id))
        it = (
            self.instrument_type
            if isinstance(self.instrument_type, InstrumentType)
            else InstrumentType(str(self.instrument_type).strip().lower())
        )
        object.__setattr__(self, "instrument_type", it)
        object.__setattr__(self, "specification_reference", _coerce_spec_ref(self.specification_reference))
        object.__setattr__(self, "version", InstrumentVersion(self.version))
        if not isinstance(self.terms, InstrumentTerms):
            raise TypeError("terms must be an InstrumentTerms instance")

        underlyings = tuple(
            u if isinstance(u, UnderlyingReference) else UnderlyingReference.from_dict(u)
            for u in self.underlying_references
        )
        object.__setattr__(self, "underlying_references", underlyings)
        object.__setattr__(self, "lifecycle_reference", _coerce_lifecycle_ref(self.lifecycle_reference))
        if self.metadata is not None and not isinstance(self.metadata, InstrumentMetadata):
            raise TypeError("metadata must be an InstrumentMetadata or None")
        if self.product_id is not None:
            object.__setattr__(self, "product_id", ProductId(self.product_id))
        if self.contract_id is not None:
            object.__setattr__(self, "contract_id", ContractId(self.contract_id))
        object.__setattr__(
            self,
            "external_identifiers",
            _freeze_str_mapping(self.external_identifiers, "external_identifiers"),
        )
        deps = tuple(
            d if isinstance(d, InstrumentDependency) else InstrumentDependency.from_dict(d)
            for d in self.dependencies
        )
        object.__setattr__(self, "dependencies", deps)

        # Merge explicit capabilities with inherited category markers and inferred traits
        raw_caps = (
            self.capabilities.capabilities
            if isinstance(self.capabilities, InstrumentCapabilities)
            else self.capabilities
        )
        caps: set[InstrumentCapability] = {
            c if isinstance(c, InstrumentCapability) else InstrumentCapability(str(c).strip().lower())
            for c in raw_caps
        }
        for cls in type(self).__mro__:
            marker_cap = getattr(cls, "_marker_capability", None)
            if isinstance(marker_cap, InstrumentCapability):
                caps.add(marker_cap)
        if self.terms.settlement_definition is not None:
            caps.add(InstrumentCapability.SETTLEABLE)
            if self.terms.settlement_definition.settlement_method in {"physical", "hybrid"}:
                caps.add(InstrumentCapability.DELIVERABLE)
        if self.terms.observation_requirements:
            caps.add(InstrumentCapability.OBSERVABLE)
        if self.terms.payoff_requirements:
            caps.add(InstrumentCapability.PAYOFF_BEARING)
        if self.terms.cashflow_requirements:
            caps.add(InstrumentCapability.CASHFLOW_GENERATING)
        object.__setattr__(self, "capabilities", frozenset(caps))

        self.validate()

    # -- Section 2.3 Required public query methods --------------------------

    def get_identity(self) -> InstrumentIdentity:
        """Return the immutable :class:`InstrumentIdentity` of this instrument."""
        return InstrumentIdentity(
            instrument_id=self.instrument_id,
            instrument_type=self.instrument_type,
            version=self.version,
            specification_reference=self.specification_reference,
            product_id=self.product_id,
            contract_id=self.contract_id,
            external_identifiers=self.external_identifiers,
        )

    def get_instrument_type(self) -> InstrumentType:
        """Return the instrument's :class:`InstrumentType`."""
        return self.instrument_type

    def get_specification_reference(self) -> SpecificationReference:
        """Return the versioned :class:`SpecificationReference`."""
        return self.specification_reference

    def get_convention_references(self) -> tuple[ConventionReference, ...]:
        """Return all deduplicated Core :class:`ConventionReference` bindings."""
        refs: list[ConventionReference] = list(self.terms.convention_references)
        if (
            self.terms.settlement_definition is not None
            and self.terms.settlement_definition.convention_reference is not None
        ):
            refs.append(self.terms.settlement_definition.convention_reference)
        seen: dict[tuple[str, str | None], ConventionReference] = {}
        for r in refs:
            key = (str(r.convention_id), str(r.version) if r.version else None)
            seen.setdefault(key, r)
        return tuple(seen[k] for k in sorted(seen, key=lambda item: (item[0], item[1] or "")))

    def get_calendar_references(self) -> tuple[CalendarReference, ...]:
        """Return all deduplicated :class:`CalendarReference` bindings."""
        seen: dict[tuple[str, str | None, str | None], CalendarReference] = {}
        for r in self.terms.calendar_references:
            key = (r.calendar_id, r.version, r.role)
            seen.setdefault(key, r)
        for obs in self.terms.observation_requirements:
            if obs.calendar_id is not None:
                key = (obs.calendar_id, None, "observation")
                if not any(k[0] == obs.calendar_id for k in seen):
                    seen[key] = CalendarReference(calendar_id=obs.calendar_id, role="observation")
        for cf in self.terms.cashflow_requirements:
            if cf.calendar_id is not None:
                key = (cf.calendar_id, None, "payment")
                if not any(k[0] == cf.calendar_id for k in seen):
                    seen[key] = CalendarReference(calendar_id=cf.calendar_id, role="payment")
        return tuple(seen[k] for k in sorted(seen, key=lambda item: (item[0], item[1] or "", item[2] or "")))

    def get_terms(self) -> InstrumentTerms:
        """Return the immutable contractual :class:`InstrumentTerms`."""
        return self.terms

    def get_underlyings(self) -> tuple[UnderlyingReference, ...]:
        """Return the instrument's declared :class:`UnderlyingReference` tuple."""
        return self.underlying_references

    def get_dependencies(self) -> tuple[InstrumentDependency, ...]:
        """Return explicit and derived upstream :class:`InstrumentDependency` declarations."""
        by_key: dict[tuple[str, str, str], InstrumentDependency] = {}
        for dep in self.dependencies:
            by_key[(dep.dependency_type, dep.target_id, dep.dependency_id)] = dep

        spec_ref = self.specification_reference
        spec_dep = InstrumentDependency(
            dependency_id=f"spec:{spec_ref.specification_id}",
            dependency_type="specification",
            target_id=str(spec_ref.specification_id),
            version=str(spec_ref.version) if spec_ref.version is not None else None,
            required=True,
        )
        by_key.setdefault((spec_dep.dependency_type, spec_dep.target_id, spec_dep.dependency_id), spec_dep)

        if self.lifecycle_reference is not None:
            lc_dep = InstrumentDependency(
                dependency_id=f"lifecycle:{self.lifecycle_reference.lifecycle_id}",
                dependency_type="lifecycle",
                target_id=str(self.lifecycle_reference.lifecycle_id),
                version=self.lifecycle_reference.version,
                required=True,
            )
            by_key.setdefault((lc_dep.dependency_type, lc_dep.target_id, lc_dep.dependency_id), lc_dep)

        for cref in self.get_convention_references():
            cdep = InstrumentDependency(
                dependency_id=f"convention:{cref.convention_id}",
                dependency_type="convention",
                target_id=str(cref.convention_id),
                version=str(cref.version) if cref.version is not None else None,
                required=True,
            )
            by_key.setdefault((cdep.dependency_type, cdep.target_id, cdep.dependency_id), cdep)

        for cal in self.get_calendar_references():
            cal_dep = InstrumentDependency(
                dependency_id=f"calendar:{cal.calendar_id}",
                dependency_type="calendar",
                target_id=cal.calendar_id,
                version=cal.version,
                required=True,
            )
            by_key.setdefault((cal_dep.dependency_type, cal_dep.target_id, cal_dep.dependency_id), cal_dep)

        for u in self.get_underlyings():
            udep = InstrumentDependency(
                dependency_id=f"underlying:{u.reference_id}",
                dependency_type="underlying",
                target_id=u.reference_id,
                version=u.version,
                required=True,
            )
            by_key.setdefault((udep.dependency_type, udep.target_id, udep.dependency_id), udep)

        return tuple(by_key[k] for k in sorted(by_key))

    def get_capabilities(self) -> frozenset[InstrumentCapability]:
        """Return the immutable set of :class:`InstrumentCapability` markers."""
        return self.capabilities

    def get_quantity_definition(self) -> InstrumentQuantity | None:
        """Return the contractual :class:`InstrumentQuantity`, if specified."""
        return self.terms.quantity_definition

    def get_notional_definition(self) -> InstrumentNotional | None:
        """Return the contractual reference notional, if declared."""
        return self.terms.notional_definition

    def get_contractual_exposure(
        self, *, context: InstrumentExposureContext | None = None,
    ) -> tuple[InstrumentExposure, ...]:
        """Delegate exposure resolution to the existing exposure engine."""
        from .exposure import get_contractual_exposure

        return get_contractual_exposure(self, context=context)

    def get_settlement_definition(self) -> SettlementDefinition | None:
        """Return the contractual :class:`SettlementDefinition`, if specified."""
        return self.terms.settlement_definition

    def get_lifecycle_reference(self) -> LifecycleReference | None:
        """Return the linked :class:`LifecycleReference`, if specified."""
        return self.lifecycle_reference

    def get_required_observations(self) -> tuple[ObservationRequirement, ...]:
        """Return all required market, benchmark, or physical observations."""
        return self.terms.observation_requirements

    def get_payoff_requirements(self) -> tuple[PayoffRequirement, ...]:
        """Return declarative payoff input requirements."""
        return self.terms.payoff_requirements

    def get_cashflow_requirements(self) -> tuple[CashFlowReference, ...]:
        """Return declarative cashflow requirements."""
        return self.terms.cashflow_requirements

    # -- Validation, Fingerprinting, Equivalence, and Serialisation ---------

    def validate(self) -> None:
        """Validate structural, contractual, and capability invariants."""
        for attr_name in getattr(self, "__dict__", ()):
            if attr_name.strip().lower() in FORBIDDEN_INSTRUMENT_ATTRIBUTES:
                raise ValueError(
                    f"Forbidden runtime/market/account attribute {attr_name!r} present on {type(self).__name__}"
                )

        caps = self.get_capabilities()
        if InstrumentCapability.SINGLE_LEG in caps and InstrumentCapability.MULTI_LEG in caps:
            raise ValueError("Instrument cannot simultaneously be SINGLE_LEG and MULTI_LEG")
        if (
            InstrumentCapability.LINEAR in caps
            and InstrumentCapability.NON_LINEAR in caps
            and InstrumentCapability.COMPOSITE not in caps
        ):
            raise ValueError(
                "Non-composite instrument cannot simultaneously declare LINEAR and NON_LINEAR payoff capabilities"
            )
        if InstrumentCapability.DERIVATIVE in caps and not self.get_underlyings():
            raise ValueError(
                f"Derivative instrument {self.instrument_id!r} must declare at least one UnderlyingReference"
            )

        dep_ids = [d.dependency_id for d in self.dependencies]
        if len(set(dep_ids)) != len(dep_ids):
            raise ValueError("Duplicate dependency_id values in explicit dependencies")

        obs_ids = [o.requirement_id for o in self.terms.observation_requirements]
        if len(set(obs_ids)) != len(obs_ids):
            raise ValueError("Duplicate requirement_id values in observation_requirements")

        self._validate_instrument()

    def _validate_instrument(self) -> None:
        """Subclass hook for instrument-specific structural validation."""

    def _extra_serialisation_fields(self) -> dict[str, Any]:
        """Subclass hook for additional deterministic serialised fields."""
        return {}

    def fingerprint(self) -> str:
        """Return a deterministic SHA-256 content hash of this instrument definition."""
        return content_hash(self.to_dict(include_fingerprint=False))

    def _canonical_equivalence_payload(
        self,
        *,
        ignore_metadata: bool,
        ignore_identity: bool,
    ) -> dict[str, Any]:
        payload = self.to_dict(include_fingerprint=False)
        if ignore_metadata:
            payload.pop("metadata", None)
        if ignore_identity:
            payload.pop("instrument_id", None)
            payload.pop("contract_id", None)
            payload.pop("external_identifiers", None)
        return payload

    def equivalent_to(
        self,
        other: object,
        *,
        ignore_metadata: bool = True,
        ignore_identity: bool = False,
    ) -> bool:
        """Return True if ``other`` defines the same canonical contractual instrument."""
        if not isinstance(other, BaseInstrument):
            return False
        left = self._canonical_equivalence_payload(
            ignore_metadata=ignore_metadata,
            ignore_identity=ignore_identity,
        )
        right = other._canonical_equivalence_payload(
            ignore_metadata=ignore_metadata,
            ignore_identity=ignore_identity,
        )
        return content_hash(left) == content_hash(right)

    def to_dict(self, *, include_fingerprint: bool = True) -> dict[str, Any]:
        """Serialise this instrument to a deterministic, JSON-safe dictionary."""
        data: dict[str, Any] = {
            "schema_version": INSTRUMENT_SCHEMA_VERSION,
            "instrument_class": self.instrument_class_name,
            "instrument_id": str(self.instrument_id),
            "instrument_type": self.instrument_type.value,
            "specification_reference": _encode_spec_ref(self.specification_reference),
            "version": str(self.version),
            "terms": self.terms.to_dict(),
            "underlying_references": [u.to_dict() for u in self.underlying_references],
            "lifecycle_reference": _encode_lifecycle_ref(self.lifecycle_reference),
            "metadata": self.metadata.to_dict() if self.metadata is not None else None,
            "product_id": str(self.product_id) if self.product_id is not None else None,
            "contract_id": str(self.contract_id) if self.contract_id is not None else None,
            "external_identifiers": dict(self.external_identifiers),
            "dependencies": [d.to_dict() for d in self.dependencies],
            "capabilities": sorted(c.value for c in self.capabilities),
        }
        extra = self._extra_serialisation_fields()
        if extra:
            data.update(extra)
        if include_fingerprint:
            data["fingerprint"] = content_hash(data)
        return data

    @classmethod
    def _common_kwargs_from_dict(cls, data: Mapping[str, Any]) -> dict[str, Any]:
        _check_finite_and_safe(data, path="instrument")
        meta_raw = data.get("metadata")
        return {
            "instrument_id": InstrumentId(str(data["instrument_id"])),
            "instrument_type": InstrumentType(str(data["instrument_type"])),
            "specification_reference": _coerce_spec_ref(data["specification_reference"]),
            "version": InstrumentVersion(str(data["version"])),
            "terms": InstrumentTerms.from_dict(data["terms"]),
            "underlying_references": tuple(
                UnderlyingReference.from_dict(u) for u in (data.get("underlying_references") or ())
            ),
            "lifecycle_reference": _coerce_lifecycle_ref(data.get("lifecycle_reference")),
            "metadata": InstrumentMetadata.from_dict(meta_raw) if meta_raw is not None else None,
            "product_id": ProductId(str(data["product_id"])) if data.get("product_id") is not None else None,
            "contract_id": ContractId(str(data["contract_id"])) if data.get("contract_id") is not None else None,
            "external_identifiers": dict(data.get("external_identifiers") or {}),
            "dependencies": tuple(
                InstrumentDependency.from_dict(d) for d in (data.get("dependencies") or ())
            ),
            "capabilities": frozenset(
                InstrumentCapability(str(c)) for c in (data.get("capabilities") or ())
            ),
        }

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> Self:
        """Reconstruct a validated immutable instrument from a dictionary payload."""
        if not isinstance(data, Mapping):
            raise TypeError("Instrument payload must be a mapping")
        if cls is BaseInstrument:
            target_name = str(data.get("instrument_class") or "").strip()
            target_cls = _INSTRUMENT_CLASS_REGISTRY.get(target_name)
            if target_cls is None:
                raise InstrumentSerialisationError(
                    f"Unknown instrument_class {target_name!r}; register subclass via register_instrument_class()"
                )
            return target_cls.from_dict(data)  # type: ignore[return-value]
        kwargs = cls._common_kwargs_from_dict(data)
        return cls(**kwargs)


# ---------------------------------------------------------------------------
# Concrete Section 2.1 instrument abstractions: Composite & Custom
# ---------------------------------------------------------------------------


@dataclass(frozen=True, kw_only=True)
class CompositeInstrument(BaseInstrument, MultiLegInstrument):
    """Immutable instrument composed of two or more component instruments."""

    instrument_class_name: ClassVar[str] = "composite_instrument"
    _marker_capability: ClassVar[InstrumentCapability] = InstrumentCapability.COMPOSITE

    components: tuple[BaseInstrument, ...]
    component_weights: tuple[Decimal | Fraction, ...] = ()
    composition_rule: str = "bundle"

    def __post_init__(self) -> None:
        comps = tuple(self.components)
        if len(comps) < 2:
            raise ValueError("CompositeInstrument requires at least two component instruments")
        if any(not isinstance(c, BaseInstrument) for c in comps):
            raise TypeError("components must contain BaseInstrument instances")
        object.__setattr__(self, "components", comps)

        if self.component_weights:
            weights = tuple(_coerce_ratio(w, "component_weights item") for w in self.component_weights)
            if len(weights) != len(comps):
                raise ValueError("component_weights length must match components length")
            object.__setattr__(self, "component_weights", weights)
        else:
            object.__setattr__(self, "component_weights", tuple(Decimal("1") for _ in comps))

        object.__setattr__(self, "composition_rule", _text(self.composition_rule, "composition_rule").lower())
        super().__post_init__()

    def _validate_instrument(self) -> None:
        def _walk(inst: BaseInstrument, ancestors: frozenset[str]) -> None:
            iid = str(inst.instrument_id)
            if iid in ancestors:
                raise CircularInstrumentCompositionError(
                    f"Circular composition detected involving instrument_id {iid!r}", instrument_id=iid,
                )
            if isinstance(inst, CompositeInstrument):
                next_anc = ancestors | {iid}
                for child in inst.components:
                    _walk(child, next_anc)

        _walk(self, frozenset())

    def get_underlyings(self) -> tuple[UnderlyingReference, ...]:
        seen: dict[str, UnderlyingReference] = {}
        for u in self.underlying_references:
            seen.setdefault(u.reference_id, u)
        for comp in self.components:
            for u in comp.get_underlyings():
                seen.setdefault(u.reference_id, u)
        return tuple(seen[k] for k in sorted(seen))

    def get_convention_references(self) -> tuple[ConventionReference, ...]:
        seen: dict[tuple[str, str | None], ConventionReference] = {}
        for r in super().get_convention_references():
            seen.setdefault((str(r.convention_id), str(r.version) if r.version else None), r)
        for comp in self.components:
            for r in comp.get_convention_references():
                seen.setdefault((str(r.convention_id), str(r.version) if r.version else None), r)
        return tuple(seen[k] for k in sorted(seen, key=lambda item: (item[0], item[1] or "")))

    def get_calendar_references(self) -> tuple[CalendarReference, ...]:
        seen: dict[tuple[str, str | None, str | None], CalendarReference] = {}
        for r in super().get_calendar_references():
            seen.setdefault((r.calendar_id, r.version, r.role), r)
        for comp in self.components:
            for r in comp.get_calendar_references():
                seen.setdefault((r.calendar_id, r.version, r.role), r)
        return tuple(seen[k] for k in sorted(seen, key=lambda item: (item[0], item[1] or "", item[2] or "")))

    def get_required_observations(self) -> tuple[ObservationRequirement, ...]:
        seen: dict[str, ObservationRequirement] = {}
        for o in self.terms.observation_requirements:
            seen.setdefault(o.requirement_id, o)
        for comp in self.components:
            for o in comp.get_required_observations():
                seen.setdefault(o.requirement_id, o)
        return tuple(seen[k] for k in sorted(seen))

    def get_payoff_requirements(self) -> tuple[PayoffRequirement, ...]:
        reqs = list(self.terms.payoff_requirements)
        for comp in self.components:
            reqs.extend(comp.get_payoff_requirements())
        return tuple(reqs)

    def get_cashflow_requirements(self) -> tuple[CashFlowReference, ...]:
        seen: dict[str, CashFlowReference] = {}
        for c in self.terms.cashflow_requirements:
            seen.setdefault(c.cashflow_id, c)
        for comp in self.components:
            for c in comp.get_cashflow_requirements():
                seen.setdefault(c.cashflow_id, c)
        return tuple(seen[k] for k in sorted(seen))

    def get_dependencies(self) -> tuple[InstrumentDependency, ...]:
        by_key: dict[tuple[str, str, str], InstrumentDependency] = {
            (d.dependency_type, d.target_id, d.dependency_id): d
            for d in super().get_dependencies()
        }
        for comp in self.components:
            cdep = InstrumentDependency(
                dependency_id=f"component:{comp.instrument_id}",
                dependency_type="component_instrument",
                target_id=str(comp.instrument_id),
                version=str(comp.version),
                required=True,
            )
            by_key.setdefault((cdep.dependency_type, cdep.target_id, cdep.dependency_id), cdep)
            for child_dep in comp.get_dependencies():
                by_key.setdefault(
                    (child_dep.dependency_type, child_dep.target_id, child_dep.dependency_id),
                    child_dep,
                )
        return tuple(by_key[k] for k in sorted(by_key))

    def _extra_serialisation_fields(self) -> dict[str, Any]:
        return {
            "components": [c.to_dict(include_fingerprint=False) for c in self.components],
            "component_weights": [_encode_value(w) for w in self.component_weights],
            "composition_rule": self.composition_rule,
        }

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> Self:
        kwargs = cls._common_kwargs_from_dict(data)
        comps = tuple(BaseInstrument.from_dict(c) for c in (data.get("components") or ()))
        weights = tuple(_decode_value(w) for w in (data.get("component_weights") or ()))
        return cls(
            **kwargs,
            components=comps,
            component_weights=weights,
            composition_rule=str(data.get("composition_rule") or "bundle"),
        )


@dataclass(frozen=True, kw_only=True)
class CustomInstrument(BaseInstrument):
    """Immutable instrument for externally or bilaterally defined contractual structures."""

    instrument_class_name: ClassVar[str] = "custom_instrument"
    _marker_capability: ClassVar[InstrumentCapability] = InstrumentCapability.CUSTOM

    custom_type_name: str
    definition_source: str = "external"
    custom_attributes: Mapping[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        object.__setattr__(self, "custom_type_name", _text(self.custom_type_name, "custom_type_name"))
        object.__setattr__(self, "definition_source", _text(self.definition_source, "definition_source"))
        object.__setattr__(
            self,
            "custom_attributes",
            _freeze_mapping(self.custom_attributes, "custom_attributes"),
        )
        raw_caps = (
            self.capabilities.capabilities
            if isinstance(self.capabilities, InstrumentCapabilities)
            else self.capabilities
        )
        caps = frozenset(raw_caps) | {
            InstrumentCapability.CUSTOM,
            InstrumentCapability.EXTERNALLY_DEFINED,
        }
        object.__setattr__(self, "capabilities", caps)
        super().__post_init__()

    def _extra_serialisation_fields(self) -> dict[str, Any]:
        return {
            "custom_type_name": self.custom_type_name,
            "definition_source": self.definition_source,
            "custom_attributes": _encode_value(self.custom_attributes),
        }

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> Self:
        kwargs = cls._common_kwargs_from_dict(data)
        return cls(
            **kwargs,
            custom_type_name=str(data["custom_type_name"]),
            definition_source=str(data.get("definition_source") or "external"),
            custom_attributes=_decode_value(data.get("custom_attributes") or {}),
        )
