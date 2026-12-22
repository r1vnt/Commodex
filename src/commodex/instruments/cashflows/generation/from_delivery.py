"""Purchase consideration cashflows from physical delivery obligations.

Every delivery records the commodity transfer itself as a non-monetary
outcome, because the goods move whether or not the money is known yet. The
buyer-to-seller payment is:

* conditional until delivery is confirmed (with a required lifecycle event);
* unresolved while quantity or price is missing (each missing input becomes a
  required observation);
* quantity × price otherwise, through the context's consideration rounding
  when it has a rounding schedule, typed PROVISIONAL_PAYMENT for provisional
  deliveries.

Delivery details (commodity, location, delivery window, quantity unit) go into
the cashflow metadata.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import replace

from ..amounts import AnyCashFlowAmount, ConditionalAmount, KnownAmount, UnresolvedAmount, ZeroAmount
from ..base import CashFlow
from ..direction import direction_for_party, resolve_signed_obligation
from ..enums import CashFlowStatus, CashFlowType, EconomicPurpose
from ..identifiers import CommodityId, CurrencyCode, LocationId
from ..metadata import CashFlowMetadata, DateWindow
from .enums import CashFlowGenerationSource, NonMonetaryOutcomeKind
from .incremental import stable_cashflow_id
from .inputs import DeliveryObligationInput
from .result import NonMonetaryOutcome, RequiredLifecycleEvent
from .sources import ZERO, GenerationScope, SourceOutput, leg_id, obligation_id

__all__ = ["delivery_metadata", "generate_from_deliveries"]

_SOURCE = CashFlowGenerationSource.DELIVERY_OBLIGATION


def delivery_metadata(do: DeliveryObligationInput, scope: GenerationScope) -> CashFlowMetadata:
    """Standard metadata plus commodity, location, delivery window and quantity unit."""
    return replace(
        scope.metadata(_SOURCE, {"delivery_key": do.delivery_key, "quantity_unit": do.quantity_unit}),
        commodity_id=CommodityId(str(do.commodity_id)),
        delivery_location_id=LocationId(str(do.location_id)) if do.location_id is not None else None,
        delivery_period=(
            DateWindow(do.delivery_start, do.delivery_end)
            if do.delivery_start is not None and do.delivery_end is not None
            else None
        ),
    )


def generate_from_deliveries(deliveries: Iterable[DeliveryObligationInput], scope: GenerationScope) -> SourceOutput:
    """One consideration cashflow and one physical transfer record per delivery."""
    out = SourceOutput()
    schedule = scope.context.rounding_schedule
    for do in deliveries:
        cf_id = stable_cashflow_id(scope.instrument_id, _SOURCE, do.delivery_key, leg_id=do.leg_id)
        curr = CurrencyCode(str(do.currency))
        obl_id = obligation_id(do.obligation_id)
        persp = scope.perspective(do.buyer)

        out.non_monetary_outcomes.append(NonMonetaryOutcome(
            outcome_id=f"NM-DELIV-{do.delivery_key}",
            kind=NonMonetaryOutcomeKind.PHYSICAL_DELIVERY,
            source=_SOURCE,
            description=f"Physical delivery of {do.commodity_id} ({do.delivery_key})",
            quantity=do.delivered_quantity,
            unit=do.quantity_unit,
            related_obligation_id=obl_id,
            related_cashflow_id=cf_id,
        ))
        common = dict(
            cashflow_id=cf_id,
            instrument_id=scope.instrument_id,
            economic_purpose=EconomicPurpose.PURCHASE_CONSIDERATION,
            currency=curr,
            payment_date=do.payment_date,
            leg_id=leg_id(do.leg_id),
            obligation_id=obl_id,
            metadata=delivery_metadata(do, scope),
        )

        if not do.delivery_confirmed:
            out.required_lifecycle_events.append(RequiredLifecycleEvent(
                event_type="delivery_confirmation",
                source=_SOURCE,
                related_cashflow_id=cf_id,
                related_obligation_id=obl_id,
                description=f"Awaiting delivery confirmation for {do.delivery_key}",
            ))
            out.cashflows.append(CashFlow(
                **common,
                cashflow_type=do.cashflow_type,
                amount=ConditionalAmount(
                    currency=curr,
                    condition_expression=f"delivery_confirmed:{do.delivery_key}",
                    if_false_amount=ZeroAmount(currency=curr),
                    outstanding_inputs=("delivery_confirmation",),
                ),
                direction=direction_for_party(persp, payer=do.buyer, receiver=do.seller),
                payer=do.buyer,
                receiver=do.seller,
                status=CashFlowStatus.UNRESOLVED,
            ))
        elif do.delivered_quantity is None or do.unit_price is None:
            missing = list(do.missing_observations)
            if do.delivered_quantity is None and "delivered_quantity" not in missing:
                missing.append("delivered_quantity")
            if do.unit_price is None and "unit_price" not in missing:
                missing.append("unit_price")
            out.observe(missing, _SOURCE, cf_id, obl_id)
            out.cashflows.append(CashFlow(
                **common,
                cashflow_type=do.cashflow_type,
                amount=UnresolvedAmount(
                    currency=curr,
                    outstanding_inputs=tuple(missing),
                    unresolved_reason=f"Missing physical delivery inputs: {', '.join(missing)}",
                ),
                direction=direction_for_party(persp, payer=do.buyer, receiver=do.seller),
                payer=do.buyer,
                receiver=do.seller,
                status=CashFlowStatus.UNRESOLVED,
            ))
        else:
            if schedule is not None:
                gross = schedule.compute_consideration(do.delivered_quantity, do.unit_price, currency=curr).final_amount
            else:
                gross = do.delivered_quantity * do.unit_price
            obl = resolve_signed_obligation(gross, str(curr), nominal_payer=do.buyer, nominal_receiver=do.seller)
            amount: AnyCashFlowAmount = (
                ZeroAmount(currency=curr) if obl.magnitude == ZERO else KnownAmount(value=obl.magnitude, currency=curr)
            )
            out.cashflows.append(CashFlow(
                **common,
                cashflow_type=CashFlowType.PROVISIONAL_PAYMENT if do.is_provisional else do.cashflow_type,
                amount=amount,
                direction=obl.direction_for(persp),
                payer=obl.payer,
                receiver=obl.receiver,
                status=CashFlowStatus.PROVISIONAL if do.is_provisional else CashFlowStatus.CONFIRMED,
            ))
    return out
