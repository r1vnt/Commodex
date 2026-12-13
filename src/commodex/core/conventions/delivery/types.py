"""Core delivery convention types uniting delivery responsibilities and Calendar windows."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import date, datetime
from typing import cast

from ...calendar.provenance import freeze_audit_value
from ...calendar.types import DateRange, DeliveryPeriod, TimeInterval, UTCTimestamp
from ..types import (
    ConventionContext,
    ConventionId,
    ConventionMetadata,
    ConventionReference,
    ConventionVersion,
    EffectivePeriod,
)
from .documentation import DeliveryDocumentationConvention
from .imbalance import ImbalanceConvention
from .incoterms import BilateralDeliveryTerms, IncotermConvention
from .location import DeliveryLocation
from .mechanisms import DeliveryMechanismConvention
from .nominations import DeliveryNominationConvention
from .partial_delivery import PartialDeliveryConvention
from .risk_transfer import RiskTransferConvention
from .substitution import SubstitutionConvention
from .title_transfer import TitleTransferConvention
from .tolerances import DeliveryToleranceConvention

__all__ = [
    "DeliveryContext",
    "DeliveryConvention",
    "DeliveryReference",
    "DeliveryWindowReference",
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


def _freeze(data: Mapping[str, object]) -> Mapping[str, object]:
    if not isinstance(data, Mapping):
        raise TypeError("Expected a mapping")
    return cast(Mapping[str, object], freeze_audit_value(data))


@dataclass(frozen=True, slots=True)
class DeliveryReference:
    """Explicit identifier and optional version for a delivery convention."""

    convention_id: ConventionId | str
    version: ConventionVersion | str | None = None

    def __post_init__(self) -> None:
        object.__setattr__(self, "convention_id", ConventionId(self.convention_id))
        if self.version is not None:
            object.__setattr__(self, "version", ConventionVersion(self.version))

    def to_convention_reference(self) -> ConventionReference:
        return ConventionReference(self.convention_id, self.version)


@dataclass(frozen=True, slots=True)
class DeliveryWindowReference:
    """Reference to a Calendar-generated delivery period or calendar schedule identifier."""

    calendar_id: str | None = None
    period: DeliveryPeriod | DateRange | TimeInterval | None = None
    profile_id: str | None = None
    tenor_label: str | None = None
    description: str = ""

    def __post_init__(self) -> None:
        cal = _opt_text(self.calendar_id, "calendar_id")
        prof = _opt_text(self.profile_id, "profile_id")
        tenor = _opt_text(self.tenor_label, "tenor_label")
        if self.period is not None and not isinstance(
            self.period, (DeliveryPeriod, DateRange, TimeInterval)
        ):
            raise TypeError("period must be a DeliveryPeriod, DateRange, or TimeInterval")
        if cal is None and self.period is None and prof is None:
            raise ValueError(
                "DeliveryWindowReference requires at least one of calendar_id, period, or profile_id"
            )
        object.__setattr__(self, "calendar_id", cal)
        object.__setattr__(self, "profile_id", prof)
        object.__setattr__(self, "tenor_label", tenor)
        if not isinstance(self.description, str):
            raise TypeError("description must be a string")


@dataclass(frozen=True, slots=True)
class DeliveryContext:
    """Contextual inputs for evaluating or validating a delivery convention."""

    contract_id: str | None = None
    commodity_id: str | None = None
    delivery_date: date | None = None
    delivery_period: DeliveryPeriod | DateRange | None = None
    location_id: str | None = None
    calendar_id: str | None = None
    as_of: datetime | None = None
    convention_context: ConventionContext | None = None
    parameters: Mapping[str, object] = field(default_factory=dict)

    def __post_init__(self) -> None:
        for attr in ("contract_id", "commodity_id", "location_id", "calendar_id"):
            object.__setattr__(self, attr, _opt_text(getattr(self, attr), attr))
        if self.delivery_date is not None:
            _exact_date(self.delivery_date, "delivery_date")
        if self.delivery_period is not None and not isinstance(
            self.delivery_period, (DeliveryPeriod, DateRange)
        ):
            raise TypeError("delivery_period must be a DeliveryPeriod or DateRange")
        if self.as_of is not None:
            object.__setattr__(self, "as_of", UTCTimestamp(self.as_of).value)
        if self.convention_context is not None and not isinstance(
            self.convention_context, ConventionContext
        ):
            raise TypeError("convention_context must be a ConventionContext")
        object.__setattr__(self, "parameters", _freeze(self.parameters))


@dataclass(frozen=True, slots=True)
class DeliveryConvention:
    """Comprehensive contractual physical delivery convention.

    Complements :mod:`commodex.core.calendar.physical` by specifying all 11
    contractual delivery responsibilities alongside either an
    :class:`IncotermConvention` or commodity-specific :class:`BilateralDeliveryTerms`.
    Title transfer is never inferred from an Incoterm.
    """

    convention_id: ConventionId | str
    version: ConventionVersion | str
    mechanism: DeliveryMechanismConvention
    location: DeliveryLocation
    delivery_window: DeliveryWindowReference | None = None
    incoterm: IncotermConvention | None = None
    bilateral_terms: BilateralDeliveryTerms | None = None
    title_transfer: TitleTransferConvention | None = None
    risk_transfer: RiskTransferConvention | None = None
    nomination: DeliveryNominationConvention | None = None
    documentation: DeliveryDocumentationConvention | None = None
    tolerance: DeliveryToleranceConvention | None = None
    partial_delivery: PartialDeliveryConvention | None = None
    imbalance: ImbalanceConvention | None = None
    substitution: SubstitutionConvention | None = None
    effective_period: EffectivePeriod = EffectivePeriod()
    metadata: ConventionMetadata = ConventionMetadata()
    parameters: Mapping[str, object] = field(default_factory=dict)

    def __post_init__(self) -> None:
        object.__setattr__(self, "convention_id", ConventionId(self.convention_id))
        object.__setattr__(self, "version", ConventionVersion(self.version))
        if not isinstance(self.mechanism, DeliveryMechanismConvention):
            raise TypeError("mechanism must be a DeliveryMechanismConvention")
        if not isinstance(self.location, DeliveryLocation):
            raise TypeError("location must be a DeliveryLocation")

        optional_checks = (
            ("delivery_window", DeliveryWindowReference),
            ("incoterm", IncotermConvention),
            ("bilateral_terms", BilateralDeliveryTerms),
            ("title_transfer", TitleTransferConvention),
            ("risk_transfer", RiskTransferConvention),
            ("nomination", DeliveryNominationConvention),
            ("documentation", DeliveryDocumentationConvention),
            ("tolerance", DeliveryToleranceConvention),
            ("partial_delivery", PartialDeliveryConvention),
            ("imbalance", ImbalanceConvention),
            ("substitution", SubstitutionConvention),
        )
        for attr, expected_cls in optional_checks:
            val = getattr(self, attr)
            if val is not None and not isinstance(val, expected_cls):
                raise TypeError(f"{attr} must be a {expected_cls.__name__}")

        if self.incoterm is not None and self.bilateral_terms is not None:
            raise ValueError(
                "Specify either incoterm or bilateral_terms on DeliveryConvention, not both"
            )
        if not isinstance(self.effective_period, EffectivePeriod):
            raise TypeError("effective_period must be an EffectivePeriod")
        if not isinstance(self.metadata, ConventionMetadata):
            raise TypeError("metadata must be ConventionMetadata")
        object.__setattr__(self, "parameters", _freeze(self.parameters))

    @property
    def reference(self) -> DeliveryReference:
        return DeliveryReference(self.convention_id, self.version)

    @property
    def has_explicit_title_transfer(self) -> bool:
        """Return ``True`` only when contractual title transfer is explicitly defined."""
        return self.title_transfer is not None
