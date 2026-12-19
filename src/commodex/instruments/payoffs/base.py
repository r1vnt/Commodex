"""Fundamental immutable payoff abstractions and composable capability markers.

Establishes :class:`BasePayoff`, :class:`PayoffProtocol`, capability-backed
markers for all sixteen core payoff abstractions, deterministic SHA-256
fingerprinting, and :class:`CustomPayoff` for user-supplied deterministic
contractual calculations.

Design invariants:
- A payoff represents a pure, deterministic contractual mathematical outcome,
  independent of the instrument that consumes it.
- Identical contractual terms, observations, exercise decisions, state, and
  numerical policies MUST produce identical evaluation results and fingerprints.
- Payoff definitions are strictly immutable and free of valuation/risk runtime
  artefacts (no NPV, fair value, Greeks, P&L, or discount curves).
- Prefer composable :class:`PayoffCapability` markers and structural
  :class:`PayoffProtocol` contracts over deep inheritance hierarchies.
"""

from __future__ import annotations

import hashlib
import json
from abc import ABC, ABCMeta, abstractmethod
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass, field, fields
from datetime import date, datetime
from decimal import Decimal
from enum import StrEnum
from fractions import Fraction
from types import MappingProxyType
from typing import Any, ClassVar, Protocol, runtime_checkable

from ..observables.requirements import ObservationRequirement
from ..specifications.identifiers import _text

__all__ = (
    # Constants & capability vocabulary
    "PAYOFF_SCHEMA_VERSION",
    "FORBIDDEN_PAYOFF_ATTRIBUTES",
    "PayoffCapability",
    # Structural protocols
    "PayoffProtocol",
    "CompositePayoffProtocol",
    "PathDependentPayoffProtocol",
    "StateDependentPayoffProtocol",
    "ConditionalPayoffProtocol",
    "MultiAssetPayoffProtocol",
    # Base & 15 composable payoff abstractions + CustomPayoff
    "BasePayoff",
    "ScalarPayoff",
    "LinearPayoff",
    "NonLinearPayoff",
    "TerminalPayoff",
    "PeriodicPayoff",
    "PathDependentPayoff",
    "StateDependentPayoff",
    "ConditionalPayoff",
    "ContingentPayoff",
    "CompositePayoff",
    "MultiAssetPayoff",
    "PhysicalPayoff",
    "QuantityPayoff",
    "EntitlementPayoff",
    "CustomPayoff",
    # Helpers
    "get_payoff_capabilities",
    "has_payoff_capability",
    "validate_payoff_protocol",
    "verify_deterministic_evaluation",
)

PAYOFF_SCHEMA_VERSION: str = "1"

FORBIDDEN_PAYOFF_ATTRIBUTES: frozenset[str] = frozenset(
    {
        "npv",
        "fair_value",
        "present_value",
        "pv",
        "greeks",
        "delta",
        "gamma",
        "vega",
        "theta",
        "rho",
        "pnl",
        "unrealised_pnl",
        "realised_pnl",
        "discount_curve",
        "volatility_surface",
        "market_price",
        "margin_requirement",
        "position_size",
    }
)


class PayoffCapability(StrEnum):
    """Composable contractual payoff capability markers avoiding deep inheritance."""

    SCALAR = "scalar"
    LINEAR = "linear"
    NON_LINEAR = "non_linear"
    TERMINAL = "terminal"
    PERIODIC = "periodic"
    PATH_DEPENDENT = "path_dependent"
    STATE_DEPENDENT = "state_dependent"
    CONDITIONAL = "conditional"
    CONTINGENT = "contingent"
    COMPOSITE = "composite"
    MULTI_ASSET = "multi_asset"
    PHYSICAL = "physical"
    QUANTITY = "quantity"
    ENTITLEMENT = "entitlement"
    CUSTOM = "custom"


def _opt_text(value: str | None, name: str) -> str | None:
    if value is None:
        return None
    return _text(value, name)


def _freeze_mapping(mapping: Mapping[str, Any] | None, name: str = "metadata") -> Mapping[str, Any]:
    if not mapping:
        return MappingProxyType({})
    if not isinstance(mapping, Mapping):
        raise TypeError(f"{name} must be a Mapping or None")
    frozen: dict[str, Any] = {}
    for k, v in sorted(mapping.items(), key=lambda kv: str(kv[0])):
        key = _text(str(k), f"{name}_key")
        if key.lower() in FORBIDDEN_PAYOFF_ATTRIBUTES:
            raise ValueError(
                f"{name} key {key!r} is forbidden in a payoff definition "
                "(payoffs represent contractual outcomes, not valuation or risk state)"
            )
        frozen[key] = _freeze_value(v)
    return MappingProxyType(frozen)


def _freeze_value(value: Any) -> Any:
    if isinstance(value, Mapping):
        return MappingProxyType({str(k): _freeze_value(v) for k, v in sorted(value.items(), key=lambda kv: str(kv[0]))})
    if isinstance(value, (list, tuple)):
        return tuple(_freeze_value(v) for v in value)
    if isinstance(value, (set, frozenset)):
        return frozenset(_freeze_value(v) for v in value)
    return value


def _canonical_encode(value: Any) -> Any:
    """Deterministically encode contractual values for SHA-256 fingerprinting."""
    if value is None or isinstance(value, (bool, int, str)):
        return value
    if isinstance(value, Decimal):
        if not value.is_finite():
            raise ValueError("Non-finite Decimal cannot be fingerprinted")
        return {"__type__": "decimal", "value": format(value.normalize(), "f")}
    if isinstance(value, Fraction):
        return {"__type__": "fraction", "n": value.numerator, "d": value.denominator}
    if isinstance(value, float):
        raise TypeError("Raw float is prohibited in canonical contractual payoff terms; use Decimal")
    if isinstance(value, datetime):
        if value.tzinfo is None:
            raise ValueError("Naive datetime is prohibited in payoff terms; supply timezone-aware UTC")
        return {"__type__": "datetime", "value": value.isoformat()}
    if isinstance(value, date):
        return {"__type__": "date", "value": value.isoformat()}
    if isinstance(value, StrEnum):
        return value.value
    if isinstance(value, BasePayoff):
        return {"__type__": "payoff", "fingerprint": value.fingerprint()}
    if isinstance(value, ObservationRequirement):
        return {
            "__type__": "observation_requirement",
            "requirement_id": value.requirement_id,
            "observable_id": str(value.observable_id),
            "required_unit": value.required_unit,
            "required_currency": value.required_currency,
            "revision_policy": value.revision_policy.value,
            "missing_data_policy": value.missing_data_policy.value,
            "required": value.required,
        }
    if isinstance(value, Mapping):
        return {str(k): _canonical_encode(v) for k, v in sorted(value.items(), key=lambda kv: str(kv[0]))}
    if isinstance(value, (tuple, list)):
        return [_canonical_encode(v) for v in value]
    if isinstance(value, (set, frozenset)):
        encoded = [_canonical_encode(v) for v in value]
        return sorted(encoded, key=lambda item: json.dumps(item, sort_keys=True, separators=(",", ":")))
    if hasattr(value, "to_dict") and callable(value.to_dict):
        return _canonical_encode(value.to_dict())
    return str(value)


def _sha256_canonical(payload: Mapping[str, Any]) -> str:
    encoded = _canonical_encode(payload)
    canonical = json.dumps(encoded, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


# ---------------------------------------------------------------------------
# Structural Protocols (PayoffProtocol + Composable Behavioural Protocols)
# ---------------------------------------------------------------------------


@runtime_checkable
class PayoffProtocol(Protocol):
    """Core structural interface satisfied by every Commodex or user-defined payoff."""

    @property
    def payoff_id(self) -> str: ...

    def get_requirements(self) -> tuple[ObservationRequirement, ...]: ...

    def get_dependencies(self) -> tuple[Any, ...]: ...

    def evaluate(self, context: Any) -> Any: ...

    def validate(self) -> None: ...

    def fingerprint(self) -> str: ...


@runtime_checkable
class CompositePayoffProtocol(PayoffProtocol, Protocol):
    """Structural contract for payoffs composed from child payoffs."""

    def get_components(self) -> tuple[PayoffProtocol, ...]: ...


@runtime_checkable
class PathDependentPayoffProtocol(PayoffProtocol, Protocol):
    """Structural contract for payoffs whose outcome depends on a path of observations."""

    @property
    def requires_full_path(self) -> bool: ...


@runtime_checkable
class StateDependentPayoffProtocol(PayoffProtocol, Protocol):
    """Structural contract for payoffs whose outcome depends on carried contractual state."""

    def get_initial_state(self) -> Mapping[str, Any]: ...


@runtime_checkable
class ConditionalPayoffProtocol(PayoffProtocol, Protocol):
    """Structural contract for payoffs gated by an explicit contractual condition."""

    @property
    def condition_reference(self) -> str: ...


@runtime_checkable
class MultiAssetPayoffProtocol(PayoffProtocol, Protocol):
    """Structural contract for payoffs referencing multiple distinct underlyings/observables."""

    def get_underlying_references(self) -> tuple[str, ...]: ...


# ---------------------------------------------------------------------------
# BasePayoff Abstract Base Class
# ---------------------------------------------------------------------------


@dataclass(frozen=True, kw_only=True)
class BasePayoff(ABC):
    """Immutable abstract base class representing any contractual mathematical outcome.

    Subclasses declare contractual parameters as frozen dataclass fields,
    declare applicable :class:`PayoffCapability` flags via ``CAPABILITIES``
    (or instance ``capabilities``), and implement :meth:`evaluate`.
    """

    CAPABILITIES: ClassVar[frozenset[PayoffCapability]] = frozenset()

    payoff_id: str
    version: str = "1.0"
    description: str | None = None
    capabilities: frozenset[PayoffCapability] = field(default_factory=frozenset)
    metadata: Mapping[str, Any] = field(default_factory=lambda: MappingProxyType({}))

    def __post_init__(self) -> None:
        object.__setattr__(self, "payoff_id", _text(self.payoff_id, "payoff_id"))
        object.__setattr__(self, "version", _text(self.version, "version"))
        object.__setattr__(self, "description", _opt_text(self.description, "description"))

        merged_caps: set[PayoffCapability] = set(type(self).CAPABILITIES)
        for cls in type(self).__mro__:
            req_cap = getattr(cls, "REQUIRED_CAPABILITY", None)
            if isinstance(req_cap, PayoffCapability):
                merged_caps.add(req_cap)
        for cap in self.capabilities:
            merged_caps.add(cap if isinstance(cap, PayoffCapability) else PayoffCapability(str(cap)))
        object.__setattr__(self, "capabilities", frozenset(merged_caps))
        object.__setattr__(self, "metadata", _freeze_mapping(self.metadata, "metadata"))

        # Guard against valuation/risk runtime fields accidentally declared on subclasses.
        for f in fields(self):
            if f.name.lower() in FORBIDDEN_PAYOFF_ATTRIBUTES:
                raise ValueError(
                    f"Payoff class {type(self).__name__!r} declares forbidden valuation/risk field {f.name!r}"
                )

    def declared_capabilities(self) -> frozenset[PayoffCapability]:
        """Return the immutable set of capabilities declared by this payoff."""
        return self.capabilities

    def has_capability(self, capability: PayoffCapability | str) -> bool:
        """Return True if this payoff declares ``capability``."""
        cap = capability if isinstance(capability, PayoffCapability) else PayoffCapability(str(capability))
        return cap in self.capabilities

    def get_requirements(self) -> tuple[ObservationRequirement, ...]:
        """Return contractual observation requirements needed to evaluate this payoff."""
        return ()

    def get_dependencies(self) -> tuple[Any, ...]:
        """Return explicit payoff/observable/convention dependencies of this payoff."""
        return ()

    @abstractmethod
    def evaluate(self, context: Any) -> Any:
        """Deterministically evaluate the contractual payoff for ``context``."""

    def validate(self) -> None:
        """Validate contractual invariants and capability coherence; raises ``ValueError`` on violation."""
        if (
            PayoffCapability.LINEAR in self.capabilities
            and PayoffCapability.NON_LINEAR in self.capabilities
        ):
            raise ValueError(
                f"Payoff {self.payoff_id!r} cannot declare both LINEAR and NON_LINEAR capabilities"
            )
        if not self.payoff_id.strip():
            raise ValueError("payoff_id must be a non-empty string")
        if not self.version.strip():
            raise ValueError("version must be a non-empty string")

    def to_canonical_dict(self) -> dict[str, Any]:
        """Build a canonical dictionary of all contractual terms for deterministic fingerprinting."""
        term_fields: dict[str, Any] = {}
        for f in fields(self):
            if f.name in ("metadata", "capabilities"):
                continue
            val = getattr(self, f.name)
            if callable(val) and not isinstance(val, BasePayoff):
                continue
            term_fields[f.name] = val
        return {
            "schema_version": PAYOFF_SCHEMA_VERSION,
            "payoff_class": f"{type(self).__module__}.{type(self).__qualname__}",
            "capabilities": sorted(c.value for c in self.capabilities),
            "terms": term_fields,
        }

    def fingerprint(self) -> str:
        """Return a deterministic SHA-256 hex digest of this payoff's contractual definition."""
        return _sha256_canonical(self.to_canonical_dict())


# ---------------------------------------------------------------------------
# Composable Capability-Backed Payoff Abstractions (Section 15 markers)
# ---------------------------------------------------------------------------


class _CapabilityPayoffMeta(ABCMeta):
    """Metaclass allowing ``isinstance(obj, LinearPayoff)`` via capability markers without inheritance."""

    REQUIRED_CAPABILITY: PayoffCapability

    def __instancecheck__(cls, instance: object) -> bool:
        if super().__instancecheck__(instance):
            return True
        if not isinstance(instance, PayoffProtocol):
            return False
        # Only capability marker classes defining REQUIRED_CAPABILITY directly match structurally
        req = cls.__dict__.get("REQUIRED_CAPABILITY", None)
        if req is None:
            return False
        return req in get_payoff_capabilities(instance)


class _CapabilityMarker(BasePayoff, metaclass=_CapabilityPayoffMeta):
    """Base for capability-backed payoff abstractions (usable as mixin OR runtime isinstance check)."""

    REQUIRED_CAPABILITY: ClassVar[PayoffCapability]


class ScalarPayoff(_CapabilityMarker):
    """Payoff producing a single scalar monetary or numerical outcome."""

    REQUIRED_CAPABILITY: ClassVar[PayoffCapability] = PayoffCapability.SCALAR


class LinearPayoff(_CapabilityMarker):
    """Payoff linear in its underlying contractual reference(s) (e.g. forward, future, swap)."""

    REQUIRED_CAPABILITY: ClassVar[PayoffCapability] = PayoffCapability.LINEAR


class NonLinearPayoff(_CapabilityMarker):
    """Payoff with convex, concave, capped, floored, or optional non-linear structure."""

    REQUIRED_CAPABILITY: ClassVar[PayoffCapability] = PayoffCapability.NON_LINEAR


class TerminalPayoff(_CapabilityMarker):
    """Payoff determined at a single terminal observation or maturity event."""

    REQUIRED_CAPABILITY: ClassVar[PayoffCapability] = PayoffCapability.TERMINAL


class PeriodicPayoff(_CapabilityMarker):
    """Payoff evaluated across recurring contractual periods (e.g. swap legs, coupons, schedules)."""

    REQUIRED_CAPABILITY: ClassVar[PayoffCapability] = PayoffCapability.PERIODIC


class PathDependentPayoff(_CapabilityMarker):
    """Payoff depending on an ordered history/path of observations (e.g. Asian, barrier, lookback)."""

    REQUIRED_CAPABILITY: ClassVar[PayoffCapability] = PayoffCapability.PATH_DEPENDENT


class StateDependentPayoff(_CapabilityMarker):
    """Payoff depending on carried operational or contractual state (e.g. swing, storage inventory)."""

    REQUIRED_CAPABILITY: ClassVar[PayoffCapability] = PayoffCapability.STATE_DEPENDENT


class ConditionalPayoff(_CapabilityMarker):
    """Payoff gated by one or more explicit contractual conditions or triggers."""

    REQUIRED_CAPABILITY: ClassVar[PayoffCapability] = PayoffCapability.CONDITIONAL


class ContingentPayoff(_CapabilityMarker):
    """Payoff whose obligation arises only upon a contingent contractual event (e.g. exercise, barrier)."""

    REQUIRED_CAPABILITY: ClassVar[PayoffCapability] = PayoffCapability.CONTINGENT


class CompositePayoff(_CapabilityMarker):
    """Payoff assembled from multiple child payoffs (e.g. collar, straddle, structured note)."""

    REQUIRED_CAPABILITY: ClassVar[PayoffCapability] = PayoffCapability.COMPOSITE


class MultiAssetPayoff(_CapabilityMarker):
    """Payoff referencing multiple commodities, hubs, grades, or cross-currency underlyings."""

    REQUIRED_CAPABILITY: ClassVar[PayoffCapability] = PayoffCapability.MULTI_ASSET


class PhysicalPayoff(_CapabilityMarker):
    """Payoff producing physical commodity delivery obligations or quality/quantity adjustments."""

    REQUIRED_CAPABILITY: ClassVar[PayoffCapability] = PayoffCapability.PHYSICAL


class QuantityPayoff(_CapabilityMarker):
    """Payoff determining a contractual quantity (e.g. swing take, nominated volume, metered flow)."""

    REQUIRED_CAPABILITY: ClassVar[PayoffCapability] = PayoffCapability.QUANTITY


class EntitlementPayoff(_CapabilityMarker):
    """Payoff producing transferable entitlement obligations (e.g. carbon allowances, RECs, warrants)."""

    REQUIRED_CAPABILITY: ClassVar[PayoffCapability] = PayoffCapability.ENTITLEMENT


# ---------------------------------------------------------------------------
# CustomPayoff — Concrete User-Extensible Deterministic Payoff
# ---------------------------------------------------------------------------


@dataclass(frozen=True, kw_only=True)
class CustomPayoff(BasePayoff):
    """User-defined deterministic payoff wrapping an externally supplied pure evaluator callable."""

    CAPABILITIES: ClassVar[frozenset[PayoffCapability]] = frozenset({PayoffCapability.CUSTOM})

    implementation_id: str
    evaluator: Callable[[Any], Any] = field(repr=False)
    requirements: tuple[ObservationRequirement, ...] = ()
    dependencies: tuple[Any, ...] = ()
    parameters: Mapping[str, Any] = field(default_factory=lambda: MappingProxyType({}))

    def __post_init__(self) -> None:
        super().__post_init__()
        object.__setattr__(self, "implementation_id", _text(self.implementation_id, "implementation_id"))
        if not callable(self.evaluator):
            raise TypeError("evaluator must be callable")
        reqs = tuple(self.requirements)
        for r in reqs:
            if not isinstance(r, ObservationRequirement):
                raise TypeError("All requirements must be ObservationRequirement instances")
        object.__setattr__(self, "requirements", reqs)
        object.__setattr__(self, "dependencies", tuple(self.dependencies))
        object.__setattr__(self, "parameters", _freeze_mapping(self.parameters, "parameters"))

    def get_requirements(self) -> tuple[ObservationRequirement, ...]:
        return self.requirements

    def get_dependencies(self) -> tuple[Any, ...]:
        return self.dependencies

    def evaluate(self, context: Any) -> Any:
        return self.evaluator(context)

    def validate(self) -> None:
        super().validate()
        if not callable(self.evaluator):
            raise ValueError("CustomPayoff.evaluator must be callable")


# ---------------------------------------------------------------------------
# Capability & Determinism Helpers
# ---------------------------------------------------------------------------


def get_payoff_capabilities(payoff: object) -> frozenset[PayoffCapability]:
    """Extract declared :class:`PayoffCapability` flags from any :class:`BasePayoff` or custom payoff."""
    if isinstance(payoff, BasePayoff):
        return payoff.declared_capabilities()
    raw = getattr(payoff, "capabilities", None)
    if raw is None and hasattr(payoff, "declared_capabilities") and callable(payoff.declared_capabilities):
        raw = payoff.declared_capabilities()
    if raw is None:
        return frozenset()
    if isinstance(raw, Iterable) and not isinstance(raw, (str, bytes)):
        return frozenset(c if isinstance(c, PayoffCapability) else PayoffCapability(str(c)) for c in raw)
    return frozenset()


def has_payoff_capability(payoff: object, capability: PayoffCapability | str) -> bool:
    """Return True if ``payoff`` declares ``capability``."""
    cap = capability if isinstance(capability, PayoffCapability) else PayoffCapability(str(capability))
    return cap in get_payoff_capabilities(payoff)


def validate_payoff_protocol(obj: object) -> None:
    """Validate at runtime that ``obj`` structurally conforms to :class:`PayoffProtocol`."""
    if not isinstance(obj, PayoffProtocol):
        raise TypeError(f"{type(obj).__name__!r} does not structurally satisfy PayoffProtocol")
    pid = obj.payoff_id
    if not isinstance(pid, str) or not pid.strip():
        raise TypeError("PayoffProtocol.payoff_id must be a non-empty string")
    fp = obj.fingerprint()
    if not isinstance(fp, str) or not fp.strip():
        raise TypeError("PayoffProtocol.fingerprint() must return a non-empty string")


def verify_deterministic_evaluation(
    payoff: PayoffProtocol,
    context: Any,
    *,
    runs: int = 2,
) -> bool:
    """Verify that evaluating ``payoff`` on identical ``context`` yields identical results and fingerprints."""
    validate_payoff_protocol(payoff)
    if isinstance(runs, bool) or not isinstance(runs, int) or runs < 2:
        raise ValueError("runs must be an integer >= 2")
    fp0 = payoff.fingerprint()
    res0 = payoff.evaluate(context)
    for _ in range(runs - 1):
        if payoff.fingerprint() != fp0:
            return False
        if payoff.evaluate(context) != res0:
            return False
    return True
