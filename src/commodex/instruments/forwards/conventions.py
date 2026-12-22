"""Versioned references to market conventions and externally supplied calendar rules."""

from dataclasses import dataclass

from ...core.conventions.types import EffectivePeriod
from .enums import ClearingMethod, ForwardExecutionMethod
from .exceptions import ForwardValidationError
from .references import CalendarReference, ConventionReference, MasterAgreementReference


@dataclass(frozen=True, slots=True, kw_only=True)
class ForwardConventions:
    references: tuple[ConventionReference, ...] = ()
    calendars: tuple[CalendarReference, ...] = ()
    agreement: MasterAgreementReference | None = None
    effective_period: EffectivePeriod = EffectivePeriod()
    execution: ForwardExecutionMethod | None = None
    clearing: ClearingMethod | None = None

    def __post_init__(self):
        for name, kind in (("references", ConventionReference), ("calendars", CalendarReference)):
            values = tuple(getattr(self, name))
            if not all(isinstance(value, kind) for value in values):
                raise ForwardValidationError(f"Invalid forward {name}")
            object.__setattr__(self, name, values)
        if not isinstance(self.effective_period, EffectivePeriod):
            raise ForwardValidationError("Expected an effective period")
        if self.agreement is not None and not isinstance(self.agreement, MasterAgreementReference):
            raise ForwardValidationError("Expected an agreement reference")
        if self.execution is not None:
            object.__setattr__(self, "execution", ForwardExecutionMethod(self.execution))
        if self.clearing is not None:
            object.__setattr__(self, "clearing", ClearingMethod(self.clearing))
