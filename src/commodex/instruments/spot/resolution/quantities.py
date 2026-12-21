"""Reconcile like-stage evidence before applying explicit payable rules."""

from dataclasses import dataclass
from decimal import Decimal

from ....core.units import Q_
from ...base.types import InstrumentQuantity
from ..exceptions import SpotValidationError
from ..quantities import MeasurementPolicy, PayableQuantityRule, QuantityObservation, QuantityStage, reconcile_measurements
from ..quantities.measured import known_at
from ..quantities.measurement import MeasurementResolution


@dataclass(frozen=True, slots=True)
class SpotQuantities:
    contracted: InstrumentQuantity
    measurements: tuple[MeasurementResolution, ...]
    payable: Decimal | QuantityObservation | None

    def selected(self, stage):
        return next((r.selected for r in self.measurements if r.selected and r.selected.quantity_stage == stage), None)


def resolve_quantities(instrument, contract, records, cutoff, policy, rule, *, instalment=False):
    definition = instrument.get_quantity_definition()
    if rule is not None and not isinstance(rule, PayableQuantityRule):
        raise TypeError("Supply a payable quantity rule")
    if policy is not None and not isinstance(policy, MeasurementPolicy):
        raise TypeError("Supply a measurement policy")
    if not definition.unit:
        raise SpotValidationError("Missing contractual quantity unit")
    if definition.basis and instrument.quantity_terms.basis not in (None, definition.basis):
        raise SpotValidationError("Conflicting quantity bases")
    Q_(1, definition.unit)
    groups = {}
    for item in records:
        if not isinstance(item, QuantityObservation):
            raise TypeError("Expected quantity observations")
        if cutoff is None or known_at(item) > cutoff:
            continue
        if item.commodity and item.commodity != instrument.commodity.commodity_id:
            raise SpotValidationError("Measurement belongs to another commodity")
        groups.setdefault(item.quantity_stage, []).append(item)
    results = tuple(reconcile_measurements(groups[stage], unit=groups[stage][0].unit, as_of=cutoff,
                                           policy=policy or MeasurementPolicy()) for stage in sorted(groups))
    amounts = SpotQuantities(definition, results, None)
    if rule:
        source = amounts.selected(rule.source_stage)
        payable = rule.apply(source) if source else None
    elif QuantityStage.PAYABLE in groups:
        payable = amounts.selected(QuantityStage.PAYABLE)
    elif not instalment and (definition.basis == "fixed" or instrument.quantity_terms.basis == "fixed"):
        payable = contract.quantity if contract else definition.quantity
    else:
        payable = None
    return SpotQuantities(definition, results, payable)
