"""Immutable outputs. Resolving contractual amounts does not prove performance."""

from dataclasses import dataclass, field, fields
from datetime import datetime

from ....core.calendar.types import UTCTimestamp
from ..base import SpotInstrument
from ..contracts import SpotContract
from ..delivery import SpotDeliveryObligation
from ..exceptions import SpotValidationError
from ..resolution.quantities import SpotQuantities
from ..resolution.trade_date import SpotDateResolution
from ..settlement import SpotPayment, SpotReconciliation, SpotSettlement
from .delivery_result import SpotDeliveryResult
from .diagnostics import SpotDiagnostic, SpotRequirement, SpotResolutionStatus, diagnostics_for
from .pricing_result import SpotPricingResult
from .settlement_result import SpotSettlementResult

SpotQuantityResult = SpotQuantities


@dataclass(frozen=True, slots=True, kw_only=True)
class ResolvedSpotInstrument:
    """Original terms, resolved dates and determinations at an explicit knowledge time."""

    source_instrument: SpotInstrument | None = None
    source_contract: SpotContract | None = None
    as_of: datetime | None = None
    instrument: SpotInstrument | None = None
    date_resolution: SpotDateResolution | None = None
    quantities: SpotQuantities | None = None
    pricing: SpotPricingResult | None = None
    settlement: SpotSettlement | None = None
    delivery: SpotDeliveryObligation | None = None
    payments: tuple[SpotPayment, ...] = ()
    reconciliation: SpotReconciliation | None = None
    outstanding_requirements: tuple[SpotRequirement, ...] = ()
    diagnostics: tuple[SpotDiagnostic, ...] = field(init=False)

    def __post_init__(self):
        for name in ("payments", "outstanding_requirements"):
            object.__setattr__(self, name, tuple(getattr(self, name)))
        if self.as_of is not None:
            object.__setattr__(self, "as_of", UTCTimestamp(self.as_of).value)
        if self.source_contract and self.source_contract.instrument != self.source_instrument:
            raise SpotValidationError("Source contract and original instrument disagree")
        if self.instrument and self.source_instrument and any(
            getattr(self.instrument, f.name) != getattr(self.source_instrument, f.name)
            for f in fields(SpotInstrument) if f.init and f.name != "dates"
        ):
            raise SpotValidationError("Resolved instrument changed the original terms")
        if self.instrument and self.date_resolution and self.instrument.dates != self.date_resolution.dates:
            raise SpotValidationError("Resolved dates disagree with the instrument")
        if self.settlement and (self.settlement.delivery != self.delivery or self.settlement.payments != self.payments):
            raise SpotValidationError("Settlement and resolved obligations disagree")
        object.__setattr__(self, "diagnostics", tuple(diagnostics_for(self.outstanding_requirements, self.pricing)))

    @property
    def instrument_id(self):
        source = self.source_instrument or self.instrument
        return source.instrument_id if source else None

    @property
    def source_version(self):
        source = self.source_instrument or self.instrument
        return source.version if source else None

    @property
    def delivery_result(self):
        return SpotDeliveryResult(date_resolution=self.date_resolution, obligation=self.delivery)

    @property
    def quantity_result(self):
        return self.quantities

    @property
    def pricing_result(self):
        return self.pricing

    @property
    def settlement_result(self):
        return SpotSettlementResult(plan=self.settlement, payments=self.payments, reconciliation=self.reconciliation)

    @property
    def cashflow_collection(self):
        return self.settlement_result.cashflows

    @property
    def unresolved_requirements(self):
        return self.outstanding_requirements

    def to_dict(self):
        from ..serialisation import to_dict
        return to_dict(self)

    @classmethod
    def from_dict(cls, payload):
        from ..serialisation import from_dict
        return cls._checked(from_dict(payload))

    @classmethod
    def _checked(cls, value):
        from ..exceptions import SpotSerialisationError
        if not isinstance(value, cls):
            raise SpotSerialisationError("Expected a resolved spot instrument")
        return value

    def to_json(self):
        from ..serialisation import to_json
        return to_json(self)

    @classmethod
    def from_json(cls, text):
        from ..serialisation import from_json
        return cls._checked(from_json(text))

    @property
    def dates(self):
        return self.date_resolution.dates if self.date_resolution else None

    @property
    def lifecycle(self):
        from ..generation import generate_lifecycle

        return generate_lifecycle(self)

    @property
    def payoffs(self):
        from ..generation import generate_payoffs

        return generate_payoffs(self)

    def payment_schedule(self, *, convention_kind=None):
        from ..generation import generate_payment_schedule

        return generate_payment_schedule(self, convention_kind=convention_kind)

    @property
    def cashflows(self):
        return tuple(item.cashflow for item in self.payments)

    @property
    def obligations(self):
        physical = (self.delivery,) if self.delivery else ()
        return physical + tuple(item.obligation for item in self.payments)

    @property
    def statuses(self):
        return tuple(dict.fromkeys(item.status for item in self.outstanding_requirements)) or (
            SpotResolutionStatus.FULLY_RESOLVED,
        )

    @property
    def status(self):
        for priority in (SpotResolutionStatus.INVALID, SpotResolutionStatus.DISPUTED):
            if priority in self.statuses:
                return priority
        return self.statuses[0] if len(self.statuses) == 1 else SpotResolutionStatus.PARTIALLY_RESOLVED

    @property
    def is_resolved(self):
        return self.status == SpotResolutionStatus.FULLY_RESOLVED


SpotResolutionResult = ResolvedSpotInstrument
