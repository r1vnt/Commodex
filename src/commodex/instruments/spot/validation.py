"""Spot quality gates. An open requirement or observed failure does not invalidate a definition."""

from dataclasses import dataclass
from datetime import date

from pint.errors import PintError

from ...core.units import Q_
from ...core.units.currencies import resolve_currency
from ..base.exceptions import CommodexError
from ..base.metadata import is_effective, known_from
from ..specifications.base import ProductSpecification
from ..specifications.quotation.tick_tables import TickContext
from ..specifications.types import SpecificationContext
from . import exceptions as errors
from .base import SpotInstrument, SpotTrade
from .context import SpotContext
from .contracts import CertificateTransfer, SpotContract
from .conventions import SpotConvention
from .delivery.failures import DeliveryFailure
from .enums import SettlementMethod, SpotContractType
from .quantities.measured import QuantityObservation, known_at
from .quantities.tolerances import SpotTolerance
from .resolution.engine import resolve_spot_specification
from .results import ResolvedSpotInstrument, SpotDiagnostic, SpotResolutionStatus


@dataclass(frozen=True, slots=True)
class SpotValidationReport:
    """Completeness concerns evidence. Reported breaches remain independently visible."""

    errors: tuple[SpotDiagnostic, ...] = ()
    missing_inputs: tuple[SpotDiagnostic, ...] = ()
    breaches: tuple[SpotDiagnostic, ...] = ()
    disputes: tuple[SpotDiagnostic, ...] = ()
    operational_issues: tuple[SpotDiagnostic, ...] = ()

    @property
    def is_valid(self):
        return not self.errors

    @property
    def is_complete(self):
        return self.is_valid and not self.missing_inputs and not self.disputes


def validate_specification(instrument, specification, *, context=None, location_registry=None,
                           reference_price=None):
    """Check supplied typed product sections without equating lots with physical units."""
    if not isinstance(specification, ProductSpecification):
        raise errors.InvalidSpotContractError("Expected a product specification")
    spec = specification
    ref = instrument.specification
    day = instrument.trade_date
    cutoff = context.as_of.value if context and context.as_of else None
    if spec.commodity_id != instrument.commodity.commodity_id:
        raise errors.UnsupportedSpotCommodityError("Commodity differs from product specification")
    if (spec.instrument_type != "spot" or spec.specification_id != ref.specification_id
            or instrument.product_id not in (None, spec.product_id)
            or ref.version not in (None, spec.version) or not spec.is_effective(day, as_of=cutoff)):
        raise errors.InvalidSpotContractError("Inapplicable spot product or specification version")
    if context and (context.specification_version not in (None, spec.version)
                    or context.pinned_versions.get(ref.specification_id) not in (None, spec.version)):
        raise errors.InvalidSpotContractError("Conflicting historical specification pin")
    delivery = instrument.delivery_terms
    grade = getattr(spec.quality, "grade", None)
    if grade is not None:
        selected = delivery.grade_reference
        if (grade.commodity_id != spec.commodity_id or not grade.effective_period.contains(day)
                or selected and (selected.grade_id != grade.grade_id or selected.version not in (None, grade.version))):
            raise errors.IncompatibleCommodityGradeError("Ineligible commodity grade or version")
    locations = getattr(spec.delivery, "eligible_locations", None)
    if locations is not None:
        point = delivery.location_reference
        if point is None or location_registry is None:
            raise errors.MissingSpotInputError("Delivery point and location registry required")
        scope = SpecificationContext(commodity_id=spec.commodity_id, product_id=spec.product_id,
                                     contract_id=instrument.contract_id, effective_date=day, as_of=cutoff)
        if not locations.is_eligible(point.location_id, location_registry, scope):
            raise errors.InvalidDeliveryTermsError("Ineligible delivery location")
    limits = getattr(spec.quantity, "delivery_limits", None)
    quantity = instrument.get_quantity_definition()
    if limits and quantity.quantity is not None:
        try:
            amount = Q_(quantity.quantity, quantity.unit).to(limits.unit)
            if limits.maximum_contractual_quantity is not None and amount.magnitude > limits.maximum_contractual_quantity:
                raise errors.InvalidQuantityTermsError("Contract exceeds maximum physical quantity")
            if quantity.basis == "nominated":
                limits.validate(amount)
        except errors.InvalidQuantityTermsError:
            raise
        except (TypeError, ValueError, PintError) as exc:
            raise errors.InvalidQuantityTermsError(str(exc)) from exc
    quote = getattr(spec.quotation, "price_unit", None)
    pricing = instrument.pricing_terms
    if quote:
        if pricing.quote_unit is None or pricing.currency != quote.currency or pricing.quote_unit.unit != quote.unit:
            raise errors.InvalidPricingTermsError("Price unit differs from specification")
        if pricing.fixed_price is not None and spec.quotation.bounds:
            try:
                spec.quotation.bounds.validate(pricing.fixed_price, context=TickContext(effective_date=day),
                                               reference_price=reference_price)
            except ValueError as exc:
                if reference_price is None and "reference price" in str(exc):
                    raise errors.MissingSpotInputError(str(exc)) from exc
                raise errors.InvalidPricingTermsError(str(exc)) from exc


def _monetary(instrument, result):
    pricing = instrument.pricing_terms
    for currency in (pricing.currency, instrument.settlement_terms.settlement_currency,
                     instrument.payment_terms and instrument.payment_terms.payment_currency):
        if currency is not None:
            resolve_currency(currency)
    if not pricing.currency or not pricing.quotation_unit:
        raise errors.InvalidPricingTermsError("Supply quotation currency and unit")
    if pricing.fixed_price is not None and not pricing.fixed_price.is_finite():
        raise errors.InvalidPricingTermsError("Non-finite contractual price")
    quantity = instrument.get_quantity_definition()
    unit = quantity.unit
    if result and result.quantities and hasattr(result.quantities.payable, "unit"):
        unit = result.quantities.payable.unit
    elif quantity.basis not in (None, "fixed", "payable"):
        return  # Measurement and payable dimensions may differ until conversion.
    if unit:
        price = Q_(1, pricing.quote_unit.unit)
        (price * Q_(1, unit)).to(pricing.currency)


def _physical(instrument):
    quantity = instrument.get_quantity_definition()
    if quantity.quantity is not None and (not quantity.quantity.is_finite() or quantity.quantity < 0):
        raise errors.InvalidQuantityTermsError("Expected a finite unsigned quantity")
    if not quantity.unit:
        raise errors.InvalidQuantityTermsError("Missing quantity unit")
    Q_(1, quantity.unit)
    grade = instrument.delivery_terms.grade_reference
    if grade and grade.commodity_id not in (None, instrument.commodity.commodity_id):
        raise errors.IncompatibleCommodityGradeError("Grade belongs to another commodity")


def _settlement(instrument, result):
    method = instrument.settlement_terms.settlement_method
    if instrument.contract_type == SpotContractType.CERTIFICATE and method != SettlementMethod.REGISTRY_TRANSFER:
        raise errors.InvalidTransferReferenceError("Certificates require registry transfer")
    if instrument.contract_type == SpotContractType.WAREHOUSE_RECEIPT and method not in (
            SettlementMethod.TITLE_TRANSFER, SettlementMethod.WAREHOUSE_TRANSFER):
        raise errors.InvalidTransferReferenceError("Warehouse receipt requires title transfer")
    if result:
        for payment in result.payments:
            obligation = payment.obligation
            if (payment.contract.instrument != instrument or obligation.payer == obligation.receiver
                    or obligation.due_amount < 0):
                raise errors.InvalidSettlementTermsError("Inconsistent payment obligation")


def _environmental(contract, terms, day):
    if not contract or not isinstance(contract.transfer, CertificateTransfer):
        raise errors.InvalidTransferReferenceError("Supply a certificate transfer contract")
    if terms.registry_id != contract.transfer.registry_id:
        raise errors.InvalidTransferReferenceError("Registry differs from contractual transfer")
    if day is None:
        raise errors.MissingSpotInputError("Supply the applicable registry date")
    outcome = terms.eligibility_on(day)
    if outcome in ("unknown", "conditionally_eligible"):
        raise errors.MissingSpotInputError("Registry eligibility remains unconfirmed")
    if outcome != "eligible":
        raise errors.InvalidTransferReferenceError(f"Registry transfer is {outcome}")


def validate_spot(source, context: SpotContext | None = None, *, specification=None, location_registry=None,
                  environmental_terms=None, registry_date: date | None = None, reference_price=None,
                  tolerance=None, contracted=None, actual=None, strict=False, require_complete=False):
    """Validate a definition or inspect resolved evidence. Use strict for typed exceptions.

    Pass a resolution result to include missing observations, disputes and reported
    performance failures. No payment or delivery is inferred from a due date.
    """
    result = source if isinstance(source, ResolvedSpotInstrument) else None
    contract = result.source_contract if result else source if isinstance(source, SpotContract) else None
    if result:
        instrument = result.instrument or result.source_instrument
        if context is None:
            context = SpotContext(as_of=result.as_of)
    else:
        instrument = source.instrument if isinstance(source, (SpotTrade, SpotContract)) else source
    invalid, missing, breaches, disputes = [], [], [], []
    operational = []

    def check(stage, error, action):
        try:
            action()
        except errors.MissingSpotInputError as exc:
            if strict and require_complete:
                raise
            missing.append(SpotDiagnostic(stage=stage, message=str(exc), code=exc.default_code, severity="warning"))
        except (CommodexError, ValueError, TypeError, LookupError, ArithmeticError, PintError) as exc:
            problem = exc if isinstance(exc, errors.SpotError) else error(str(exc))
            if strict:
                if problem is exc:
                    raise
                raise problem from exc
            invalid.append(SpotDiagnostic(stage=stage, message=str(problem), code=problem.default_code, severity="error"))

    def structural():
        if not isinstance(instrument, SpotInstrument):
            raise errors.InvalidSpotContractError("Expected a spot definition, contract, execution or result")
        instrument.validate()

    def specification_checks():
        spec = specification
        if spec is None and context is not None:
            spec = resolve_spot_specification(instrument, context)
            if spec is None:
                raise errors.MissingSpotSpecificationError("Product specification unavailable")
        if spec is None or spec is instrument.specification:
            if require_complete:
                raise errors.MissingSpotSpecificationError("Supply the referenced product specification")
            return
        validate_specification(instrument, spec, context=context, location_registry=location_registry,
                               reference_price=reference_price)

    def temporal():
        metadata = instrument.metadata
        if metadata and not is_effective(metadata, instrument.trade_date):
            raise errors.InvalidSpotContractError("Definition outside its effective period")
        if context and context.as_of:
            if metadata and known_from(metadata) and known_from(metadata).value > context.as_of.value:
                raise errors.InvalidSpotContractError("Definition unavailable at knowledge time")
            if result and result.as_of and result.as_of > context.as_of.value:
                raise errors.InvalidSpotContractError("Resolution exceeds knowledge time")
            if contract and any(not rev.recorded_at or rev.recorded_at.value > context.as_of.value
                                for rev in contract.revisions):
                raise errors.InvalidSpotContractError("Amendment unavailable at knowledge time")
        if not result and (context or isinstance(instrument.conventions, SpotConvention)):
            dates = instrument.resolve_dates(context or SpotContext())
            if dates.is_spot is False:
                raise errors.UnsupportedSpotConventionError("Convention excludes spot classification")
            for message in dates.unresolved:
                if "outside" in message or "conflict" in message:
                    raise errors.InvalidDeliveryWindowError(message)
                raise errors.MissingSpotInputError(message)

    check("structural", errors.InvalidSpotContractError, structural)
    if isinstance(instrument, SpotInstrument):
        check("physical", errors.InvalidQuantityTermsError, lambda: _physical(instrument))
        check("pricing", errors.InvalidPricingTermsError, lambda: _monetary(instrument, result))
        check("temporal", errors.InvalidDeliveryWindowError, temporal)
        check("settlement", errors.InvalidSettlementTermsError, lambda: _settlement(instrument, result))
        check("specification", errors.InvalidSpotContractError, specification_checks)
        if environmental_terms is not None:
            check("environmental", errors.InvalidTransferReferenceError,
                  lambda: _environmental(contract, environmental_terms, registry_date))
        if tolerance is not None:
            def assess():
                if contracted is None or actual is None:
                    raise errors.MissingMeasurementError("Tolerance requires contracted and actual records")
                if not isinstance(tolerance, SpotTolerance) or not all(
                        isinstance(record, QuantityObservation) for record in (contracted, actual)):
                    raise errors.QuantityToleranceError("Expected a spot tolerance and quantity observations")
                if context and context.as_of and max(known_at(contracted), known_at(actual)) > context.as_of.value:
                    raise errors.MissingMeasurementError("Measurement unavailable at knowledge time")
                nominal = instrument.get_quantity_definition()
                if contracted.commodity not in (None, instrument.commodity.commodity_id):
                    raise errors.QuantityToleranceError("Measurement commodity differs from contract")
                if nominal.basis == "fixed" and contracted.convert_unit(nominal.unit).value != nominal.quantity:
                    raise errors.QuantityToleranceError("Tolerance baseline differs from contracted quantity")
                if not tolerance.evaluate(contracted, actual).within_tolerance:
                    issues = operational if tolerance.operational else breaches
                    issues.append(SpotDiagnostic(code="quantity_outside_tolerance", stage="quantity",
                                                 severity="warning", message="Reported quantity outside tolerance"))
            check("quantity", errors.QuantityToleranceError, assess)
    if result:
        for requirement, diagnostic in zip(result.unresolved_requirements, result.diagnostics):
            if requirement.status == SpotResolutionStatus.INVALID:
                invalid.append(diagnostic)
            elif requirement.status == SpotResolutionStatus.DISPUTED:
                disputes.append(diagnostic)
            else:
                missing.append(diagnostic)
        if result.settlement:
            for failure in result.settlement.failures:
                reason = DeliveryFailure(failure.event.payload["failure"])
                issues = operational if reason in (
                    DeliveryFailure.TRANSPORT_INTERRUPTION, DeliveryFailure.FORCE_MAJEURE_DECLARATION,
                    DeliveryFailure.CANCELLATION, DeliveryFailure.PARTIAL_DELIVERY,
                ) else breaches
                issues.append(SpotDiagnostic(code="delivery_failure", stage="delivery", severity="warning",
                                             message=reason.value, reference=failure.event.event_id))
    report = SpotValidationReport(tuple(invalid), tuple(missing), tuple(breaches), tuple(disputes), tuple(operational))
    if strict and report.errors:
        raise errors.InvalidSpotContractError(report.errors[0].message)
    if strict and require_complete and not report.is_complete:
        if result and result.unresolved_requirements:
            raise errors.missing_input_error(result.unresolved_requirements)
        raise errors.UnresolvedSpotInstrumentError("Outstanding spot inputs or disputes")
    return report
