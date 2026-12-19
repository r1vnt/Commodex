"""Offline quality gate for immutable instrument definitions and incoming mappings.

The default checks all local rules, reporting pending dependencies. Complete
validation also requires evidence for every mandatory external dependency.
"""
from collections.abc import Mapping
from dataclasses import replace
from decimal import Decimal

from pint.errors import PintError

from ...core.calendar.exceptions import CommodityCalendarError
from ...core.conventions.contract.enums import ExerciseMethod, ExerciseStyle
from ...core.conventions.exceptions import CommodexError
from ...core.units.currencies import resolve_currency
from ...core.units.exceptions import CommodityUnitError
from ...core.units.registry import parse_unit
from . import (
    capabilities, composition, constraints, dependencies, exposure, legs,
    notional, obligations, observations, optionality, quantity, references,
    settlement, underlying,
)
from .base import BaseInstrument, CompositeInstrument
from .context import InstrumentContext, InstrumentResolutionContext
from .enums import InstrumentCapability, InstrumentType, ValidationLevel, ValidationMode, ValidationSeverity
from .identifiers import validate_instrument_id
from .metadata import is_effective, known_from
from .normalisation import normalise_instrument, normalise_terms
from .terms import _TERM_CLASSES
from .types import (
    InstrumentExposure, InstrumentTerms, InstrumentValidationIssue, InstrumentValidationResult,
)


class _Report:
    def __init__(self, level, instrument=None):
        self.level = ValidationLevel(level)
        self.instrument_id = getattr(instrument, "instrument_id", None)
        self.issues = []
        self.missing = []

    def error(self, code, message, path, *, cause=None):
        self.issues.append(InstrumentValidationIssue(
            code=code, message=message, field_path=path, instrument_id=self.instrument_id, cause=cause,
        ))

    def merge(self, result, prefix=None):
        for issue in result.issues:
            path = issue.field_path
            if prefix:
                path = f"{prefix}.{path}" if path else prefix
            self.issues.append(replace(issue, field_path=path, instrument_id=issue.instrument_id or self.instrument_id))
        self.missing.extend(result.unresolved_dependencies)

    def run(self, path, check, *args, **kwargs):
        try:
            value = check(*args, **kwargs)
        except (ValueError, TypeError, LookupError, ArithmeticError, PintError,
                CommodityUnitError, CommodityCalendarError, CommodexError) as exc:
            self.error("INVALID_" + path.upper().replace(".", "_"), str(exc) or type(exc).__name__, path, cause=exc)
            return None
        if isinstance(value, InstrumentValidationResult):
            self.merge(value)
        return value

    def decode(self, path, decoder, data):
        # Nested model codecs expect mappings and may call .get on malformed input.
        try:
            return self.run(path, decoder, data)
        except AttributeError as exc:
            self.error("INVALID_STRUCTURE", f"Malformed nested field ({exc})", path, cause=exc)
            return None

    def finish(self, raise_on_error):
        result = InstrumentValidationResult(
            is_valid=not any(i.severity is ValidationSeverity.ERROR for i in self.issues),
            instrument_id=self.instrument_id, issues=tuple(self.issues),
            validation_level=self.level, unresolved_dependencies=tuple(dict.fromkeys(self.missing)),
        )
        if raise_on_error:
            result.raise_for_errors()
        return result


def validate_quantity(target, *, expected_unit=None, raise_on_error=False):
    report = _Report(ValidationLevel.DIMENSIONAL, target)
    model = report.run("quantity", quantity._unwrap_quantity, target)
    if model is not None:
        report.run("quantity", quantity.validate_quantity, model)
        unit = getattr(model, "unit", None)
        if unit:
            report.run("quantity.unit", parse_unit, unit)
        if expected_unit:
            report.run("quantity", quantity.validate_quantity_dimensions, model, expected_unit)
        amount = getattr(model, "quantity", None)
        if isinstance(amount, Decimal) and amount < 0:
            report.error("NEGATIVE_QUANTITY", "Contract quantity must be unsigned", "quantity")
        multiplier = getattr(model, "multiplier", None)
        if multiplier is not None and multiplier <= 0:
            report.error("INVALID_MULTIPLIER", "Multiplier must be positive", "quantity.multiplier")
        multiplier_unit = getattr(model, "parameters", {}).get("multiplier_unit")
        if multiplier_unit and unit:
            report.run("multiplier", quantity.validate_quantity_dimensions, model, multiplier_unit)
    return report.finish(raise_on_error)


def validate_exposure(target, *, expected_unit=None, raise_on_error=False):
    report = _Report(ValidationLevel.DIMENSIONAL)
    if not isinstance(target, InstrumentExposure):
        report.error("INVALID_EXPOSURE", "Expected an InstrumentExposure", "exposure")
    else:
        report.run("exposure.type", exposure.ExposureType, target.exposure_type)
        report.run("exposure.underlying", underlying.validate_underlying, target.underlying_reference)
        if target.currency:
            report.run("exposure.currency", resolve_currency, target.currency)
        if target.unit:
            unit = report.run("exposure.unit", parse_unit, target.unit)
            if expected_unit and unit is not None:
                expected = report.run("expected_unit", parse_unit, expected_unit)
                if expected is not None and unit.dimensionality != expected.dimensionality:
                    report.error("INCOMPATIBLE_EXPOSURE_UNIT", "Exposure dimensions differ", "exposure.unit")
        elif expected_unit:
            report.error("MISSING_EXPOSURE_UNIT", "Expected a unit for this exposure", "exposure.unit")
    return report.finish(raise_on_error)


def validate_notional(target, *, max_contractual_notional=None, raise_on_error=False):
    report = _Report(ValidationLevel.ECONOMIC)
    report.run("notional", notional.validate_notional, target, max_contractual_notional=max_contractual_notional)
    if getattr(target, "currency", None):
        report.run("notional.currency", resolve_currency, target.currency)
    return report.finish(raise_on_error)


def validate_constraints(target, *, raise_on_error=False):
    report = _Report(ValidationLevel.ECONOMIC, target)
    items = report.run("constraints", constraints._extract_constraints, target)
    if items:
        for item in items:
            report.run("constraint", constraints.validate_constraint, item)
        report.issues.extend(report.run("constraints", constraints.detect_incompatible_constraints, items) or ())
    return report.finish(raise_on_error)


def validate_legs(target, *, raise_on_error=False):
    report = _Report(ValidationLevel.COMPOSITION, target)
    items = report.run("legs", legs.get_legs, target) or ()
    report.run("legs", legs.validate_leg_compatibility, items)
    for leg in items:
        if leg.quantity:
            report.merge(validate_quantity(leg.quantity), f"legs.{leg.leg_id}")
        if leg.child_legs:
            report.merge(validate_legs(leg.child_legs), f"legs.{leg.leg_id}")
    return report.finish(raise_on_error)


def validate_composition(target, *, require_compatible_dimensions=False, raise_on_error=False):
    report = _Report(ValidationLevel.COMPOSITION, target)
    report.run("composition", composition.validate_composition, target,
               require_compatible_dimensions=require_compatible_dimensions)
    return report.finish(raise_on_error)


def validate_capabilities(target, *, instrument=None, raise_on_error=False):
    if isinstance(target, BaseInstrument):
        instrument = target
    report = _Report(ValidationLevel.CAPABILITY, instrument)
    report.run("capabilities", capabilities.validate_capabilities, target, instrument=instrument)
    return report.finish(raise_on_error)


def validate_optionality(target, *, raise_on_error=False):
    report = _Report(ValidationLevel.ECONOMIC, target)
    report.run("optionality", optionality.validate_optionality, target)
    if isinstance(target, BaseInstrument):
        section = target.terms.optionality
        rights = (*target.terms.optionalities, *getattr(section, "optionalities", ()))
        if target.instrument_type == InstrumentType.OPTION and not (rights or getattr(section, "exercise_style", None)):
            report.error("MISSING_EXERCISE", "Option requires an exercise rule", "terms.optionality")
    else:
        section, rights = None, (target,)
    for right in (*rights, section):
        if getattr(right, "exercise_style", None):
            report.run("exercise_style", ExerciseStyle, right.exercise_style.lower())
        if getattr(right, "exercise_method", None):
            report.run("exercise_method", ExerciseMethod, right.exercise_method.lower())
        if getattr(right, "optionality_type", None) == "financial_exercise" and not (
            right.exercise_style or right.exercise_rule_reference or getattr(section, "exercise_style", None)
        ):
            report.error("MISSING_EXERCISE", "Financial exercise requires a style or rule", "exercise_style")
    return report.finish(raise_on_error)


def validate_settlement(target, *, raise_on_error=False):
    report = _Report(ValidationLevel.ECONOMIC, target)
    report.run("settlement", settlement.validate_settlement_compatibility, target)
    if isinstance(target, BaseInstrument):
        report.run("settlement", _settlement_terms, report, target.terms)
    return report.finish(raise_on_error)


def validate_dependencies(target, *, mode=ValidationMode.STRUCTURAL, context=None, providers=None,
                          include_transitive=True, raise_on_error=False):
    report = _Report(mode, target)
    report.run("dependencies", dependencies.validate_dependencies, target, mode=mode, context=context,
               providers=providers, include_transitive=include_transitive)
    return report.finish(raise_on_error)


def validate_references(target, *, context=None, require_version=False, raise_on_error=False):
    report = _Report(ValidationLevel.REFERENTIAL, target)
    if isinstance(target, BaseInstrument):
        refs = (*target.underlying_references, *getattr(target.terms.underlying, "underlying_references", ()))
        if not refs and not any(leg.underlying_references or leg.instrument_reference for leg in target.terms.legs):
            if target.instrument_type == InstrumentType.OPTION or InstrumentCapability.HAS_UNDERLYING in target.capabilities:
                report.error("MISSING_UNDERLYING", "A mandatory underlying is missing", "underlying_references")
        for ref in refs:
            if ref.instrument_id == target.instrument_id:
                report.error("CIRCULAR_UNDERLYING", "Instrument references itself", "underlying_references")
            report.run("underlying", underlying.validate_underlying, ref)
            report.run("underlying", underlying.validate_underlying_compatibility, target, ref)
        items = (target.specification_reference, target.get_lifecycle_reference(),
                 *target.get_calendar_references(), *target.get_convention_references(), *refs)
    else:
        items = target if isinstance(target, (list, tuple)) else (target,)
    for item in items:
        if item is not None:
            report.run("reference", references.validate_reference, item, context=context, require_version=require_version)
    return report.finish(raise_on_error)


def _dimensions(report, terms):
    q = terms.quantity or terms.quantity_definition
    price = terms.pricing
    currencies = terms.currency_terms
    sd = terms.settlement_definition or terms.settlement
    quote = getattr(price, "currency", None) or getattr(currencies, "quotation_currency", None)
    settle = getattr(sd, "settlement_currency", None) or getattr(currencies, "settlement_currency", None)
    contract = getattr(currencies, "contract_currency", None) or terms.currency
    codes = set()
    for cur in (quote, settle, contract, getattr(currencies, "payment_currency", None),
                getattr(terms.payment, "payment_currency", None)):
        if cur:
            resolved = report.run("currency", resolve_currency, str(getattr(cur, "code", cur)))
            if resolved is not None:
                codes.add(resolved.code)
    if len(codes) > 1 and not (getattr(currencies, "fx_reference_id", None) or terms.parameters.get("fx_reference")):
        report.error("MISSING_FX_RULE", "Different contractual currencies require an FX rule", "currency_terms")
    if q:
        report.merge(validate_quantity(q))
        other = terms.quantity_definition or getattr(q, "quantity_definition", None)
        if other and q is not other:
            report.merge(validate_quantity(other, expected_unit=getattr(q, "unit", None)))
            multiplier = getattr(q, "multiplier", None)
            if multiplier is not None and other.multiplier not in (None, multiplier):
                report.error("INCOMPATIBLE_MULTIPLIER", "Conflicting quantity multipliers", "quantity.multiplier")
    if price and price.quotation_unit:
        unit = report.run("quotation_unit", parse_unit, price.quotation_unit)
        if unit is None:
            return
        dims = unit.dimensionality
        monetary = [d for d in dims if d.startswith("[currency_")]
        if monetary and quote and f"[currency_{quote}]" not in monetary:
            report.error("QUOTATION_CURRENCY", "Quotation currency conflicts with unit", "pricing.currency")
        if getattr(q, "unit", None) and monetary and getattr(q, "quantity_type", None) in (None, "fixed"):
            physical = report.run("quantity.unit", parse_unit, q.unit)
            if physical is not None and (unit * physical).dimensionality != {monetary[0]: 1}:
                if (unit * physical * parse_unit("hour")).dimensionality == {monetary[0]: 1} and (
                    getattr(q, "basis", None) in ("rate", "rate_based") or terms.delivery is not None
                ):
                    return
                report.error("INCOMPATIBLE_QUOTATION", "Price denominator conflicts with quantity", "pricing.quotation_unit")


def _economic(report, terms):
    q = terms.quantity or terms.quantity_definition
    if getattr(q, "quantity_type", None) == "fixed" and q.quantity is None and not q.quantity_definition:
        report.error("MISSING_QUANTITY", "Fixed quantity requires an amount", "quantity")
    for params in (terms.parameters, getattr(q, "parameters", {})):
        low, high = params.get("minimum_quantity"), params.get("maximum_quantity")
        if low is not None and high is not None and Decimal(str(low)) > Decimal(str(high)):
            report.error("QUANTITY_LIMITS", "Minimum exceeds maximum quantity", "quantity")
    price = terms.pricing
    if price and price.price_type == "fixed" and price.fixed_price is None:
        report.error("MISSING_PRICE", "Fixed pricing requires a price", "pricing.fixed_price")
    if price and price.fixed_price is not None and price.fixed_price < 0 and price.parameters.get("allow_negative") is False:
        report.error("NEGATIVE_PRICE", "Negative price prohibited by contract", "pricing.fixed_price")
    if terms.notional_definition:
        report.merge(validate_notional(terms.notional_definition))
    if terms.constraints:
        report.merge(validate_constraints(terms.constraints))
    report.run("settlement", _settlement_terms, report, terms)


def _settlement_terms(report, terms):
    physical = any(o.obligation_type in ("physical", "physical_delivery") for o in terms.obligations)
    for section in (terms, terms.settlement_definition, terms.settlement):
        if section is None:
            continue
        method = getattr(section, "settlement_method", None) or section.parameters.get("settlement_method")
        if method:
            physical |= settlement._coerce_settlement_method(method) in settlement._PHYSICAL_METHODS
        outcomes = section.parameters.get("settlement_outcomes", ())
        for outcome in (outcomes,) if isinstance(outcomes, str) else outcomes:
            physical |= settlement.SettlementOutcome(outcome) == settlement.SettlementOutcome.PHYSICAL_DELIVERY
    if physical and not (terms.delivery and any((
        terms.delivery.delivery_mechanism, terms.delivery.location_reference,
        terms.delivery.delivery_start, terms.delivery.delivery_end, terms.delivery.parameters,
    ))):
        report.error("MISSING_DELIVERY_TERMS", "Physical discharge requires delivery terms", "delivery")


def _temporal(report, terms):
    lifecycle = terms.lifecycle
    start = terms.effective_date or getattr(lifecycle, "effective_date", None)
    end = terms.maturity_date or getattr(lifecycle, "maturity_date", None)
    expiry = getattr(lifecycle, "expiry_date", None)
    if start and end and start > end:
        report.error("INVALID_PERIOD", "Maturity precedes effectiveness", "maturity_date")
    if expiry and ((start and expiry < start) or (end and expiry > end)):
        report.error("INVALID_EXPIRY", "Expiry outside contractual period", "lifecycle.expiry_date")
    for field in ("effective_date", "maturity_date"):
        if getattr(terms, field) and getattr(lifecycle, field, None) not in (None, getattr(terms, field)):
            report.error("CONFLICTING_DATE", f"Lifecycle conflicts with {field}", field)


def validate_terms(terms, *, level=ValidationLevel.CONTEXTUAL, raise_on_error=False):
    report = _Report(level)
    if not isinstance(terms, InstrumentTerms):
        terms = report.decode("terms", normalise_terms, terms)
    if terms is not None:
        for name, cls in _TERM_CLASSES.items():
            value = getattr(terms, name)
            if name == "quantity" and isinstance(value, quantity.BaseQuantityModel):
                continue
            if value is not None and not isinstance(value, cls):
                report.error("INVALID_TERM_TYPE", f"Expected {cls.__name__}", name)
        if report.issues:
            return report.finish(raise_on_error)
        if report.level in (ValidationLevel.DIMENSIONAL, ValidationLevel.CONTEXTUAL, ValidationLevel.COMPLETE):
            report.run("dimensions", _dimensions, report, terms)
        if report.level in (ValidationLevel.TEMPORAL, ValidationLevel.LIFECYCLE, ValidationLevel.CONTEXTUAL, ValidationLevel.COMPLETE):
            report.run("dates", _temporal, report, terms)
        if report.level in (ValidationLevel.ECONOMIC, ValidationLevel.CONTEXTUAL, ValidationLevel.COMPLETE):
            report.run("economic", _economic, report, terms)
    return report.finish(raise_on_error)


def _lifecycle(report, instrument, schedule, state):
    from ..lifecycle.validation import validate_lifecycle
    from ..lifecycle.state import validate_state
    from ..lifecycle.state.types import InstrumentState

    for item in (instrument.get_lifecycle_reference(), schedule, state):
        if getattr(item, "instrument_id", None) not in (None, instrument.instrument_id):
            report.error("LIFECYCLE_ID", "Lifecycle belongs to another instrument", "lifecycle")
        version = instrument.specification_reference.version
        if version and getattr(item, "specification_version", None) not in (None, version):
            report.error("LIFECYCLE_VERSION", "Lifecycle specification version differs", "lifecycle")
    if schedule is not None:
        report.run("schedule", validate_lifecycle, schedule, require_completed_prerequisites=False)
    if state is not None:
        if isinstance(state, InstrumentState):
            report.run("state", validate_state, state)
        else:
            report.error("INVALID_STATE", "Expected InstrumentState", "state")


def _context(report, instrument, context):
    metadata = instrument.metadata
    if metadata:
        if context.effective_date and not is_effective(metadata, context.effective_date):
            report.error("METADATA_OUTSIDE_PERIOD", "Metadata outside its effective period", "metadata")
        if not context.is_known_at_cutoff(recorded_at=known_from(metadata)):
            report.error("METADATA_NOT_KNOWN", "Metadata unavailable at knowledge cutoff", "metadata")
    for field in ("instrument_id", "product_id", "contract_id"):
        expected = getattr(context, field, None)
        if expected and expected != getattr(instrument, field):
            report.error("CONTEXT_MISMATCH", f"Context specifies a different {field}", field)
    ref = instrument.specification_reference
    if context.specification_version and ref.version and context.specification_version != ref.version:
        report.error("SPECIFICATION_VERSION", "Incompatible specification version", "specification_reference")
    terms = instrument.terms
    for field, value in (
        ("lifecycle_reference", instrument.get_lifecycle_reference()),
        ("quantity_definition", terms.quantity_definition or terms.quantity),
        ("settlement_definition", terms.settlement_definition or terms.settlement),
    ):
        if getattr(context, "require_" + field, False) and value is None:
            report.error("REQUIRED_BY_CONTEXT", f"Missing {field}", field)
    if not getattr(context, "allow_custom_capabilities", True) and InstrumentCapability.CUSTOM in instrument.capabilities:
        report.error("CUSTOM_CAPABILITY", "Context excludes custom capabilities", "capabilities")


def validate_instrument(instrument, *, level=None, context=None, providers=None, schedule=None,
                        state=None, raise_on_error=False) -> InstrumentValidationResult:
    """Validate one instrument. Focused levels include structural checks.

    Contextual (default) runs all local checks. A validation context can
    select a different default mode. Only complete requires external data.
    """
    level = ValidationLevel(level or getattr(context, "mode", ValidationLevel.CONTEXTUAL))
    report = _Report(level)
    if isinstance(instrument, Mapping):
        if not instrument.get("instrument_id"):
            report.error("MISSING_INSTRUMENT_ID", "Instrument identifier required", "instrument_id")
            return report.finish(raise_on_error)
        normalised = report.decode("instrument", normalise_instrument, instrument)
        if normalised is None:
            return report.finish(raise_on_error)
        instrument = normalised.instrument
    if not isinstance(instrument, BaseInstrument):
        report.error("INVALID_INSTRUMENT", "Expected a BaseInstrument or its mapping", "instrument")
        return report.finish(raise_on_error)
    report.instrument_id = instrument.instrument_id
    if context is not None and not isinstance(context, InstrumentContext):
        report.error("INVALID_CONTEXT", "Expected an InstrumentContext", "context")
        return report.finish(raise_on_error)
    report.run("instrument_id", validate_instrument_id, instrument.instrument_id)
    report.run("instrument", instrument.validate)
    terms = instrument.terms
    report.merge(validate_terms(terms, level=level), "terms")
    if any(issue.code == "INVALID_TERM_TYPE" for issue in report.issues):
        return report.finish(raise_on_error)
    full = level in (ValidationLevel.CONTEXTUAL, ValidationLevel.COMPLETE)
    if full or level == ValidationLevel.REFERENTIAL:
        report.run("references", validate_references, instrument, context=context)
        mode = ValidationMode.COMPLETE if level == ValidationLevel.COMPLETE else ValidationMode.STRUCTURAL
        report.run("dependencies", validate_dependencies, instrument, mode=mode, context=context, providers=providers)
    if full or level == ValidationLevel.ECONOMIC:
        if terms.settlement_definition or terms.settlement or "settlement_method" in terms.parameters:
            report.run("settlement", settlement.validate_settlement_compatibility, instrument)
        if terms.obligations:
            report.run("obligations", obligations.validate_obligation_requirements, instrument)
        if terms.observation_requirements:
            report.run("observations", observations.validate_observation_requirements, instrument)
        if terms.optionalities or terms.optionality or instrument.instrument_type == InstrumentType.OPTION:
            report.run("optionality", validate_optionality, instrument)
    if full or level == ValidationLevel.LIFECYCLE:
        report.run("lifecycle", _lifecycle, report, instrument, schedule, state)
    if full or level == ValidationLevel.CAPABILITY:
        report.run("capabilities", validate_capabilities, instrument)
    if full and context is not None:
        report.run("context", _context, report, instrument, context)
    if full or level == ValidationLevel.COMPOSITION:
        if terms.legs:
            report.run("legs", validate_legs, terms.legs)
        if isinstance(instrument, CompositeInstrument):
            report.run("composition", validate_composition, instrument)
    if isinstance(instrument, CompositeInstrument):
        child_context = context
        if isinstance(context, InstrumentResolutionContext):
            child_context = replace(context, instrument_id=None, product_id=None,
                                    contract_id=None, specification_version=None)
        elif context is not None:
            child_context = replace(context, specification_version=None)
        for index, child in enumerate(instrument.components):
            report.merge(validate_instrument(child, level=level, providers=providers, context=child_context),
                         f"components[{index}]")
    return report.finish(raise_on_error)


def validate_complete(instrument, **kwargs) -> InstrumentValidationResult:
    """Reject unresolved mandatory dependencies alongside local errors."""
    return validate_instrument(instrument, level=ValidationLevel.COMPLETE, **kwargs)


__all__ = [
    "InstrumentValidationIssue", "InstrumentValidationResult", "ValidationLevel",
    "validate_instrument", "validate_terms", "validate_legs", "validate_references",
    "validate_dependencies", "validate_quantity", "validate_exposure", "validate_notional",
    "validate_settlement", "validate_optionality", "validate_constraints", "validate_composition",
    "validate_capabilities", "validate_complete",
]
