"""Core composite collateral convention types."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import date, datetime
from typing import cast

from ...calendar.provenance import freeze_audit_value
from ...calendar.types import UTCTimestamp
from ..enums import ConventionFamily
from ..types import (
    ConventionContext,
    ConventionId,
    ConventionMetadata,
    ConventionReference,
    ConventionVersion,
    EffectivePeriod,
)
from .eligibility import CollateralEligibilityConvention
from .enums import CollateralArrangementType
from .haircuts import HaircutScheduleConvention
from .margin_currency import MarginCurrencyConvention
from .margin_frequency import MarginFrequencyConvention
from .minimum_transfer import MinimumTransferAmountConvention
from .remuneration import CollateralRemunerationConvention
from .substitution import CollateralSubstitutionConvention
from .thresholds import ExposureThresholdConvention

__all__ = [
    "CollateralContext",
    "CollateralConvention",
    "CollateralReference",
]


def _opt_text(value: object, name: str) -> str | None:
    if value is None:
        return None
    if not isinstance(value, str):
        raise TypeError(f"{name} must be a string")
    cleaned = value.strip()
    if not cleaned:
        raise ValueError(f"{name} cannot be blank")
    return cleaned


def _freeze(data: Mapping[str, object]) -> Mapping[str, object]:
    if not isinstance(data, Mapping):
        raise TypeError("Expected a mapping")
    return cast(Mapping[str, object], freeze_audit_value(data))


@dataclass(frozen=True, slots=True)
class CollateralReference:
    """Explicit identifier and optional version for a collateral convention."""

    convention_id: ConventionId | str
    version: ConventionVersion | str | None = None

    def __post_init__(self) -> None:
        object.__setattr__(self, "convention_id", ConventionId(self.convention_id))
        if self.version is not None:
            object.__setattr__(self, "version", ConventionVersion(self.version))

    def to_convention_reference(self) -> ConventionReference:
        return ConventionReference(self.convention_id, self.version)


@dataclass(frozen=True, slots=True)
class CollateralContext:
    """Contextual inputs for resolving collateral conventions."""

    agreement_id: str | None = None
    clearing_house_id: str | None = None
    currency: str | None = None
    calendar_id: str | None = None
    as_of: date | datetime | UTCTimestamp | None = None
    attributes: Mapping[str, object] = field(default_factory=dict)

    def __post_init__(self) -> None:
        object.__setattr__(self, "agreement_id", _opt_text(self.agreement_id, "agreement_id"))
        object.__setattr__(
            self, "clearing_house_id", _opt_text(self.clearing_house_id, "clearing_house_id")
        )
        ccy = _opt_text(self.currency, "currency")
        object.__setattr__(self, "currency", ccy.upper() if ccy is not None else None)
        object.__setattr__(self, "calendar_id", _opt_text(self.calendar_id, "calendar_id"))
        if self.as_of is not None:
            if isinstance(self.as_of, UTCTimestamp) or type(self.as_of) is date:
                pass
            elif type(self.as_of) is datetime:
                object.__setattr__(self, "as_of", UTCTimestamp(self.as_of))
            else:
                raise TypeError("as_of must be date, timezone-aware datetime, or UTCTimestamp")
        object.__setattr__(self, "attributes", _freeze(self.attributes))

    def to_convention_context(self) -> ConventionContext:
        effective_date: date | None = None
        as_of_dt: datetime | None = None
        if isinstance(self.as_of, UTCTimestamp):
            as_of_dt = self.as_of.value
            effective_date = self.as_of.value.date()
        elif type(self.as_of) is date:
            effective_date = self.as_of
        spec: dict[str, object] = dict(self.attributes)
        if self.agreement_id is not None:
            spec["agreement_id"] = self.agreement_id
        return ConventionContext(
            exchange_id=self.clearing_house_id,
            currency=self.currency,
            calendar_id=self.calendar_id,
            effective_date=effective_date,
            as_of=as_of_dt,
            contract_spec=spec,
        )


@dataclass(frozen=True, slots=True)
class CollateralConvention:
    """Declarative ruleset for exchange-cleared or bilateral collateral arrangements.

    Describes contractual parameters consumed by downstream margin, risk, and
    collateral-management engines without implementing SPAN, VaR, or optimisation.
    """

    convention_id: ConventionId | str
    version: ConventionVersion | str = "1"
    arrangement_type: CollateralArrangementType = CollateralArrangementType.BILATERAL_CSA
    eligibility: CollateralEligibilityConvention | None = None
    margin_currency: MarginCurrencyConvention | None = None
    haircuts: HaircutScheduleConvention | None = None
    thresholds: tuple[ExposureThresholdConvention, ...] = ()
    minimum_transfer: MinimumTransferAmountConvention | None = None
    margin_frequencies: tuple[MarginFrequencyConvention, ...] = ()
    remuneration: CollateralRemunerationConvention | None = None
    substitution: CollateralSubstitutionConvention | None = None
    agreement_reference: str | None = None
    effective_period: EffectivePeriod = field(default_factory=EffectivePeriod)
    metadata: ConventionMetadata = field(default_factory=ConventionMetadata)
    parameters: Mapping[str, object] = field(default_factory=dict)

    def __post_init__(self) -> None:
        object.__setattr__(self, "convention_id", ConventionId(self.convention_id))
        object.__setattr__(self, "version", ConventionVersion(self.version))
        object.__setattr__(
            self, "arrangement_type", CollateralArrangementType(self.arrangement_type)
        )

        if self.eligibility is not None and not isinstance(
            self.eligibility, CollateralEligibilityConvention
        ):
            raise TypeError("eligibility must be a CollateralEligibilityConvention")
        if self.margin_currency is not None and not isinstance(
            self.margin_currency, MarginCurrencyConvention
        ):
            raise TypeError("margin_currency must be a MarginCurrencyConvention")
        if self.haircuts is not None and not isinstance(self.haircuts, HaircutScheduleConvention):
            raise TypeError("haircuts must be a HaircutScheduleConvention")

        thresh = tuple(self.thresholds)
        if any(not isinstance(t, ExposureThresholdConvention) for t in thresh):
            raise TypeError("thresholds must contain ExposureThresholdConvention instances")
        object.__setattr__(self, "thresholds", thresh)

        if self.minimum_transfer is not None and not isinstance(
            self.minimum_transfer, MinimumTransferAmountConvention
        ):
            raise TypeError("minimum_transfer must be a MinimumTransferAmountConvention")

        freqs = tuple(self.margin_frequencies)
        if any(not isinstance(f, MarginFrequencyConvention) for f in freqs):
            raise TypeError("margin_frequencies must contain MarginFrequencyConvention instances")
        object.__setattr__(self, "margin_frequencies", freqs)

        if self.remuneration is not None and not isinstance(
            self.remuneration, CollateralRemunerationConvention
        ):
            raise TypeError("remuneration must be a CollateralRemunerationConvention")
        if self.substitution is not None and not isinstance(
            self.substitution, CollateralSubstitutionConvention
        ):
            raise TypeError("substitution must be a CollateralSubstitutionConvention")
        object.__setattr__(
            self, "agreement_reference", _opt_text(self.agreement_reference, "agreement_reference")
        )
        if not isinstance(self.effective_period, EffectivePeriod):
            raise TypeError("effective_period must be an EffectivePeriod")
        if not isinstance(self.metadata, ConventionMetadata):
            raise TypeError("metadata must be a ConventionMetadata")
        object.__setattr__(self, "parameters", _freeze(self.parameters))

    @property
    def family(self) -> ConventionFamily:
        return ConventionFamily.COLLATERAL

    @property
    def reference(self) -> CollateralReference:
        return CollateralReference(self.convention_id, self.version)

    def to_convention_reference(self) -> ConventionReference:
        return ConventionReference(self.convention_id, self.version)
