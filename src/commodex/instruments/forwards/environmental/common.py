"""Shared terms for environmental forwards.

An environmental forward delivers registry units (allowances, offset
credits, certificates) rather than a physical good. Every family wraps one
generic forward contract through :class:`EnvironmentalForward`, which holds
the contractual features of section 18.2:

* programme and registry identifiers, the permitted vintage range, eligible
  originating projects, methodology restrictions, accepted verification
  statuses and compliance periods -- :class:`EligibilityCriteria`;
* the delivery source -- :class:`ForwardSource`: units already issued,
  future issuance, production-linked or conditional (section 18.3);
* the expected issuance period, the future transfer period and the minimum
  issued quantity;
* what happens on partial issuance (:class:`PartialIssuanceRule`), the
  replacement period for invalidated units, contractual compensation
  (:class:`CompensationTerms`) and retirement or surrender instructions
  (:class:`RetirementInstruction`).

A :class:`CertificateBatch` describes a block of units as reported by the
registry or an external verification system. Nothing here infers scheme
rules or assumes that an expected issuance has happened: issuance, transfer,
invalidation and retirement are supplied records, tracked in
:mod:`.future_issuance`.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal
from enum import StrEnum
from types import MappingProxyType

from ...cashflows.money import Money, _exact_decimal
from ...observables.environmental.types import VerificationStatus
from ...specifications.identifiers import _text
from ..commodity import CommodityForward, fraction, references
from ..exceptions import ForwardValidationError, MissingForwardInputError
from ..quantities.fixed import QuantityAmount, contracted_total

__all__ = [
    "CertificateBatch",
    "CompensationMethod",
    "CompensationTerms",
    "EligibilityCriteria",
    "EnvironmentalForward",
    "ForwardSource",
    "MinimumIssuanceOutcome",
    "PartialIssuanceRule",
    "RetirementInstruction",
    "RetirementKind",
    "VerificationStatus",
    "VintageRange",
]


class ForwardSource(StrEnum):
    """Where the delivered units come from (section 18.3)."""

    EXISTING_UNITS = "existing_units"
    FUTURE_ISSUANCE = "future_issuance"
    PRODUCTION_LINKED = "production_linked"
    CONDITIONAL = "conditional"


class PartialIssuanceRule(StrEnum):
    """If confirmed issuance falls short of the commitment by the end of the issuance period.

    ``DELIVER_ISSUED`` reduces the obligation to the confirmed issuance;
    ``REPLACE`` keeps the full obligation, so the seller must source
    replacement units elsewhere.
    """

    DELIVER_ISSUED = "deliver_issued"
    REPLACE = "replace"


class MinimumIssuanceOutcome(StrEnum):
    """If confirmed issuance is below the minimum issued quantity when the issuance period ends.

    ``RELEASE`` ends the delivery obligation without compensation (a
    condition of the contract was not met); ``SELLER_DEFAULT`` ends it and
    makes the whole undelivered commitment compensable.
    """

    RELEASE = "release"
    SELLER_DEFAULT = "seller_default"


class RetirementKind(StrEnum):
    RETIREMENT = "retirement"
    SURRENDER = "surrender"
    CANCELLATION = "cancellation"


class CompensationMethod(StrEnum):
    FIXED_PER_UNIT = "fixed_per_unit"
    REPLACEMENT_COST = "replacement_cost"
    EXTERNALLY_DETERMINED = "externally_determined"


def _opt_text(value, name):
    return None if value is None else _text(value, name)


def _date_or_none(value, name):
    if value is not None and not isinstance(value, date):
        raise ForwardValidationError(f"{name} must be a date")
    return value


@dataclass(frozen=True, slots=True)
class VintageRange:
    """Permitted vintage years, inclusive."""

    first: int
    last: int

    def __post_init__(self):
        for value in (self.first, self.last):
            if type(value) is not int or not 1900 <= value <= 9999:
                raise ForwardValidationError("Vintages are calendar years")
        if self.first > self.last:
            raise ForwardValidationError("The first vintage cannot be after the last")

    def __contains__(self, vintage) -> bool:
        return self.first <= vintage <= self.last


@dataclass(frozen=True, slots=True, kw_only=True)
class CertificateBatch:
    """A block of registry units as reported externally.

    ``issued_on`` is None until issuance is confirmed. ``attributes`` holds
    family-specific facts (technology, credit category, feedstock...) as
    supplied; ``produced_from`` and ``produced_to`` give the production or
    generation period the units represent.
    """

    batch_id: str
    programme_id: str
    registry_id: str
    quantity: QuantityAmount
    vintage: int
    project_id: str | None = None
    methodology: str | None = None
    verification: VerificationStatus | None = None
    compliance_period: str | None = None
    serial_range: str | None = None
    issued_on: date | None = None
    produced_from: date | None = None
    produced_to: date | None = None
    attributes: Mapping[str, str] = field(default_factory=dict)

    def __post_init__(self):
        for name in ("batch_id", "programme_id", "registry_id"):
            object.__setattr__(self, name, _text(getattr(self, name), name))
        if not isinstance(self.quantity, QuantityAmount) or self.quantity.magnitude <= 0:
            raise ForwardValidationError("A certificate batch needs a positive quantity")
        if type(self.vintage) is not int or not 1900 <= self.vintage <= 9999:
            raise ForwardValidationError("A vintage is a calendar year")
        for name in ("project_id", "methodology", "compliance_period", "serial_range"):
            object.__setattr__(self, name, _opt_text(getattr(self, name), name))
        if self.verification is not None:
            object.__setattr__(self, "verification", VerificationStatus(self.verification))
        for name in ("issued_on", "produced_from", "produced_to"):
            _date_or_none(getattr(self, name), name)
        if self.produced_from and self.produced_to and self.produced_to < self.produced_from:
            raise ForwardValidationError("A production period cannot end before it starts")
        attributes = {_text(k, "attribute"): _text(v, k) for k, v in dict(self.attributes).items()}
        object.__setattr__(self, "attributes", MappingProxyType(attributes))


@dataclass(frozen=True, slots=True, kw_only=True)
class EligibilityCriteria:
    """What a delivered unit must satisfy. An empty collection means no restriction."""

    programme_id: str
    registry_id: str
    vintages: VintageRange | None = None
    projects: tuple[str, ...] = ()
    methodologies: tuple[str, ...] = ()
    excluded_methodologies: tuple[str, ...] = ()
    accepted_verification: tuple[VerificationStatus, ...] = (VerificationStatus.VERIFIED,)
    compliance_periods: tuple[str, ...] = ()

    def __post_init__(self):
        object.__setattr__(self, "programme_id", _text(self.programme_id, "programme_id"))
        object.__setattr__(self, "registry_id", _text(self.registry_id, "registry_id"))
        if self.vintages is not None and not isinstance(self.vintages, VintageRange):
            raise ForwardValidationError("Expected a vintage range")
        for name in ("projects", "methodologies", "excluded_methodologies", "compliance_periods"):
            object.__setattr__(self, name, references(getattr(self, name), name))
        if overlap := set(self.methodologies) & set(self.excluded_methodologies):
            raise ForwardValidationError(f"Methodologies both allowed and excluded: {sorted(overlap)}")
        object.__setattr__(self, "accepted_verification",
                           tuple(VerificationStatus(v) for v in self.accepted_verification))

    def problems(self, batch: CertificateBatch) -> tuple[str, ...]:
        if not isinstance(batch, CertificateBatch):
            raise ForwardValidationError("Expected a certificate batch")
        found = []
        if batch.programme_id != self.programme_id:
            found.append(f"programme {batch.programme_id} is not {self.programme_id}")
        if batch.registry_id != self.registry_id:
            found.append(f"registry {batch.registry_id} is not {self.registry_id}")
        if self.vintages is not None and batch.vintage not in self.vintages:
            found.append(f"vintage {batch.vintage} is outside {self.vintages.first}-{self.vintages.last}")
        if self.projects and batch.project_id not in self.projects:
            found.append(f"project {batch.project_id} is not an eligible originating project")
        if self.methodologies and batch.methodology not in self.methodologies:
            found.append(f"methodology {batch.methodology} is not permitted")
        if batch.methodology in self.excluded_methodologies:
            found.append(f"methodology {batch.methodology} is excluded")
        if self.accepted_verification and batch.verification not in self.accepted_verification:
            status = batch.verification.value if batch.verification else "missing"
            found.append(f"verification {status} is not accepted")
        if self.compliance_periods and batch.compliance_period not in self.compliance_periods:
            found.append(f"compliance period {batch.compliance_period} is not eligible")
        return tuple(found)


@dataclass(frozen=True, slots=True, kw_only=True)
class CompensationTerms:
    """Compensation owed for undelivered units.

    ``FIXED_PER_UNIT`` uses ``per_unit``; ``REPLACEMENT_COST`` needs a
    supplied replacement price and adds ``per_unit`` (if any) as a premium;
    ``EXTERNALLY_DETERMINED`` produces no amount here.
    """

    method: CompensationMethod
    reference: str
    per_unit: Decimal | None = None

    def __post_init__(self):
        object.__setattr__(self, "method", CompensationMethod(self.method))
        object.__setattr__(self, "reference", _text(self.reference, "compensation reference"))
        if self.per_unit is not None:
            value = _exact_decimal(self.per_unit, "compensation per unit")
            if value < 0:
                raise ForwardValidationError("Compensation per unit cannot be negative")
            object.__setattr__(self, "per_unit", value)
        if self.method is CompensationMethod.FIXED_PER_UNIT and self.per_unit is None:
            raise ForwardValidationError("Fixed compensation needs an amount per unit")

    def amount(self, shortfall: QuantityAmount, *, currency: str, replacement_price=None) -> Money | None:
        if self.method is CompensationMethod.EXTERNALLY_DETERMINED:
            return None
        rate = self.per_unit or Decimal(0)
        if self.method is CompensationMethod.REPLACEMENT_COST:
            if replacement_price is None:
                raise MissingForwardInputError("Supply the replacement price")
            rate += _exact_decimal(replacement_price, "replacement price")
        return Money(amount=shortfall.magnitude * rate, currency=currency)


@dataclass(frozen=True, slots=True, kw_only=True)
class RetirementInstruction:
    """Units must be retired, surrendered or cancelled on someone's behalf by ``deadline``."""

    kind: RetirementKind
    deadline: date | None = None
    beneficiary: str | None = None
    purpose: str | None = None
    compliance_period: str | None = None

    def __post_init__(self):
        object.__setattr__(self, "kind", RetirementKind(self.kind))
        _date_or_none(self.deadline, "deadline")
        for name in ("beneficiary", "purpose", "compliance_period"):
            object.__setattr__(self, name, _opt_text(getattr(self, name), name))
        if self.kind is RetirementKind.SURRENDER and self.compliance_period is None:
            raise ForwardValidationError("A surrender instruction needs a compliance period")


@dataclass(frozen=True, slots=True, kw_only=True)
class EnvironmentalForward(CommodityForward):
    """A forward on registry units, with the contractual features of section 18.2.

    The transfer period defaults to the contract's delivery period. A future
    issuance or production-linked forward needs an expected issuance period;
    a conditional forward needs its conditions and a deadline.

    ``compensate_released`` makes units released by
    :attr:`PartialIssuanceRule.DELIVER_ISSUED` compensable as well as units
    the seller failed to deliver.
    """

    criteria: EligibilityCriteria
    source: ForwardSource = ForwardSource.EXISTING_UNITS
    transfer_start: date | None = None
    transfer_end: date | None = None
    expected_issuance_start: date | None = None
    expected_issuance_end: date | None = None
    minimum_issued: QuantityAmount | None = None
    below_minimum: MinimumIssuanceOutcome = MinimumIssuanceOutcome.RELEASE
    partial_issuance: PartialIssuanceRule = PartialIssuanceRule.DELIVER_ISSUED
    compensate_released: bool = False
    replacement_days: int | None = None
    compensation: CompensationTerms | None = None
    retirement: RetirementInstruction | None = None
    conditions: tuple[str, ...] = ()
    condition_deadline: date | None = None
    production_share: Decimal | None = None

    def __post_init__(self):
        CommodityForward.__post_init__(self)
        self.require_physical("Registry unit delivery")
        if not isinstance(self.criteria, EligibilityCriteria):
            raise ForwardValidationError("Expected eligibility criteria")
        object.__setattr__(self, "source", ForwardSource(self.source))
        object.__setattr__(self, "partial_issuance", PartialIssuanceRule(self.partial_issuance))
        object.__setattr__(self, "below_minimum", MinimumIssuanceOutcome(self.below_minimum))
        terms = self.instrument.delivery_terms
        start = self.transfer_start or terms.delivery_start
        end = self.transfer_end or terms.delivery_end
        if not isinstance(start, date) or not isinstance(end, date) or end < start:
            raise ForwardValidationError("A transfer period needs dates with end on or after start")
        object.__setattr__(self, "transfer_start", start)
        object.__setattr__(self, "transfer_end", end)
        issuance = (self.expected_issuance_start, self.expected_issuance_end)
        if any(d is not None and not isinstance(d, date) for d in issuance):
            raise ForwardValidationError("Expected issuance dates must be dates")
        if (issuance[0] is None) != (issuance[1] is None):
            raise ForwardValidationError("Give both ends of the expected issuance period")
        if issuance[0] is not None:
            if issuance[1] < issuance[0]:
                raise ForwardValidationError("The expected issuance period cannot end before it starts")
            if issuance[0] > end:
                raise ForwardValidationError("Issuance must be expected before the transfer period ends")
        needs_issuance = self.source in (ForwardSource.FUTURE_ISSUANCE, ForwardSource.PRODUCTION_LINKED)
        if needs_issuance and issuance[0] is None:
            raise ForwardValidationError(f"A {self.source.value} forward needs an expected issuance period")
        committed = self.committed
        if self.minimum_issued is not None:
            if not needs_issuance:
                raise ForwardValidationError("A minimum issued quantity applies to future issuance")
            if not isinstance(self.minimum_issued, QuantityAmount) or self.minimum_issued.magnitude <= 0:
                raise ForwardValidationError("The minimum issued quantity must be positive")
            if self.minimum_issued.to(committed.unit).exact > committed.exact:
                raise ForwardValidationError("The minimum issued quantity cannot exceed the commitment")
        if self.replacement_days is not None and (type(self.replacement_days) is not int or self.replacement_days < 0):
            raise ForwardValidationError("replacement_days must be a non-negative whole number")
        for name, kind in (("compensation", CompensationTerms), ("retirement", RetirementInstruction)):
            if getattr(self, name) is not None and not isinstance(getattr(self, name), kind):
                raise ForwardValidationError(f"Expected {kind.__name__}")
        object.__setattr__(self, "conditions", references(self.conditions, "condition"))
        _date_or_none(self.condition_deadline, "condition_deadline")
        if self.source is ForwardSource.CONDITIONAL:
            if not self.conditions or self.condition_deadline is None:
                raise ForwardValidationError("A conditional forward needs its conditions and a deadline")
        elif self.conditions:
            raise ForwardValidationError("Conditions apply only to a conditional forward")
        if self.source is ForwardSource.PRODUCTION_LINKED:
            if self.production_share is None:
                raise ForwardValidationError("A production-linked forward needs the share of eligible production")
            share = fraction(self.production_share, "production share")
            if share == 0:
                raise ForwardValidationError("The production share must be positive")
            object.__setattr__(self, "production_share", share)
        elif self.production_share is not None:
            raise ForwardValidationError("A production share applies only to a production-linked forward")

    @property
    def committed(self) -> QuantityAmount:
        """The contractual commitment; never replaced by issued or delivered quantities."""
        return contracted_total(self.instrument)

    def extra_problems(self, batch: CertificateBatch) -> list[str]:
        """Family-specific checks; families override this."""
        return []

    def batch_problems(self, batch: CertificateBatch) -> tuple[str, ...]:
        found = list(self.criteria.problems(batch))
        if batch.quantity.unit != self.committed.unit:
            found.append(f"batch is in {batch.quantity.unit}, not {self.committed.unit}")
        found.extend(self.extra_problems(batch))
        return tuple(found)

    def eligible(self, batch: CertificateBatch) -> bool:
        return not self.batch_problems(batch)
