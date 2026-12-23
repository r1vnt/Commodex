"""Actual physical outcomes from the context's delivery, nomination and measurement providers.

These are kept apart from the forward's original delivery requirement: they
never overwrite the contracted quantity. They feed resolution in three ways:

* a **metered** quantity basis takes its quantity from confirmed deliveries,
  or failing that from measurements published by the cutoff;
* a **nominated** quantity basis takes its quantity from active nominations;
* the delivered quantity (for outstanding delivery) comes from confirmed
  delivery records, or failing that from measurements.

Explicitly supplied inputs always take precedence over provider records.
Records for other instruments, records published after the cutoff, and
deliveries still awaiting confirmation or rejected are not counted as
delivered (unconfirmed quantities are reported separately).
"""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal

from ..enums import ForwardQuantityBasis
from ..exceptions import ForwardValidationError
from ..quantities.fixed import QuantityAmount
from ..results.diagnostics import Diagnostic

DEFAULT_DELIVERED_STATUSES = frozenset({"in_progress", "partial", "accepted", "partially_accepted", "shortfall",
                                        "excess", "completed"})
_NEVER_DELIVERED = {"rejected", "cancelled"}


def validate_delivered_statuses(statuses) -> frozenset[str]:
    """Delivery-record statuses that count as delivered; rejected and cancelled never can."""
    from ...lifecycle.delivery.types import DeliveryLifecycleStatus

    if isinstance(statuses, str):
        raise ForwardValidationError("Give delivered statuses as a collection")
    try:
        chosen = frozenset(DeliveryLifecycleStatus(s).value for s in statuses)
    except ValueError as exc:
        raise ForwardValidationError(f"Unknown delivery status: {exc}") from exc
    if not chosen or chosen & _NEVER_DELIVERED:
        raise ForwardValidationError("Delivered statuses must be non-empty and exclude rejected and cancelled")
    return chosen
_LIVE_NOMINATIONS = {"submitted", "confirmed", "partially_confirmed", "locked"}


@dataclass(frozen=True, slots=True, kw_only=True)
class DeliveryActuals:
    """Provider-reported outcomes in the contract unit; ``None`` means the provider reported nothing."""

    delivered: Decimal | None = None
    unconfirmed: Decimal | None = None
    nominated: Decimal | None = None
    measured: Decimal | None = None
    delivery_records: tuple = ()
    nominations: tuple = ()
    measurements: tuple = ()

    @property
    def reported(self) -> bool:
        return bool(self.delivery_records or self.nominations or self.measurements)


def _convert(value, unit: str, target: str) -> Decimal:
    amount = QuantityAmount(Decimal(str(value)), str(unit))
    try:
        return amount.to(target).magnitude
    except Exception as exc:  # incompatible dimensions must never be summed silently
        raise ForwardValidationError(f"Cannot express {unit} in the contract unit {target}") from exc


def _published_by(record, cutoff) -> bool:
    for name in ("published_at", "observed_at"):
        value = getattr(record, name, None)
        if value is not None:
            return value <= cutoff
    return True


def _sum(values) -> Decimal | None:
    values = list(values)
    return sum(values, Decimal(0)) if values else None


def gather_actuals(state) -> DeliveryActuals:
    contract, context = state.contract, state.context
    instrument = contract.instrument
    unit = instrument.get_quantity_definition().unit
    iid = str(instrument.instrument_id)
    records = nominations = measurements = ()
    if context.delivery_provider is not None:
        records = tuple(r for r in context.delivery_provider.get_delivery_records(instrument, context=context)
                        if str(r.instrument_id) == iid)
    if context.nomination_provider is not None:
        nominations = tuple(n for n in context.nomination_provider.get_nominations(instrument, context=context)
                            if str(n.instrument_id) == iid)
    if context.measurement_provider is not None:
        measurements = tuple(m for m in context.measurement_provider.get_measurements(instrument, context=context)
                             if _published_by(m, state.cutoff))
    counted = state.inputs.delivered_statuses or DEFAULT_DELIVERED_STATUSES
    delivered = _sum(_convert((r.accepted_quantity if r.accepted_quantity is not None
                               else r.quantity - r.rejected_quantity), r.quantity_unit, unit)
                     for r in records if str(r.status) in counted)
    unconfirmed = _sum(_convert(r.quantity, r.quantity_unit, unit) for r in records
                       if str(r.status) not in counted and str(r.status) not in _NEVER_DELIVERED)
    active = [n.active_nomination() for n in nominations]
    nominated = _sum(_convert(a.nominated_quantity, a.quantity_unit, unit) for a in active
                     if a is not None and str(a.status) in _LIVE_NOMINATIONS)
    measured = _sum(_convert(m.quantity.magnitude, m.quantity.units, unit) for m in measurements)
    return DeliveryActuals(delivered=delivered, unconfirmed=unconfirmed, nominated=nominated, measured=measured,
                           delivery_records=records, nominations=nominations, measurements=measurements)


def provider_quantity(state, actuals: DeliveryActuals) -> tuple[Decimal | None, str | None]:
    """The determined quantity a provider supplies for a metered or nominated basis, with its source."""
    contract = state.contract
    if state.inputs.quantity is not None or (contract.choices and contract.choices.quantity_range):
        return None, None
    basis = contract.instrument.get_quantity_definition().basis
    if basis == ForwardQuantityBasis.METERED:
        if actuals.delivered is not None:
            return actuals.delivered, "confirmed delivery records"
        if actuals.measured is not None:
            return actuals.measured, "measurements"
    if basis == ForwardQuantityBasis.NOMINATED and actuals.nominated is not None:
        return actuals.nominated, "active nominations"
    return None, None


def resolve_actuals(state) -> DeliveryActuals:
    actuals = gather_actuals(state)
    quantity, source = provider_quantity(state, actuals)
    state.provider_quantity = quantity
    if source is not None:
        state.diagnostics.append(Diagnostic(code="quantity_from_provider", component="quantities",
                                            leg_id=state.leg_id, message=f"Quantity {quantity} taken from {source}"))
    return actuals


__all__ = ["DEFAULT_DELIVERED_STATUSES", "DeliveryActuals", "gather_actuals", "provider_quantity", "resolve_actuals", "validate_delivered_statuses"]
