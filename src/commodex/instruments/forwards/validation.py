"""Forward validation (section 27.1).

:func:`validate_forward` checks a forward, its contract, a resolution or a
structure across the ten categories of section 27.1 and returns a
:class:`ForwardValidationReport`. It never raises for what it finds; call
``report.raise_for_invalid()`` (or pass ``strict=True``) for a typed error.

Every issue says *what kind* of problem it is, so that the six situations the
specification separates are never confused:

* ``invalid``: the contract itself is structurally wrong;
* ``incomplete_market_data``: a fixing, FX rate or reference is not yet supplied;
* ``unresolved_event``: an election, nomination, measurement or other future
  event has not happened;
* ``non_performance``: a supplied record shows a party failing an obligation;
* ``unsupported``: the library does not support the requested feature;
* ``conflicting_record``: external records contradict each other or the contract.

Only ``invalid`` and ``unsupported`` issues of error severity make a report
invalid. A forward awaiting a future fixing is valid and merely incomplete.

Nothing is inferred from a due date passing: non-performance is reported only
from supplied records. A requirement past its due date is flagged
``overdue`` (a warning) so it can be chased, but it stays an open event.

A unit or currency mismatch that an agreed conversion can bridge is a warning
until the conversion is supplied (``quantity_conversion``,
``currency_conversion``); ``require_conversions=True`` makes it an error.
Settled periods may carry the time they settled: an amendment recorded
before a period settled is not retrospective. Periods given without a time
are treated cautiously: a clash with one is a warning, not an error.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass, replace
from datetime import date, datetime
from decimal import Decimal
from enum import StrEnum

from pint.errors import PintError

from ...core.units import Q_
from ...core.units.currencies import resolve_currency
from ..base.exceptions import CommodexError
from ..specifications.base import ProductSpecification
from . import exceptions as errors
from .base import ForwardInstrument
from .exceptions import ForwardError, ForwardValidationError
from .results.diagnostics import RequirementKind, Severity

__all__ = [
    "DEFAULT_CHECKS",
    "ForwardValidationReport",
    "IssueKind",
    "ValidationCategory",
    "ValidationIssue",
    "ValidationTarget",
    "issue_from_error",
    "validate_construction",
    "validate_forward",
]


class ValidationCategory(StrEnum):
    STRUCTURAL = "structural"
    TEMPORAL = "temporal"
    QUANTITY = "quantity"
    PRICING = "pricing"
    SETTLEMENT = "settlement"
    FLEXIBILITY = "flexibility"
    SPECIFICATION = "specification"
    LIFECYCLE = "lifecycle"
    HISTORICAL = "historical"
    COMPOSITION = "composition"


class IssueKind(StrEnum):
    INVALID = errors.INVALID
    INCOMPLETE_MARKET_DATA = errors.INCOMPLETE_MARKET_DATA
    UNRESOLVED_EVENT = errors.UNRESOLVED_EVENT
    NON_PERFORMANCE = errors.NON_PERFORMANCE
    UNSUPPORTED = errors.UNSUPPORTED
    CONFLICTING_RECORD = errors.CONFLICTING_RECORD


# The error raised by ``raise_for_*`` when an issue came from a check rather than an exception.
_CATEGORY_ERRORS = {
    ValidationCategory.STRUCTURAL: errors.InvalidForwardContractError,
    ValidationCategory.TEMPORAL: errors.InvalidForwardPeriodError,
    ValidationCategory.QUANTITY: errors.InvalidForwardQuantityError,
    ValidationCategory.PRICING: errors.InvalidForwardPriceError,
    ValidationCategory.SETTLEMENT: errors.InvalidForwardSettlementError,
    ValidationCategory.FLEXIBILITY: errors.InvalidForwardElectionError,
    ValidationCategory.SPECIFICATION: errors.InvalidForwardDeliveryError,
    ValidationCategory.LIFECYCLE: errors.InvalidForwardAmendmentError,
    ValidationCategory.HISTORICAL: errors.InvalidForwardContractError,
    ValidationCategory.COMPOSITION: errors.IncompatibleForwardLegError,
}
_KIND_ERRORS = {
    IssueKind.INCOMPLETE_MARKET_DATA: errors.MissingForwardFixingError,
    IssueKind.UNRESOLVED_EVENT: errors.UnresolvedForwardError,
    IssueKind.NON_PERFORMANCE: errors.ForwardNonPerformanceError,
    IssueKind.UNSUPPORTED: errors.UnsupportedForwardFunctionalityError,
    IssueKind.CONFLICTING_RECORD: errors.ConflictingForwardRecordError,
}
_BLOCKING = (IssueKind.INVALID, IssueKind.UNSUPPORTED)


@dataclass(frozen=True, slots=True, kw_only=True)
class ValidationIssue:
    category: ValidationCategory
    kind: IssueKind
    code: str
    message: str
    severity: Severity = Severity.ERROR
    leg_id: str | None = None
    reference: str | None = None
    due: date | None = None
    error_type: type[ForwardError] | None = None
    overdue: bool = False

    def __post_init__(self):
        object.__setattr__(self, "category", ValidationCategory(self.category))
        object.__setattr__(self, "kind", IssueKind(self.kind))
        object.__setattr__(self, "severity", Severity(self.severity))

    @property
    def blocking(self) -> bool:
        return self.kind in _BLOCKING and self.severity is Severity.ERROR

    def error(self) -> ForwardError:
        cls = self.error_type or (_CATEGORY_ERRORS[self.category] if self.kind is IssueKind.INVALID
                                  else _KIND_ERRORS[self.kind])
        prefix = f"[{self.leg_id}] " if self.leg_id else ""
        return cls(prefix + self.message, code=self.code)


@dataclass(frozen=True, slots=True)
class ForwardValidationReport:
    issues: tuple[ValidationIssue, ...] = ()

    def of_kind(self, kind) -> tuple[ValidationIssue, ...]:
        kind = IssueKind(kind)
        return tuple(i for i in self.issues if i.kind is kind)

    def in_category(self, category) -> tuple[ValidationIssue, ...]:
        category = ValidationCategory(category)
        return tuple(i for i in self.issues if i.category is category)

    @property
    def invalid(self):
        return tuple(i for i in self.issues if i.blocking)

    @property
    def warnings(self):
        return tuple(i for i in self.issues if i.severity is Severity.WARNING)

    @property
    def overdue(self):
        """Open requirements whose due date has passed. Still open events, not breaches."""
        return tuple(i for i in self.issues if i.overdue)

    @property
    def is_valid(self) -> bool:
        """No structural error and nothing unsupported. Missing data and future events do not count."""
        return not self.invalid

    @property
    def is_complete(self) -> bool:
        return self.is_valid and not any(i.kind in (IssueKind.INCOMPLETE_MARKET_DATA, IssueKind.UNRESOLVED_EVENT,
                                                    IssueKind.CONFLICTING_RECORD) for i in self.issues)

    @property
    def is_performing(self) -> bool:
        return not self.of_kind(IssueKind.NON_PERFORMANCE)

    @property
    def has_conflicts(self) -> bool:
        return bool(self.of_kind(IssueKind.CONFLICTING_RECORD))

    def __add__(self, other: ForwardValidationReport) -> ForwardValidationReport:
        return ForwardValidationReport(self.issues + other.issues)

    def raise_for_invalid(self) -> None:
        if self.invalid:
            raise self.invalid[0].error()

    def raise_for_incomplete(self) -> None:
        """Raise for the first issue that stands between this forward and full resolution."""
        self.raise_for_invalid()
        for kind in (IssueKind.CONFLICTING_RECORD, IssueKind.INCOMPLETE_MARKET_DATA, IssueKind.UNRESOLVED_EVENT):
            found = self.of_kind(kind)
            if found:
                raise found[0].error()


def issue_from_error(exc: BaseException, category=ValidationCategory.STRUCTURAL, *, leg_id=None) -> ValidationIssue:
    """Turn a raised error into an issue, keeping a forward error's own kind and category."""
    category = ValidationCategory(category)
    if isinstance(exc, ForwardError):
        if type(exc).category != ForwardError.category:  # the error names a more specific category
            category = ValidationCategory(type(exc).category)
        return ValidationIssue(category=category, kind=type(exc).issue_kind, code=exc.code, message=str(exc),
                               leg_id=leg_id, error_type=type(exc) if type(exc) is not ForwardValidationError else None)
    error = _CATEGORY_ERRORS[category]
    return ValidationIssue(category=category, kind=IssueKind.INVALID, code=error.default_code,
                           message=str(exc) or type(exc).__name__, leg_id=leg_id)


_CAUGHT = (CommodexError, ValueError, TypeError, LookupError, ArithmeticError, PintError)


def validate_construction(build: Callable, *args, category=ValidationCategory.STRUCTURAL, **kwargs):
    """Build something and report, rather than raise, why it could not be built.

    Returns ``(result, report)``; ``result`` is ``None`` when construction failed.
    """
    try:
        return build(*args, **kwargs), ForwardValidationReport()
    except _CAUGHT as exc:
        return None, ForwardValidationReport((issue_from_error(exc, category),))


# --- The thing being validated ---------------------------------------------------------------------------------------

@dataclass(frozen=True, slots=True, kw_only=True)
class ValidationTarget:
    """Everything a check may look at. Only ``instrument`` is always present."""

    instrument: ForwardInstrument
    contract: object = None
    resolution: object = None
    structure: object = None
    as_of: datetime | None = None
    specification: ProductSpecification | None = None
    location_registry: object = None
    terms_record: object = None
    settled_periods: tuple[tuple[str, datetime | None], ...] = ()
    settled_obligation_ids: tuple[tuple[str, datetime | None], ...] = ()
    quantity_conversion: object = None
    currency_conversion: object = None
    require_conversions: bool = False
    confirmed_terms: ForwardInstrument | None = None
    elections: Mapping[str, object] | None = None
    require_specification: bool = False
    leg_id: str | None = None


def _issue(category, message, *, kind=IssueKind.INVALID, severity=Severity.ERROR, code=None, **extra):
    category, kind = ValidationCategory(category), IssueKind(kind)
    if code is None:
        code = (_CATEGORY_ERRORS[category] if kind is IssueKind.INVALID else _KIND_ERRORS[kind]).default_code
    return ValidationIssue(category=category, kind=kind, code=code, message=message, severity=severity, **extra)


# --- Checks, one per category ----------------------------------------------------------------------------------------

def check_structural(t: ValidationTarget):
    from .terms import validate_terms

    t.instrument.validate()
    validate_terms(t.instrument)
    if t.contract is not None and getattr(t.contract, "instrument", t.instrument) is not t.instrument:
        yield _issue("structural", "The contract wraps a different forward definition")


def check_temporal(t: ValidationTarget):
    i, p, d = t.instrument, t.instrument.periods, t.instrument.delivery_terms
    start = i.effective_date or i.trade_date
    if i.effective_date and i.effective_date < i.trade_date:
        yield _issue("temporal", "The effective date precedes the trade date")
    if i.maturity_date and i.maturity_date < start:
        yield _issue("temporal", "Maturity precedes the effective date")
    if d.delivery_start and d.delivery_end and d.delivery_end < d.delivery_start:
        yield _issue("temporal", "The delivery period ends before it starts")
    if any(day < i.trade_date for day in p.payment_dates):
        yield _issue("temporal", "A payment date precedes the trade date")
    if p.final_price_determination and p.final_settlement and p.final_price_determination > p.final_settlement:
        yield _issue("temporal", "The final price is determined after final settlement")
    if p.final_settlement and any(day > p.final_settlement for day in p.fixing_dates):
        yield _issue("temporal", "A fixing falls after final settlement")
    if d.delivery_end and any(deadline.date() > d.delivery_end for deadline in p.nomination_deadlines):
        yield _issue("temporal", "A nomination deadline falls after the delivery period")


def check_quantity(t: ValidationTarget):
    definition = t.instrument.get_quantity_definition()
    amount = definition.quantity
    if amount is not None and (not Decimal(amount).is_finite() or amount < 0):
        yield _issue("quantity", "The contract quantity must be finite and unsigned; direction carries the sign")
    if definition.unit:
        Q_(1, definition.unit)
    q = getattr(t.resolution, "quantities", None)
    if q is None:
        return
    if q.minimum is not None and q.maximum is not None and q.minimum > q.maximum:
        yield _issue("quantity", "The minimum quantity exceeds the maximum")
    for name in ("contracted", "elected"):
        value = getattr(q, name)
        if value is None:
            continue
        if (q.minimum is not None and value < q.minimum) or (q.maximum is not None and value > q.maximum):
            yield _issue("flexibility" if name == "elected" else "quantity",
                         f"The {name} quantity {value} lies outside {q.minimum}..{q.maximum}",
                         code=errors.FlexibilityConstraintError.default_code)
    if q.delivered is not None and q.maximum is not None and q.delivered > q.maximum:
        yield _issue("quantity", f"Delivered {q.delivered} exceeds the contractual maximum {q.maximum}",
                     kind=IssueKind.NON_PERFORMANCE, severity=Severity.WARNING)


def check_pricing(t: ValidationTarget):
    terms = t.instrument.pricing_terms
    if terms.currency:
        resolve_currency(terms.currency)
    for name in ("fixed_price", "cap_price", "floor_price", "differential"):
        value = getattr(terms, name)
        if value is not None and not Decimal(value).is_finite():
            yield _issue("pricing", f"The {name.replace('_', ' ')} is not finite")
    if terms.cap_price is not None and terms.floor_price is not None and terms.cap_price < terms.floor_price:
        yield _issue("pricing", "The price cap is below the floor")
    unit = terms.quotation_unit or ""
    if "/" in unit:
        currency, per = unit.split("/", 1)
        if terms.currency and currency.strip() != terms.currency:
            yield _issue("pricing", f"Quotation {unit} is not in the pricing currency {terms.currency}")
        quantity_unit = t.instrument.get_quantity_definition().unit
        if quantity_unit and t.quantity_conversion is None:
            try:
                Q_(1, quantity_unit).to(per.strip())
            except (PintError, ValueError):
                yield _issue("pricing", f"Quantity in {quantity_unit} needs an agreed conversion to price per {per}",
                             severity=_conversion_severity(t))
    settle = t.instrument.settlement_terms.settlement_currency
    if (settle and terms.currency and settle != terms.currency and t.currency_conversion is None
            and not getattr(t.contract, "fx_methodology", None)):
        yield _issue("pricing", f"Settlement in {settle} on a {terms.currency} price needs an FX methodology or "
                     "currency conversion terms at settlement", severity=_conversion_severity(t))


def _conversion_severity(t: ValidationTarget) -> Severity:
    return Severity.ERROR if t.require_conversions else Severity.WARNING


def check_settlement(t: ValidationTarget):
    method = t.instrument.settlement_terms.settlement_method
    financial = getattr(t.contract, "financial", None)
    if financial is True and method in ("physical", "physical_delivery"):
        yield _issue("settlement", "A cash-settled contract cannot use physical settlement")
    if financial is False and method == "physical" and not (
            t.instrument.delivery_terms.delivery_start or t.instrument.periods.delivery):
        yield _issue("settlement", "Physical settlement needs a delivery period", kind=IssueKind.UNRESOLVED_EVENT,
                     code=errors.MissingDeliveryScheduleError.default_code)
    for obligation in getattr(t.resolution, "obligations", ()) or ():
        payer, receiver = getattr(obligation, "payer", None), getattr(obligation, "receiver", None)
        if payer is not None and payer == receiver:
            yield _issue("settlement", "An obligation names the same party on both sides")
    advance = getattr(t.contract, "advance", None)
    amount = getattr(advance, "amount", None)
    currency = getattr(amount, "currency", None)
    if currency and t.instrument.pricing_terms.currency and currency not in (
            t.instrument.pricing_terms.currency, t.instrument.settlement_terms.settlement_currency):
        yield _issue("settlement", f"The advance payment currency {currency} matches neither price nor settlement")


def check_flexibility(t: ValidationTarget):
    from .enums import ForwardFlexibility

    terms, choices = t.instrument.flexibility_terms, getattr(t.contract, "choices", None)
    firm = terms is None or terms.mode == ForwardFlexibility.FIRM
    if choices is not None and firm:
        yield _issue("flexibility", "The contract grants choices but its flexibility terms are firm")
    if t.elections and t.contract is not None and hasattr(t.contract, "_elections"):
        missing: list[str] = []
        e = dict(t.elections)
        t.contract._elections(e.get("quantity"), e.get("delivery_date"), e.get("location"), e.get("grade"), missing)


def check_specification(t: ValidationTarget):
    spec = t.specification
    if spec is None:
        if t.require_specification:
            yield _issue("specification", "Supply the referenced product specification",
                         kind=IssueKind.INCOMPLETE_MARKET_DATA, code=errors.MissingForwardSpecificationError.default_code)
        return
    i, delivery = t.instrument, t.instrument.delivery_terms
    if spec.commodity_id != i.commodity.commodity_id:
        yield _issue("specification", "The specification is for a different commodity")
    if i.product_id not in (None, spec.product_id):
        yield _issue("specification", "The specification is for a different product")
    grade = getattr(spec.quality, "grade", None)
    selected = delivery.grade_reference
    if grade is not None and selected is not None:
        if selected.grade_id != grade.grade_id or selected.version not in (None, grade.version):
            yield _issue("specification", f"Grade {selected.grade_id} is not eligible under the specification")
        elif not grade.effective_period.contains(i.trade_date):
            yield _issue("specification", f"Grade {selected.grade_id} is not in force on the trade date")
    locations = getattr(spec.delivery, "eligible_locations", None)
    point = delivery.location_reference
    if locations is not None and point is not None:
        if t.location_registry is None:
            yield _issue("specification", "Checking the delivery point needs a location registry",
                         kind=IssueKind.INCOMPLETE_MARKET_DATA, code=errors.MissingForwardReferenceError.default_code)
        else:
            from ..specifications.types import SpecificationContext

            scope = SpecificationContext(commodity_id=spec.commodity_id, product_id=spec.product_id,
                                         effective_date=i.trade_date)
            if not locations.is_eligible(point.location_id, t.location_registry, scope):
                yield _issue("specification", f"Delivery point {point.location_id} is not eligible")


def check_lifecycle(t: ValidationTarget):
    record = t.terms_record
    if record is None:
        return
    from .lifecycle.amendments import ContractTermsRecord

    def settled(pairs, at, *, include_unknown):
        return tuple(name for name, when in pairs if (when is None and include_unknown)
                     or (when is not None and when <= at))

    replay = ContractTermsRecord.open(record.original, recorded_at=record.versions[0].recorded_at)
    for amendment in record.amendments:
        at = amendment.recorded_at
        # Periods certainly settled before the amendment was recorded, then also those settled at an unknown time.
        for include_unknown, severity in ((False, Severity.ERROR), (True, Severity.WARNING)):
            try:
                candidate = replay.amend(
                    amendment, settled_periods=settled(t.settled_periods, at, include_unknown=include_unknown),
                    settled_obligation_ids=settled(t.settled_obligation_ids, at, include_unknown=include_unknown))
            except _CAUGHT as exc:
                issue = issue_from_error(exc, ValidationCategory.LIFECYCLE)
                message = issue.message if severity is Severity.ERROR else (
                    f"{issue.message} (if the period settled before the amendment was recorded; "
                    "give the settlement time to decide)")
                yield replace(issue, reference=amendment.amendment_id, severity=severity, message=message,
                              error_type=issue.error_type or errors.InvalidForwardAmendmentError)
                break
            if not include_unknown:
                replay = candidate
        if amendment.effective_date < t.instrument.trade_date:
            yield _issue("lifecycle", "An amendment takes effect before the trade date",
                         reference=amendment.amendment_id)


def check_historical(t: ValidationTarget):
    if t.as_of is None:
        return
    resolution_time = getattr(t.resolution, "as_of", None)
    if resolution_time is not None and resolution_time > t.as_of:
        yield _issue("historical", "The resolution uses information from after the validation time")
    spec = t.specification
    if spec is not None:
        if not spec.is_effective(t.instrument.trade_date, as_of=t.as_of):
            yield _issue("historical", f"Specification {spec.specification_id} v{spec.version} was not in force or "
                         "not yet published for this trade", code=errors.UnsupportedForwardConventionError.default_code)
        pinned = getattr(t.instrument.specification, "version", None)
        if pinned not in (None, spec.version):
            yield _issue("historical", f"The forward pins specification v{pinned}, not v{spec.version}")
    record = t.terms_record
    for amendment in record.amendments if record is not None else ():
        if amendment.recorded_at > t.as_of:
            yield _issue("historical", "An amendment was recorded after the validation time and is not yet known",
                         severity=Severity.WARNING, reference=amendment.amendment_id)


def check_composition(t: ValidationTarget):
    structure = t.structure
    if structure is None:
        return
    replace(structure)  # re-runs the structure's own composition rules
    common = structure.common_unit
    for leg in structure.legs:
        if leg.terminated or common is None:
            continue
        unit = leg.contract.instrument.get_quantity_definition().unit
        try:
            Q_(1, unit).to(common)
        except (PintError, ValueError):
            if leg.conversion is None:
                yield _issue("composition", f"Leg {leg.leg_id} in {unit} needs a conversion to {common}",
                             leg_id=leg.leg_id)


DEFAULT_CHECKS: Mapping[ValidationCategory, Callable] = {
    ValidationCategory.STRUCTURAL: check_structural,
    ValidationCategory.TEMPORAL: check_temporal,
    ValidationCategory.QUANTITY: check_quantity,
    ValidationCategory.PRICING: check_pricing,
    ValidationCategory.SETTLEMENT: check_settlement,
    ValidationCategory.FLEXIBILITY: check_flexibility,
    ValidationCategory.SPECIFICATION: check_specification,
    ValidationCategory.LIFECYCLE: check_lifecycle,
    ValidationCategory.HISTORICAL: check_historical,
    ValidationCategory.COMPOSITION: check_composition,
}


# --- Resolution outcomes ----------------------------------------------------------------------------------------------

_COMPONENT_CATEGORY = {"periods": "temporal", "quantities": "quantity", "pricing": "pricing",
                       "delivery": "settlement", "settlement": "settlement", "obligations": "settlement",
                       "flexibility": "flexibility", "lifecycle": "lifecycle"}
_MARKET_DATA = (RequirementKind.OBSERVATION, RequirementKind.FX_FIXING)
_FAILED_DELIVERY = {"rejected", "shortfall"}


def _resolution_issues(resolution, leg_id, as_of=None):
    today = (as_of or resolution.as_of).date()
    for req in resolution.unresolved_requirements:
        kind = IssueKind.INCOMPLETE_MARKET_DATA if req.kind in _MARKET_DATA else IssueKind.UNRESOLVED_EVENT
        late = req.due is not None and req.due < today
        message = f"{req.description} (overdue since {req.due.isoformat()})" if late else req.description
        yield _issue(_COMPONENT_CATEGORY.get(req.component, "structural"), message, kind=kind,
                     severity=Severity.WARNING if late else Severity.INFO, reference=req.requirement_id,
                     due=req.due, overdue=late, leg_id=req.leg_id or leg_id)
    for diagnostic in resolution.diagnostics:
        if diagnostic.severity is Severity.ERROR:
            kind = IssueKind.CONFLICTING_RECORD if "conflict" in diagnostic.code else IssueKind.INVALID
            yield _issue(_COMPONENT_CATEGORY.get(diagnostic.component, "structural"), diagnostic.message,
                         kind=kind, reference=diagnostic.code, leg_id=diagnostic.leg_id or leg_id)
    actuals = getattr(resolution.delivery, "actuals", None)
    seen: dict[str, object] = {}
    for record in getattr(actuals, "delivery_records", ()) or ():
        status = str(getattr(record.status, "value", record.status))
        key = str(record.delivery_id)
        if status in _FAILED_DELIVERY or (record.rejected_quantity or 0) > 0:
            yield _issue("settlement", f"Delivery {key} reported {status}"
                         + (f" with {record.rejected_quantity} {record.quantity_unit} rejected"
                            if record.rejected_quantity else ""),
                         kind=IssueKind.NON_PERFORMANCE, severity=Severity.WARNING, reference=key, leg_id=leg_id)
        previous = seen.setdefault(key, record)
        if previous is not record and (previous.quantity, previous.quantity_unit, previous.status) != (
                record.quantity, record.quantity_unit, record.status):
            yield _issue("settlement", f"Delivery {key} is reported twice with different details",
                         kind=IssueKind.CONFLICTING_RECORD, reference=key, leg_id=leg_id)


_COMPARED = ("trade_date", "effective_date", "maturity_date", "quantity_terms", "pricing_terms", "delivery_terms",
             "settlement_terms")


def _confirmation_issues(instrument, confirmed, leg_id):
    differing = [name for name in _COMPARED if getattr(instrument, name) != getattr(confirmed, name)]
    if confirmed.instrument_id != instrument.instrument_id:
        yield _issue("structural", "The confirmation is for a different forward", kind=IssueKind.CONFLICTING_RECORD,
                     leg_id=leg_id)
    elif differing:
        yield _issue("structural", "Confirmed terms differ from the booked forward: " + ", ".join(differing),
                     kind=IssueKind.CONFLICTING_RECORD, leg_id=leg_id)


# --- Entry point ------------------------------------------------------------------------------------------------------

def _unpack(source):
    from .contracts.outright import ForwardContract
    from .results.resolved_forward import ForwardResolution
    from .structures.multi_leg import ForwardStructure

    if isinstance(source, ForwardStructure):
        return None, None, None, source
    if isinstance(source, ForwardResolution):
        contract = source.contract
        return getattr(contract, "instrument", None), contract, source, None
    if isinstance(source, ForwardContract):
        return source.instrument, source, None, None
    contract = getattr(source, "contract", None)  # sector wrappers
    if isinstance(contract, ForwardContract):
        return contract.instrument, contract, None, None
    if isinstance(source, ForwardInstrument):
        return source, None, None, None
    raise errors.UnsupportedForwardTypeError(f"Cannot validate a {type(source).__name__}")


def validate_forward(source, *, as_of: datetime | None = None, resolution=None,
                     specification: ProductSpecification | None = None, location_registry=None, terms_record=None,
                     settled_periods: Iterable[str] | Mapping[str, datetime | None] = (),
                     settled_obligation_ids: Iterable[str] | Mapping[str, datetime | None] = (),
                     quantity_conversion=None, currency_conversion=None, require_conversions: bool = False,
                     confirmed_terms: ForwardInstrument | None = None, elections: Mapping[str, object] | None = None,
                     require_specification: bool = False, categories: Iterable | None = None,
                     checks: Mapping | None = None, strict: bool = False, market_convention=None, trade=None,
                     confirmation=None, clearing_record=None, calendar=None) -> ForwardValidationReport:
    """Validate a forward definition, contract, sector forward, resolution or structure.

    ``categories`` limits the run to some categories; ``checks`` replaces or
    adds check functions (each takes a :class:`ValidationTarget` and yields
    issues or raises). ``strict=True`` raises for the first invalid issue.
    A structure is validated leg by leg, each issue carrying its leg.

    ``market_convention`` (a :class:`~.market_conventions.MarketConvention` or
    its id) checks execution, clearing, documentation, confirmation and
    clearing records against that convention, using the optional ``trade``,
    ``confirmation`` and ``clearing_record``. Without it, a convention the
    forward's conventions reference is used. ``calendar`` counts business-day
    confirmation deadlines (weekdays when omitted).
    """
    instrument, contract, found, structure = _unpack(source)
    resolution = resolution if resolution is not None else found
    active = {**DEFAULT_CHECKS, **{ValidationCategory(k): v for k, v in (checks or {}).items()}}
    wanted = {ValidationCategory(c) for c in categories} if categories is not None else set(active)
    options = {"as_of": as_of, "specification": specification, "location_registry": location_registry,
               "terms_record": terms_record, "settled_periods": _settled(settled_periods),
               "settled_obligation_ids": _settled(settled_obligation_ids), "confirmed_terms": confirmed_terms,
               "elections": elections, "require_specification": require_specification,
               "quantity_conversion": quantity_conversion, "currency_conversion": currency_conversion,
               "require_conversions": require_conversions}
    issues: list[ValidationIssue] = []
    if structure is not None:
        if ValidationCategory.COMPOSITION in wanted:
            first = structure.legs[0].contract.instrument
            target = ValidationTarget(instrument=first, structure=structure, **options)
            issues += _run(ValidationCategory.COMPOSITION, active[ValidationCategory.COMPOSITION], target)
        for leg in structure.legs:
            leg_report = validate_forward(leg.contract, as_of=as_of, specification=specification,
                                          location_registry=location_registry, categories=wanted - {
                                              ValidationCategory.COMPOSITION}, checks=checks,
                                          quantity_conversion=leg.conversion or quantity_conversion,
                                          currency_conversion=currency_conversion,
                                          require_conversions=require_conversions)
            issues += [replace(i, leg_id=i.leg_id or leg.leg_id) for i in leg_report.issues]
    else:
        target = ValidationTarget(instrument=instrument, contract=contract, resolution=resolution,
                                  leg_id=getattr(resolution, "leg_id", None), **options)
        for category in ValidationCategory:
            if category in wanted and category in active:
                issues += _run(category, active[category], target)
        if resolution is not None:
            issues += _resolution_issues(resolution, target.leg_id, as_of)
        if confirmed_terms is not None:
            issues += _confirmation_issues(instrument, confirmed_terms, target.leg_id)
        issues += _market_convention_issues(instrument, market_convention, trade, confirmation, clearing_record,
                                            as_of, target.leg_id, calendar)
    report = ForwardValidationReport(tuple(issues))
    if strict:
        report.raise_for_invalid()
    return report


def _market_convention_issues(instrument, convention, trade, confirmation, clearing_record, as_of, leg_id,
                              calendar=None):
    from .market_conventions import convention_for, market_convention

    try:
        referenced = convention_for(instrument)
    except ForwardValidationError as error:
        return [_issue("structural", str(error), kind=IssueKind.CONFLICTING_RECORD, leg_id=leg_id)]
    chosen = market_convention(convention) if convention is not None else referenced
    if chosen is None:
        return []
    found = []
    if referenced is not None and referenced.convention_id != chosen.convention_id:
        found.append(_issue("structural", f"The forward references {referenced.convention_id}, not "
                                          f"{chosen.convention_id}", kind=IssueKind.CONFLICTING_RECORD,
                            leg_id=leg_id))
    return found + list(chosen.issues(instrument, trade=trade, confirmation=confirmation,
                                      clearing_record=clearing_record, as_of=as_of, leg_id=leg_id,
                                      calendar=calendar))


def _settled(values) -> tuple[tuple[str, datetime | None], ...]:
    """Settled names, each with the time it settled when known."""
    if isinstance(values, Mapping):
        return tuple(sorted(values.items(), key=lambda pair: pair[0]))
    return tuple((name, None) for name in values)


def _run(category, check, target):
    try:
        produced = check(target)
        return [i if i.leg_id or not target.leg_id else replace(i, leg_id=target.leg_id) for i in produced or ()]
    except _CAUGHT as exc:
        return [issue_from_error(exc, category, leg_id=target.leg_id)]
