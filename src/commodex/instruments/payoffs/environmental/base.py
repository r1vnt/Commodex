"""Shared immutable base and strict non-fungibility primitives for environmental payoffs (Section 25).

Never assumes different environmental certificates, allowances, or credits are legally or
economically fungible merely because they share a mass (tCO2e) or energy (MWh) dimension.
Regulatory penalties and eligibility decisions must always be externally supplied.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from decimal import Decimal
from enum import StrEnum
from typing import Any, ClassVar

from ...observables.environmental.types import CertificateKind
from ...specifications.identifiers import _text
from ..base import NonLinearPayoff, PayoffCapability
from ..linear.base import RoundingConfig, _normalize_ccy, validate_contract_multiplier
from ..vanilla.base import OptionPositionSide

__all__ = (
    "EnvironmentalSettlementMode",
    "EnvironmentalUnitIdentity",
    "ensure_environmental_fungibility",
    "resolve_environmental_object",
    "BaseEnvironmentalPayoff",
)


class EnvironmentalSettlementMode(StrEnum):
    """Contractual discharge mechanism for environmental payoffs."""

    CASH = "cash"  # Pure monetary settlement
    ENTITLEMENT_TRANSFER = "entitlement_transfer"  # Registry transfer of allowances/certificates
    COMPOSITE = "composite"  # Registry entitlement transfer + monetary payment (DVP)
    RETIREMENT = "retirement"  # Cancellation / retirement on behalf of beneficiary


@dataclass(frozen=True, slots=True, kw_only=True)
class EnvironmentalUnitIdentity:
    """Legal and registry identity of an environmental allowance, credit, or certificate.

    Two instruments sharing ``unit='tCO2e'`` or ``unit='MWh'`` are NOT fungible unless their
    scheme, registry, unit class, certificate kind, and (when constrained) vintage match.
    """

    scheme_id: str  # e.g. "EU_ETS", "UK_ETS", "VERRA_VCS", "AIB_EECS_GO", "US_RFS", "CA_LCFS"
    registry_id: str  # e.g. "UNION_REGISTRY", "UK_REGISTRY", "VERRA_REGISTRY", "EPA_EMTS"
    unit_class: str  # e.g. "EUA", "UKA", "VCU", "GO_WIND", "RIN_D4", "REGO"
    unit: str = "tCO2e"
    vintage: int | None = None
    certificate_kind: CertificateKind | None = None

    def __post_init__(self) -> None:
        object.__setattr__(self, "scheme_id", _text(self.scheme_id, "scheme_id"))
        object.__setattr__(self, "registry_id", _text(self.registry_id, "registry_id"))
        object.__setattr__(self, "unit_class", _text(self.unit_class, "unit_class"))
        object.__setattr__(self, "unit", _text(self.unit, "unit"))
        if self.vintage is not None:
            if isinstance(self.vintage, bool) or not isinstance(self.vintage, int) or self.vintage < 1990 or self.vintage > 2200:
                raise ValueError(f"vintage must be an integer year in [1990, 2200] (got {self.vintage!r})")
        if self.certificate_kind is not None:
            ck = (
                self.certificate_kind
                if isinstance(self.certificate_kind, CertificateKind)
                else CertificateKind(str(self.certificate_kind))
            )
            object.__setattr__(self, "certificate_kind", ck)

    @property
    def canonical_label(self) -> str:
        v = f":{self.vintage}" if self.vintage is not None else ""
        return f"{self.scheme_id}/{self.registry_id}/{self.unit_class}{v}"


def ensure_environmental_fungibility(
    expected: EnvironmentalUnitIdentity,
    candidate: EnvironmentalUnitIdentity,
    *,
    require_same_vintage: bool = False,
) -> None:
    """Assert legal and registry fungibility; raises ValueError if schemes/registries/classes differ."""
    if not isinstance(expected, EnvironmentalUnitIdentity) or not isinstance(candidate, EnvironmentalUnitIdentity):
        raise TypeError("Both expected and candidate must be EnvironmentalUnitIdentity instances")
    mismatches: list[str] = []
    if expected.scheme_id != candidate.scheme_id:
        mismatches.append(f"scheme_id ({expected.scheme_id!r} != {candidate.scheme_id!r})")
    if expected.registry_id != candidate.registry_id:
        mismatches.append(f"registry_id ({expected.registry_id!r} != {candidate.registry_id!r})")
    if expected.unit_class != candidate.unit_class:
        mismatches.append(f"unit_class ({expected.unit_class!r} != {candidate.unit_class!r})")
    if expected.certificate_kind != candidate.certificate_kind:
        mismatches.append(f"certificate_kind ({expected.certificate_kind!r} != {candidate.certificate_kind!r})")
    if expected.unit != candidate.unit:
        mismatches.append(f"unit ({expected.unit!r} != {candidate.unit!r})")
    if require_same_vintage and expected.vintage != candidate.vintage:
        mismatches.append(f"vintage ({expected.vintage!r} != {candidate.vintage!r})")
    if mismatches:
        raise ValueError(
            "Non-fungible environmental units cannot be treated as interchangeable despite shared dimensions: "
            + ", ".join(mismatches)
        )


def resolve_environmental_object(context: Any, key: str) -> tuple[Any, bool]:
    """Retrieve a structured environmental observation, identity, or status object from context."""
    if context is None:
        return None, False
    if isinstance(context, Mapping):
        if key in context and context[key] is not None:
            return context[key], True
        return None, False
    if hasattr(context, "get_observation_value"):
        val, ok, _ = context.get_observation_value(key)
        if ok and val is not None:
            return val, True
    params = getattr(context, "contractual_parameters", None)
    if params is not None:
        val = params.get(key)
        if val is not None:
            return val, True
    return None, False


@dataclass(frozen=True, kw_only=True)
class BaseEnvironmentalPayoff(NonLinearPayoff):
    """Common immutable base for environmental, carbon, compliance, and certificate payoffs (Section 25)."""

    CAPABILITIES: ClassVar[frozenset[PayoffCapability]] = frozenset(
        {PayoffCapability.ENTITLEMENT, PayoffCapability.SCALAR}
    )

    currency: str
    entitlement_identity: EnvironmentalUnitIdentity | None = None
    contract_multiplier: Decimal = Decimal("1")
    position_side: OptionPositionSide = OptionPositionSide.HOLDER
    rounding: RoundingConfig | None = None

    def __post_init__(self) -> None:
        super().__post_init__()
        object.__setattr__(self, "currency", _normalize_ccy(self.currency, "currency"))
        if self.entitlement_identity is not None and not isinstance(
            self.entitlement_identity, EnvironmentalUnitIdentity
        ):
            raise TypeError("entitlement_identity must be an EnvironmentalUnitIdentity or None")
        object.__setattr__(self, "contract_multiplier", validate_contract_multiplier(self.contract_multiplier))
        ps = (
            self.position_side
            if isinstance(self.position_side, OptionPositionSide)
            else OptionPositionSide(str(self.position_side))
        )
        object.__setattr__(self, "position_side", ps)
