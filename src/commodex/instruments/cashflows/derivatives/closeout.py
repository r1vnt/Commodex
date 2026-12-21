"""Closeout and early-termination cashflows accepting explicit external valuations (no model valuation)."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, field, replace
from datetime import date, datetime
from decimal import Decimal
from enum import StrEnum

from ...specifications.identifiers import _text
from ..amounts import AmountPrecisionPolicy, AmountProvenance, KnownAmount, ZeroAmount
from ..base import CashFlow
from ..components import CashFlowComponent
from ..direction import resolve_signed_obligation
from ..enums import (
    CalculationStatus,
    CashFlowComponentKind,
    CashFlowStatus,
    CashFlowType,
    EconomicPurpose,
    ObligationStatus,
)
from ..identifiers import CashFlowId, CurrencyCode, InstrumentId, LifecycleEventId, ObligationId
from ..metadata import CashFlowMetadata
from ..money import _exact_decimal
from ..references import PartyReference
from ..status import CashFlowState

__all__ = (
    "CloseoutComponentKind",
    "CloseoutComponentSpec",
    "CloseoutSpec",
    "build_closeout_cashflows",
)


class CloseoutComponentKind(StrEnum):
    """Contractual component contributing to a derivative closeout or early termination."""

    AGREED_TERMINATION_AMOUNT = "agreed_termination_amount"
    EARLY_EXIT_SETTLEMENT = "early_exit_settlement"
    REPLACEMENT_TRANSACTION_VALUATION = "replacement_transaction_valuation"
    UNPAID_CONTRACTUAL_AMOUNT = "unpaid_contractual_amount"
    CONTRACTUAL_COMPENSATION = "contractual_compensation"
    PARTIAL_TERMINATION = "partial_termination"


_KIND_TO_COMP = {
    CloseoutComponentKind.AGREED_TERMINATION_AMOUNT: CashFlowComponentKind.BASE_AMOUNT,
    CloseoutComponentKind.EARLY_EXIT_SETTLEMENT: CashFlowComponentKind.BASE_AMOUNT,
    CloseoutComponentKind.REPLACEMENT_TRANSACTION_VALUATION: CashFlowComponentKind.BASE_AMOUNT,
    CloseoutComponentKind.UNPAID_CONTRACTUAL_AMOUNT: CashFlowComponentKind.TRUE_UP,
    CloseoutComponentKind.CONTRACTUAL_COMPENSATION: CashFlowComponentKind.PENALTY,
    CloseoutComponentKind.PARTIAL_TERMINATION: CashFlowComponentKind.BASE_AMOUNT,
}


@dataclass(frozen=True, slots=True, kw_only=True)
class CloseoutComponentSpec:
    """Externally supplied closeout valuation, unpaid amount, or compensation component.

    Positive ``signed_amount`` means ``nominal_payer`` pays ``nominal_receiver``; negative reverses.
    """

    component_id: str
    kind: CloseoutComponentKind
    currency: CurrencyCode | str
    signed_amount: Decimal
    valuation_provider_id: str | None = None
    valuation_timestamp: datetime | None = None
    terminated_fraction: Decimal = Decimal("1")
    description: str | None = None

    def __post_init__(self) -> None:
        object.__setattr__(self, "component_id", _text(self.component_id, "component_id"))
        k = self.kind if isinstance(self.kind, CloseoutComponentKind) else CloseoutComponentKind(str(self.kind))
        object.__setattr__(self, "kind", k)
        object.__setattr__(self, "currency", CurrencyCode(str(self.currency)))
        object.__setattr__(self, "signed_amount", _exact_decimal(self.signed_amount, "signed_amount"))
        frac = _exact_decimal(self.terminated_fraction, "terminated_fraction")
        if frac <= Decimal("0") or frac > Decimal("1"):
            raise ValueError(f"terminated_fraction must lie in (0, 1] (got {frac})")
        object.__setattr__(self, "terminated_fraction", frac)
        if self.valuation_provider_id is not None:
            object.__setattr__(
                self, "valuation_provider_id", _text(self.valuation_provider_id, "valuation_provider_id")
            )
        if self.description is not None:
            object.__setattr__(self, "description", _text(self.description, "description"))


@dataclass(frozen=True, slots=True, kw_only=True)
class CloseoutSpec:
    """Closeout or partial/full early termination settlement specification."""

    cashflow_id_prefix: str
    instrument_id: InstrumentId | str
    nominal_payer: PartyReference
    nominal_receiver: PartyReference
    closeout_date: date
    payment_date: date | None
    components: Sequence[CloseoutComponentSpec]
    is_partial_termination: bool = False
    terminated_fraction: Decimal = Decimal("1")
    lifecycle_event_id: LifecycleEventId | str | None = None
    obligation_id: ObligationId | str | None = None
    precision_policy: AmountPrecisionPolicy | None = None
    provenance: AmountProvenance | None = None
    metadata: CashFlowMetadata = field(default_factory=CashFlowMetadata)

    def __post_init__(self) -> None:
        if type(self.closeout_date) is not date:
            raise TypeError("closeout_date must be a datetime.date")
        comps = tuple(self.components)
        if not comps:
            raise ValueError("CloseoutSpec requires at least one CloseoutComponentSpec")
        for c in comps:
            if not isinstance(c, CloseoutComponentSpec):
                raise TypeError("components must contain CloseoutComponentSpec instances")
        object.__setattr__(self, "components", comps)
        frac = _exact_decimal(self.terminated_fraction, "terminated_fraction")
        if frac <= Decimal("0") or frac > Decimal("1"):
            raise ValueError(f"terminated_fraction must lie in (0, 1] (got {frac})")
        object.__setattr__(self, "terminated_fraction", frac)


def build_closeout_cashflows(
    spec: CloseoutSpec,
    *,
    net_by_currency: bool = True,
    perspective_party: PartyReference | str | None = None,
) -> tuple[CashFlow, ...]:
    """Build closeout/early-termination :class:`CashFlow` records from explicit external valuations.

    Groups distinct settlement currencies separately (never mixing currencies without explicit FX).
    """
    if not isinstance(spec, CloseoutSpec):
        raise TypeError(f"Expected CloseoutSpec, got {type(spec).__name__}")
    persp = perspective_party if perspective_party is not None else spec.nominal_payer
    lc_id = LifecycleEventId(str(spec.lifecycle_event_id)) if spec.lifecycle_event_id is not None else None
    obl_id = ObligationId(str(spec.obligation_id)) if spec.obligation_id is not None else None

    if not net_by_currency:
        flows: list[CashFlow] = []
        for comp in spec.components:
            obl = resolve_signed_obligation(
                comp.signed_amount,
                str(comp.currency),
                nominal_payer=spec.nominal_payer,
                nominal_receiver=spec.nominal_receiver,
            )
            amt: KnownAmount | ZeroAmount = (
                ZeroAmount(currency=comp.currency, reason="zero_closeout_component")
                if obl.magnitude == Decimal("0")
                else KnownAmount(
                    value=obl.magnitude,
                    currency=comp.currency,
                    known_inputs={"component_kind": comp.kind.value},
                    precision_policy=spec.precision_policy,
                    provenance=spec.provenance,
                )
            )
            cf_type = (
                CashFlowType.EARLY_TERMINATION
                if comp.kind is CloseoutComponentKind.AGREED_TERMINATION_AMOUNT
                else CashFlowType.CLOSEOUT
            )
            attrs = dict(spec.metadata.attributes)
            attrs["closeout_component_kind"] = comp.kind.value
            if comp.valuation_provider_id is not None:
                attrs["valuation_provider_id"] = comp.valuation_provider_id
            flows.append(
                CashFlow(
                    cashflow_id=CashFlowId(f"{spec.cashflow_id_prefix}-{comp.component_id}"),
                    instrument_id=InstrumentId(str(spec.instrument_id)),
                    cashflow_type=cf_type,
                    amount=amt,
                    currency=comp.currency,
                    direction=obl.direction_for(persp),
                    payment_date=spec.payment_date,
                    determination_date=spec.closeout_date,
                    payer=obl.payer,
                    receiver=obl.receiver,
                    obligation_id=obl_id,
                    lifecycle_event_id=lc_id,
                    economic_purpose=EconomicPurpose.REALISED_DERIVATIVE_SETTLEMENT,
                    status=CashFlowStatus.CONFIRMED,
                    metadata=replace(spec.metadata, attributes=attrs),
                )
            )
        return tuple(flows)

    # Group by currency and net per currency while retaining full CashFlowComponent breakdown
    by_ccy: dict[CurrencyCode, list[CloseoutComponentSpec]] = {}
    for comp in spec.components:
        by_ccy.setdefault(comp.currency, []).append(comp)

    net_flows: list[CashFlow] = []
    for ccy, group in sorted(by_ccy.items(), key=lambda kv: str(kv[0])):
        net_signed = sum((c.signed_amount for c in group), Decimal("0"))
        if spec.precision_policy is not None:
            sign = Decimal("-1") if net_signed < Decimal("0") else Decimal("1")
            net_signed = sign * spec.precision_policy.apply(abs(net_signed))
        obl = resolve_signed_obligation(
            net_signed,
            str(ccy),
            nominal_payer=spec.nominal_payer,
            nominal_receiver=spec.nominal_receiver,
        )
        cf_components = tuple(
            CashFlowComponent(
                component_id=c.component_id,
                kind=_KIND_TO_COMP[c.kind],
                amount=abs(c.signed_amount),
                currency=ccy,
                direction=resolve_signed_obligation(
                    c.signed_amount,
                    str(ccy),
                    nominal_payer=spec.nominal_payer,
                    nominal_receiver=spec.nominal_receiver,
                ).direction_for(persp),
                description=c.description or c.kind.value,
                reference_id=c.valuation_provider_id,
                attributes={"closeout_kind": c.kind.value},
            )
            for c in group
        )
        if obl.magnitude == Decimal("0"):
            amt = ZeroAmount(
                currency=ccy,
                reason="net_closeout_zero",
                precision_policy=spec.precision_policy,
                provenance=spec.provenance,
            )
            state = CashFlowState(
                calculation_status=CalculationStatus.DETERMINED,
                obligation_status=ObligationStatus.EXTINGUISHED,
            )
        else:
            amt = KnownAmount(
                value=obl.magnitude,
                currency=ccy,
                formula="net_closeout = sum(external_closeout_components)",
                known_inputs={c.component_id: c.signed_amount for c in group},
                precision_policy=spec.precision_policy,
                provenance=spec.provenance,
            )
            state = CashFlowState(calculation_status=CalculationStatus.DETERMINED)

        attrs = dict(spec.metadata.attributes)
        attrs["is_partial_termination"] = spec.is_partial_termination
        attrs["terminated_fraction"] = str(spec.terminated_fraction)
        net_flows.append(
            CashFlow(
                cashflow_id=CashFlowId(f"{spec.cashflow_id_prefix}-{ccy}"),
                instrument_id=InstrumentId(str(spec.instrument_id)),
                cashflow_type=CashFlowType.CLOSEOUT,
                amount=amt,
                currency=ccy,
                direction=obl.direction_for(persp),
                payment_date=spec.payment_date,
                determination_date=spec.closeout_date,
                payer=obl.payer,
                receiver=obl.receiver,
                obligation_id=obl_id,
                lifecycle_event_id=lc_id,
                economic_purpose=EconomicPurpose.REALISED_DERIVATIVE_SETTLEMENT,
                status=CashFlowStatus.CONFIRMED,
                state=state,
                components=cf_components,
                metadata=replace(spec.metadata, attributes=attrs),
            )
        )
    return tuple(net_flows)
