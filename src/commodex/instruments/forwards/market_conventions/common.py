"""The market convention type shared by every way of trading a forward.

A :class:`MarketConvention` states the commercial practice of a market
segment: how a forward is executed, whether it is cleared, how and how quickly
it is confirmed, what documentation it rests on, which settlement methods it
uses and what it needs on record (a venue, a broker, a clearing house).

A convention does not duplicate the forward's own terms. :meth:`apply` writes
it onto the instrument's existing :class:`~..conventions.ForwardConventions`
(execution, clearing, master agreement and a versioned convention reference),
and :meth:`issues` checks a forward, its trade, confirmation and clearing
record against it, returning ordinary validation issues. Conventions describe
practice; they never decide whether a particular contract is legally valid.
"""

from __future__ import annotations

from collections.abc import Iterator
from dataclasses import dataclass, field, replace
from datetime import date, datetime, time, timedelta
from enum import StrEnum

from ....core.calendar.business_days import add_business_days
from ....core.conventions.types import ConventionReference
from ...base.contract import MasterAgreementReference
from ..base import ForwardInstrument, ForwardTrade
from ..enums import ClearingMethod, ForwardExecutionMethod, ForwardSettlementMethod
from ..exceptions import ForwardValidationError
from ..quantities import QuantityAmount

__all__ = [
    "BROKER_KEYS",
    "VENUE_KEYS",
    "AgreementRequirement",
    "ConfirmationDeadline",
    "ConfirmationMethod",
    "MarketConvention",
]

#: External-reference keys accepted for the executing broker and the trading venue, in order of preference.
BROKER_KEYS = ("broker", "broker_id", "broker_reference")
VENUE_KEYS = ("venue", "venue_id", "mic", "execution_venue")
INDICATIVE = "indicative market practice"


class AgreementRequirement(StrEnum):
    """Whether a master agreement must be on record."""

    REQUIRED = "required"
    UNCLEARED_ONLY = "uncleared_only"  # cleared trades rest on the clearing house rulebook instead
    NOT_REQUIRED = "not_required"


class ConfirmationMethod(StrEnum):
    ELECTRONIC = "electronic"
    WRITTEN = "written"
    BROKER_RECAP = "broker_recap"
    PLATFORM = "platform"
    CLEARING_HOUSE = "clearing_house"


@dataclass(frozen=True, slots=True, kw_only=True)
class ConfirmationDeadline:
    """When a trade must be confirmed, counted from execution.

    Either ``business_days`` (the confirmation is due by ``cutoff`` on that
    business day after the execution date, in the execution time zone; ``0``
    means the execution day itself) or ``within`` (an elapsed time, for
    platforms that confirm almost at once). ``source`` says where the figure
    comes from: the built-in conventions carry indicative market practice;
    a contract or rulebook figure should name that document.
    """

    business_days: int | None = None
    within: timedelta | None = None
    cutoff: time = time(23, 59, 59)
    source: str = INDICATIVE

    def __post_init__(self):
        if (self.business_days is None) == (self.within is None):
            raise ForwardValidationError("A confirmation deadline is either business days or an elapsed time")
        if self.business_days is not None and (type(self.business_days) is not int or self.business_days < 0):
            raise ForwardValidationError("Confirmation business days are a non-negative whole number")
        if self.within is not None and (not isinstance(self.within, timedelta) or self.within < timedelta(0)):
            raise ForwardValidationError("A confirmation deadline cannot be negative")
        if not isinstance(self.cutoff, time) or self.cutoff.tzinfo is not None:
            raise ForwardValidationError("The cutoff is a local time of day without a time zone")
        if not isinstance(self.source, str) or not self.source.strip():
            raise ForwardValidationError("Name the source of the confirmation deadline")

    def due(self, executed_at: datetime, calendar=None) -> datetime:
        """The deadline for a trade executed at ``executed_at`` (a weekday calendar unless one is given)."""
        if self.within is not None:
            return executed_at + self.within
        day: date = add_business_days(executed_at.date(), self.business_days, calendar)
        return datetime.combine(day, self.cutoff, tzinfo=executed_at.tzinfo)

    def describe(self) -> str:
        if self.within is not None:
            span = f"{self.within / timedelta(hours=1):g}-hour"
        else:
            span = "same-day" if self.business_days == 0 else f"{self.business_days}-business-day"
        return f"{span} deadline ({self.source})"


def _deadline(value):
    if value is None or isinstance(value, ConfirmationDeadline):
        return value
    if isinstance(value, timedelta):
        return ConfirmationDeadline(within=value)
    if type(value) is int:
        return ConfirmationDeadline(business_days=value)
    raise ForwardValidationError("A confirmation deadline is a ConfirmationDeadline, timedelta or business-day count")


def _members(values, enum, name):
    members = frozenset(enum(v) for v in values)
    if not members:
        raise ForwardValidationError(f"A market convention needs at least one permitted {name}")
    return members


@dataclass(frozen=True, slots=True, kw_only=True)
class MarketConvention:
    """Commercial practice for one way of trading forwards.

    ``execution`` and ``clearing`` are the defaults :meth:`apply` writes onto
    a forward; ``permitted_*`` are what the convention accepts.
    ``confirmation_deadline`` (a :class:`ConfirmationDeadline`; a timedelta
    or business-day count is accepted) runs from execution, and a late
    confirmation is reported with ``late_confirmation_severity``.
    ``venue_required`` and ``broker_required`` look for the venue and broker
    in the forward's external references (:data:`VENUE_KEYS`,
    :data:`BROKER_KEYS`); a broker recap's confirmer also names the broker.
    ``whole_lots_required`` checks the quantity against ``standard_lot``, or
    else the lot size in the forward's own quantity terms.
    """

    convention_id: str
    description: str
    permitted_execution: frozenset[ForwardExecutionMethod]
    permitted_clearing: frozenset[ClearingMethod]
    execution: ForwardExecutionMethod | None = None
    clearing: ClearingMethod | None = None
    version: str = "1"
    agreement: AgreementRequirement = AgreementRequirement.UNCLEARED_ONLY
    confirmation_required: bool = True
    confirmation_deadline: ConfirmationDeadline | None = None
    late_confirmation_severity: str = "warning"
    confirmation_methods: frozenset[ConfirmationMethod] = frozenset(ConfirmationMethod)
    permitted_settlement: frozenset[ForwardSettlementMethod] = frozenset(ForwardSettlementMethod)
    clearing_house_required: bool = False
    venue_required: bool = False
    broker_required: bool = False
    standard_lot: QuantityAmount | None = None
    whole_lots_required: bool = False
    notes: tuple[str, ...] = field(default=())

    def __post_init__(self):
        for name in ("convention_id", "description", "version"):
            value = getattr(self, name)
            if not isinstance(value, str) or not value.strip():
                raise ForwardValidationError(f"A market convention needs a {name}")
        object.__setattr__(self, "permitted_execution",
                           _members(self.permitted_execution, ForwardExecutionMethod, "execution method"))
        object.__setattr__(self, "permitted_clearing", _members(self.permitted_clearing, ClearingMethod, "clearing"))
        object.__setattr__(self, "permitted_settlement",
                           _members(self.permitted_settlement, ForwardSettlementMethod, "settlement method"))
        object.__setattr__(self, "confirmation_methods",
                           _members(self.confirmation_methods, ConfirmationMethod, "confirmation method"))
        object.__setattr__(self, "agreement", AgreementRequirement(self.agreement))
        if self.execution is not None:
            object.__setattr__(self, "execution", ForwardExecutionMethod(self.execution))
            if self.execution not in self.permitted_execution:
                raise ForwardValidationError("The default execution method must be permitted")
        if self.clearing is not None:
            object.__setattr__(self, "clearing", ClearingMethod(self.clearing))
            if self.clearing not in self.permitted_clearing:
                raise ForwardValidationError("The default clearing method must be permitted")
        if self.clearing_house_required and ClearingMethod.UNCLEARED in self.permitted_clearing:
            raise ForwardValidationError("A convention that needs a clearing house cannot permit uncleared trades")
        object.__setattr__(self, "confirmation_deadline", _deadline(self.confirmation_deadline))
        if self.late_confirmation_severity not in ("warning", "error"):
            raise ForwardValidationError("A late confirmation is reported as a warning or an error")
        if self.standard_lot is not None and (not isinstance(self.standard_lot, QuantityAmount)
                                              or self.standard_lot.magnitude <= 0):
            raise ForwardValidationError("A standard lot is a positive QuantityAmount")
        if self.standard_lot is not None:
            object.__setattr__(self, "whole_lots_required", True)
        object.__setattr__(self, "notes", tuple(self.notes))

    # ------------------------------------------------------------------ use

    @property
    def reference(self) -> ConventionReference:
        return ConventionReference(convention_id=self.convention_id, version=self.version)

    def with_lot(self, lot: QuantityAmount, *, convention_id: str | None = None) -> MarketConvention:
        """The same practice with a product's standard lot (organised markets trade whole lots)."""
        return replace(self, standard_lot=lot, convention_id=convention_id or self.convention_id)

    def with_deadline(self, deadline, *, source: str | None = None,
                      convention_id: str | None = None) -> MarketConvention:
        """The same practice with a contractual or rulebook confirmation deadline.

        ``deadline`` is a :class:`ConfirmationDeadline`, a timedelta or a
        business-day count; ``source`` names the document it comes from.
        """
        chosen = _deadline(deadline)
        if source is not None:
            chosen = replace(chosen, source=source)
        return replace(self, confirmation_deadline=chosen, convention_id=convention_id or self.convention_id)

    def apply(self, instrument: ForwardInstrument, *, agreement: MasterAgreementReference | None = None,
              execution=None, clearing=None) -> ForwardInstrument:
        """``instrument`` with this convention recorded on its conventions.

        The convention's defaults fill unset execution and clearing methods;
        explicit ``execution``/``clearing`` choose among the permitted ones.
        A forward that already states a method the convention does not
        permit is rejected rather than overwritten.
        """
        if not isinstance(instrument, ForwardInstrument):
            raise ForwardValidationError("Expected a forward definition")
        current = instrument.conventions
        chosen_execution = ForwardExecutionMethod(execution) if execution else current.execution or self.execution
        chosen_clearing = ClearingMethod(clearing) if clearing else current.clearing or self.clearing
        for label, value, current_value, permitted in (
                ("execution", chosen_execution, current.execution, self.permitted_execution),
                ("clearing", chosen_clearing, current.clearing, self.permitted_clearing)):
            if current_value is not None and value != current_value:
                raise ForwardValidationError(f"The forward already states {label} {current_value.value}")
            if value is not None and value not in permitted:
                raise ForwardValidationError(f"{self.convention_id} does not permit {label} {value.value}")
        if agreement is not None and current.agreement not in (None, agreement):
            raise ForwardValidationError("The forward already records a different master agreement")
        references = current.references
        if all(r.convention_id != self.convention_id for r in references):
            references = (*references, self.reference)
        conventions = replace(current, references=references, execution=chosen_execution, clearing=chosen_clearing,
                              agreement=agreement or current.agreement)
        settlement = instrument.settlement_terms.settlement_method
        if ForwardSettlementMethod(settlement) not in self.permitted_settlement:
            raise ForwardValidationError(f"{self.convention_id} does not use {settlement} settlement")
        return replace(instrument, conventions=conventions)

    # ------------------------------------------------------------------ checks

    def issues(self, instrument: ForwardInstrument, *, trade: ForwardTrade | None = None, confirmation=None,
               clearing_record=None, as_of: datetime | None = None, leg_id: str | None = None,
               calendar=None) -> tuple:
        """Validation issues of a forward (and its records) against this convention.

        ``calendar`` counts business-day confirmation deadlines (weekdays
        when omitted).
        """
        return tuple(self._issues(instrument, trade, confirmation, clearing_record, as_of, leg_id, calendar))

    def recorded(self, instrument: ForwardInstrument, role: str, confirmation=None) -> tuple[str, str] | None:
        """The ``(source, value)`` recording the forward's ``"broker"`` or ``"venue"``, if any."""
        keys = {"broker": BROKER_KEYS, "venue": VENUE_KEYS}[role]
        references = dict(instrument.metadata.external_references) if instrument.metadata else {}
        for key in keys:
            if references.get(key):
                return f"external reference {key}", str(references[key])
        if role == "broker" and confirmation is not None and str(getattr(confirmation, "method", "")) == \
                ConfirmationMethod.BROKER_RECAP and getattr(confirmation, "confirmed_by", None):
            return "broker recap", confirmation.confirmed_by
        return None

    def _issues(self, instrument, trade, confirmation, clearing_record, as_of, leg_id, calendar) -> Iterator:
        from ..validation import IssueKind, Severity, _issue

        def issue(category, message, **extra):
            return _issue(category, f"{self.convention_id}: {message}", leg_id=leg_id,
                          reference=self.convention_id, **extra)

        conventions = instrument.conventions
        execution = trade.execution_method if trade is not None else conventions.execution
        if execution is not None and execution not in self.permitted_execution:
            yield issue("structural", f"execution {execution.value} is not permitted")
        clearing = conventions.clearing or self.clearing
        if clearing is not None and clearing not in self.permitted_clearing:
            yield issue("structural", f"clearing {clearing.value} is not permitted")
        settlement = ForwardSettlementMethod(instrument.settlement_terms.settlement_method)
        if settlement not in self.permitted_settlement:
            yield issue("settlement", f"{settlement.value} settlement is not used")
        needs_agreement = self.agreement is AgreementRequirement.REQUIRED or (
            self.agreement is AgreementRequirement.UNCLEARED_ONLY and clearing is not ClearingMethod.CENTRALLY_CLEARED)
        if needs_agreement and conventions.agreement is None:
            yield issue("structural", "a master agreement must be on record")
        for needed, role, keys in ((self.venue_required, "venue", VENUE_KEYS),
                                   (self.broker_required, "broker", BROKER_KEYS)):
            if needed and self.recorded(instrument, role, confirmation) is None:
                where = "external references (" + ", ".join(keys) + ")"
                if role == "broker":
                    where += " or a broker recap naming its confirmer"
                yield issue("structural", f"the {role} is not on record: expected in the forward's {where}",
                            kind=IssueKind.INCOMPLETE_MARKET_DATA, severity=Severity.WARNING)
        if self.whole_lots_required:
            yield from self._lot_issues(instrument, issue, IssueKind, Severity)
        yield from self._clearing_issues(clearing, clearing_record, issue, IssueKind, Severity)
        yield from self._confirmation_issues(trade, confirmation, as_of, calendar, issue, IssueKind, Severity)

    def lot_for(self, instrument: ForwardInstrument) -> tuple[QuantityAmount, str] | None:
        """The lot that applies to ``instrument`` and where it comes from, if known."""
        if self.standard_lot is not None:
            return self.standard_lot, "convention"
        terms = instrument.quantity_terms
        if terms.lot_size is not None and terms.unit is not None:
            return QuantityAmount(terms.lot_size, terms.unit), "quantity terms"
        return None

    def _lot_issues(self, instrument, issue, kinds, severities):
        quantity = instrument.quantity_terms
        if quantity.quantity is None or quantity.unit is None:
            return
        found = self.lot_for(instrument)
        if found is None:
            yield issue("quantity", "whole lots are required but the standard lot is not known: set it with "
                                    "with_lot() or the forward's quantity terms lot_size",
                        kind=kinds.INCOMPLETE_MARKET_DATA, severity=severities.WARNING)
            return
        lot, source = found
        try:
            lots = QuantityAmount(quantity.quantity, quantity.unit).to(lot.unit).exact / lot.exact
        except Exception as error:  # noqa: BLE001 - any unit failure means the lot cannot apply
            yield issue("quantity", f"the quantity cannot be expressed in {lot.unit} lots ({error})")
            return
        if lots.denominator != 1:
            yield issue("quantity", f"the quantity is not a whole number of {lot} lots (lot from the {source})")

    def _clearing_issues(self, clearing, record, issue, kinds, severities):
        cleared = clearing is ClearingMethod.CENTRALLY_CLEARED
        if record is None:
            if self.clearing_house_required:
                yield issue("settlement", "the clearing record is not yet supplied", kind=kinds.UNRESOLVED_EVENT,
                            severity=severities.WARNING)
            return
        arrangement = str(getattr(record, "arrangement", ""))
        if cleared and arrangement != "centrally_cleared":
            yield issue("settlement", f"the clearing record is {arrangement}, not centrally cleared",
                        kind=kinds.CONFLICTING_RECORD)
        if not cleared and arrangement == "centrally_cleared":
            yield issue("settlement", "a clearing house record exists for a forward booked as uncleared",
                        kind=kinds.CONFLICTING_RECORD)
        if self.clearing_house_required and not getattr(record, "clearing_house_id", None):
            yield issue("settlement", "the clearing record names no clearing house", kind=kinds.CONFLICTING_RECORD)

    def _confirmation_issues(self, trade, confirmation, as_of, calendar, issue, kinds, severities):
        if confirmation is not None:
            method = str(getattr(confirmation, "method", ""))
            if method not in {m.value for m in self.confirmation_methods}:
                yield issue("lifecycle", f"confirmation by {method} is not an accepted method")
            due = self._due(trade, calendar)
            if due is not None and confirmation.confirmed_at > due:
                late = confirmation.confirmed_at - due
                yield issue("lifecycle", f"confirmed {_span(late)} after the "
                                         f"{self.confirmation_deadline.describe()}, due {due.isoformat()}",
                            kind=kinds.NON_PERFORMANCE, severity=severities(self.late_confirmation_severity),
                            due=due.date())
            return
        if not self.confirmation_required or trade is None:
            return
        due = self._due(trade, calendar)
        if due is None:
            yield issue("lifecycle", "awaiting confirmation", kind=kinds.UNRESOLVED_EVENT, severity=severities.WARNING)
        elif as_of is not None and as_of > due:
            yield issue("lifecycle", f"confirmation is overdue under the {self.confirmation_deadline.describe()}, "
                                     f"due {due.isoformat()}", kind=kinds.UNRESOLVED_EVENT,
                        severity=severities.WARNING, due=due.date(), overdue=True)
        else:
            yield issue("lifecycle", f"awaiting confirmation (due {due.isoformat()})", kind=kinds.UNRESOLVED_EVENT,
                        severity=severities.WARNING, due=due.date())

    def _due(self, trade, calendar=None) -> datetime | None:
        if trade is None or trade.executed_at is None or self.confirmation_deadline is None:
            return None
        return self.confirmation_deadline.due(trade.executed_at, calendar)


def _span(delta: timedelta) -> str:
    hours = delta / timedelta(hours=1)
    return f"{hours:g} hours" if hours < 48 else f"{delta / timedelta(days=1):g} days"
