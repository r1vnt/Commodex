"""Common immutable :class:`CashFlow` representation shared across all Commodex cashflow origins.

Specialised commodity, logistics, clearing, invoicing, and revision attributes are held in typed
:class:`CashFlowComponent` entries and :class:`CashFlowMetadata` rather than bloating the base class.
"""

from __future__ import annotations

from . import exceptions as errors

from dataclasses import dataclass, field, replace
from datetime import date, datetime
from decimal import Decimal
from typing import Protocol, runtime_checkable

from .amounts import CashFlowAmount
from .components import CashFlowComponent
from .direction import direction_for_party as _direction_for_party
from .direction import signed_amount_for_party as _signed_amount_for_party
from .enums import (
    AmountCertainty,
    CashFlowCategory,
    CashFlowDirection,
    CashFlowStatus,
    CashFlowType,
    CustomCashFlowType,
    DueStatus,
    EconomicPurpose,
    RecordStatus,
    cashflow_category_for,
    default_economic_purpose_for,
)
from .identifiers import (
    CashFlowId,
    CurrencyCode,
    InstrumentId,
    LegId,
    LifecycleEventId,
    ObligationId,
)
from .metadata import CashFlowMetadata, RevisionLink, _req_date
from .money import Money, _exact_decimal
from .references import CashFlowReference, PartyReference, PayoffReference, SettlementReference
from .status import (
    CashFlowState,
    default_state_for,
    is_active_status,
    is_payable_status,
    is_settled_status,
    is_terminal_status,
)

__all__ = (
    "CashFlow",
    "CashFlowProducerProtocol",
)


@dataclass(frozen=True, kw_only=True)
class CashFlow:
    """Instrument-independent immutable contractual monetary obligation and payment schedule record."""

    cashflow_id: CashFlowId
    instrument_id: InstrumentId
    cashflow_type: CashFlowType | CustomCashFlowType
    amount: CashFlowAmount
    currency: CurrencyCode
    direction: CashFlowDirection
    payment_date: date | None
    determination_date: date | None = None
    accrual_start: date | None = None
    accrual_end: date | None = None
    payer: PartyReference | None = None
    receiver: PartyReference | None = None
    leg_id: LegId | None = None
    obligation_id: ObligationId | None = None
    payoff_reference: PayoffReference | None = None
    lifecycle_event_id: LifecycleEventId | None = None
    settlement_reference: SettlementReference | None = None
    economic_purpose: EconomicPurpose | None = None
    status: CashFlowStatus = CashFlowStatus.CONFIRMED
    state: CashFlowState | None = None
    components: tuple[CashFlowComponent, ...] = ()
    metadata: CashFlowMetadata = field(default_factory=CashFlowMetadata)
    version: int = 1

    def __post_init__(self) -> None:
        cfid = self.cashflow_id if isinstance(self.cashflow_id, CashFlowId) else CashFlowId(str(self.cashflow_id))
        iid = self.instrument_id if isinstance(self.instrument_id, InstrumentId) else InstrumentId(str(self.instrument_id))
        if isinstance(self.cashflow_type, (CashFlowType, CustomCashFlowType)):
            cft: CashFlowType | CustomCashFlowType = self.cashflow_type
        else:
            try:
                cft = CashFlowType(str(self.cashflow_type))
            except ValueError as exc:
                raise errors.UnsupportedCashFlowTypeError(str(exc), cashflow_id=cfid) from exc
        if not isinstance(self.amount, CashFlowAmount):
            raise TypeError(f"amount must be a CashFlowAmount (got {type(self.amount).__name__})")
        ccy = self.currency if isinstance(self.currency, CurrencyCode) else CurrencyCode(str(self.currency))
        if self.amount.currency != ccy:
            raise errors.CurrencyMismatchError(
                f"CashFlow.currency ({ccy}) does not match CashFlow.amount.currency ({self.amount.currency})"
            )
        try:
            direction = CashFlowDirection(self.direction)
        except ValueError as exc:
            raise errors.InvalidCashFlowDirectionError(str(exc), cashflow_id=cfid) from exc
        try:
            st = CashFlowStatus(self.status)
        except ValueError as exc:
            raise errors.InvalidCashFlowStatusError(str(exc), cashflow_id=cfid) from exc
        ep = (
            default_economic_purpose_for(cft)
            if self.economic_purpose is None
            else (
                self.economic_purpose
                if isinstance(self.economic_purpose, EconomicPurpose)
                else EconomicPurpose(str(self.economic_purpose))
            )
        )
        if self.state is None:
            resolved_state = default_state_for(st, self.amount.certainty)
        else:
            if not isinstance(self.state, CashFlowState):
                raise TypeError(f"state must be a CashFlowState or None (got {type(self.state).__name__})")
            resolved_state = self.state

        try:
            p_date = _req_date(self.payment_date, "payment_date")
        except TypeError as exc:
            raise errors.InvalidPaymentDateError(str(exc), cashflow_id=cfid) from exc
        det_date = _req_date(self.determination_date, "determination_date")
        a_start = _req_date(self.accrual_start, "accrual_start")
        a_end = _req_date(self.accrual_end, "accrual_end")
        if a_start is not None and a_end is not None and a_end < a_start:
            raise errors.InvalidAccrualPeriodError(f"accrual_end ({a_end}) cannot precede accrual_start ({a_start})")

        if self.payer is not None and not isinstance(self.payer, PartyReference):
            raise TypeError("payer must be a PartyReference or None")
        if self.receiver is not None and not isinstance(self.receiver, PartyReference):
            raise TypeError("receiver must be a PartyReference or None")
        if (
            self.payer is not None
            and self.receiver is not None
            and self.payer.party_id == self.receiver.party_id
            and self.amount.value is not None
            and self.amount.value > Decimal("0")
        ):
            raise errors.InvalidCashFlowDirectionError(
                f"payer and receiver cannot both be {self.payer.party_id!r} for a non-zero cashflow"
            )

        leg = None if self.leg_id is None else (self.leg_id if isinstance(self.leg_id, LegId) else LegId(str(self.leg_id)))
        obl = (
            None
            if self.obligation_id is None
            else (self.obligation_id if isinstance(self.obligation_id, ObligationId) else ObligationId(str(self.obligation_id)))
        )
        if self.payoff_reference is not None and not isinstance(self.payoff_reference, PayoffReference):
            raise TypeError("payoff_reference must be a PayoffReference or None")
        lc_ev = (
            None
            if self.lifecycle_event_id is None
            else (
                self.lifecycle_event_id
                if isinstance(self.lifecycle_event_id, LifecycleEventId)
                else LifecycleEventId(str(self.lifecycle_event_id))
            )
        )
        if self.settlement_reference is not None and not isinstance(self.settlement_reference, SettlementReference):
            raise TypeError("settlement_reference must be a SettlementReference or None")

        comps = tuple(self.components)
        seen_comp_ids: set[str] = set()
        for comp in comps:
            if not isinstance(comp, CashFlowComponent):
                raise TypeError("components must contain CashFlowComponent instances")
            if comp.component_id in seen_comp_ids:
                raise ValueError(f"Duplicate CashFlowComponent component_id {comp.component_id!r}")
            seen_comp_ids.add(comp.component_id)

        if not isinstance(self.metadata, CashFlowMetadata):
            raise TypeError("metadata must be a CashFlowMetadata instance")
        if isinstance(self.version, bool) or not isinstance(self.version, int) or self.version < 1:
            raise ValueError(f"version must be an int >= 1 (got {self.version!r})")

        object.__setattr__(self, "cashflow_id", cfid)
        object.__setattr__(self, "instrument_id", iid)
        object.__setattr__(self, "cashflow_type", cft)
        object.__setattr__(self, "currency", ccy)
        object.__setattr__(self, "direction", direction)
        object.__setattr__(self, "payment_date", p_date)
        object.__setattr__(self, "determination_date", det_date)
        object.__setattr__(self, "accrual_start", a_start)
        object.__setattr__(self, "accrual_end", a_end)
        object.__setattr__(self, "leg_id", leg)
        object.__setattr__(self, "obligation_id", obl)
        object.__setattr__(self, "lifecycle_event_id", lc_ev)
        object.__setattr__(self, "economic_purpose", ep)
        object.__setattr__(self, "status", st)
        object.__setattr__(self, "state", resolved_state)
        object.__setattr__(self, "components", comps)

    @property
    def category(self) -> CashFlowCategory:
        """High-level :class:`CashFlowCategory` for this cashflow's type."""
        return cashflow_category_for(self.cashflow_type)

    def due_status(
        self,
        evaluation_at: date | datetime,
        *,
        paid_amount: Decimal | int | str = Decimal("0"),
        payment_deadline: date | datetime | None = None,
    ) -> DueStatus:
        """Derive :class:`DueStatus` from evaluation time, payment deadline, and outstanding amount."""
        paid = _exact_decimal(paid_amount, "paid_amount")
        if paid < Decimal("0"):
            raise ValueError(f"paid_amount must be >= 0 (got {paid})")
        outstanding: Decimal | None = None
        if self.amount.value is not None:
            outstanding = max(self.amount.value - paid, Decimal("0"))
        deadline = payment_deadline if payment_deadline is not None else self.effective_payment_date
        assert self.state is not None
        return self.state.due_status(
            evaluation_at=evaluation_at,
            payment_deadline=deadline,
            outstanding_amount=outstanding,
        )

    @property
    def effective_payment_date(self) -> date | None:
        """Return adjusted payment date if present in metadata, otherwise ``payment_date``."""
        return self.metadata.adjusted_payment_date or self.payment_date

    @property
    def is_resolved(self) -> bool:
        return self.amount.is_resolved and self.status is not CashFlowStatus.UNRESOLVED

    @property
    def is_definitive(self) -> bool:
        return self.amount.is_definitive and self.status is not CashFlowStatus.UNRESOLVED

    @property
    def is_zero(self) -> bool:
        return self.is_resolved and self.amount.is_zero

    @property
    def is_active(self) -> bool:
        return is_active_status(self.status)

    @property
    def is_payable(self) -> bool:
        return is_payable_status(self.status)

    @property
    def is_settled(self) -> bool:
        return is_settled_status(self.status)

    @property
    def is_terminal(self) -> bool:
        return is_terminal_status(self.status)

    @property
    def signed_amount(self) -> Decimal | None:
        """Signed monetary amount (positive for RECEIVE, negative for PAY, None if unresolved)."""
        if self.amount.value is None:
            return None
        return self.amount.value * self.direction.sign

    @property
    def money(self) -> Money | None:
        """Signed :class:`Money` value object, or ``None`` if amount is unresolved."""
        return self.amount.to_money(self.direction)

    def direction_for_party(self, party: PartyReference | str) -> CashFlowDirection:
        """Derive payment direction relative to ``party`` using explicit ``payer`` and ``receiver``."""
        if self.payer is None or self.receiver is None:
            raise errors.InvalidCashFlowDirectionError("Cannot derive party-relative direction without both payer and receiver set")
        return _direction_for_party(
            party,
            payer=self.payer,
            receiver=self.receiver,
            magnitude=self.amount.value,
        )

    def signed_amount_for_party(self, party: PartyReference | str) -> Decimal | None:
        """Derive signed monetary value relative to ``party`` (negative for payer, positive for receiver)."""
        if self.payer is None or self.receiver is None:
            raise errors.InvalidCashFlowDirectionError("Cannot derive party-relative amount without both payer and receiver set")
        if self.amount.value is None:
            return None
        return _signed_amount_for_party(
            self.amount.value,
            party,
            payer=self.payer,
            receiver=self.receiver,
        )

    def money_for_party(self, party: PartyReference | str) -> Money | None:
        """Derive signed :class:`Money` relative to ``party``, or ``None`` if unresolved."""
        signed = self.signed_amount_for_party(party)
        if signed is None:
            return None
        return Money(signed, self.currency)

    def to_reference(self) -> CashFlowReference:
        """Create a Base-compatible :class:`CashFlowReference` pointing to this cashflow."""
        return CashFlowReference(
            cashflow_id=str(self.cashflow_id),
            currency=str(self.currency),
            direction=self.direction.value,
            is_contingent=self.amount.certainty in (AmountCertainty.CONTINGENT, AmountCertainty.CONDITIONAL),
        )

    def with_status(self, new_status: CashFlowStatus) -> CashFlow:
        """Return a new immutable :class:`CashFlow` with an updated status."""
        return replace(self, status=new_status, state=default_state_for(new_status, self.amount.certainty))

    def with_state(self, new_state: CashFlowState) -> CashFlow:
        """Return a new immutable :class:`CashFlow` with an updated multi-dimensional :class:`CashFlowState`."""
        return replace(self, state=new_state)

    def with_components(self, components: tuple[CashFlowComponent, ...]) -> CashFlow:
        """Return a new immutable :class:`CashFlow` carrying the supplied typed components."""
        return replace(self, components=tuple(components))

    def with_revision(
        self,
        *,
        new_cashflow_id: CashFlowId | str | None = None,
        amount: CashFlowAmount | None = None,
        direction: CashFlowDirection | None = None,
        payment_date: date | None = None,
        status: CashFlowStatus | None = None,
        state: CashFlowState | None = None,
        components: tuple[CashFlowComponent, ...] | None = None,
        revision_reason: str | None = None,
        calculated_at: datetime | None = None,
    ) -> CashFlow:
        """Create a new immutable revised cashflow (``version + 1``) linked to this cashflow via ``RevisionLink``."""
        new_meta = replace(
            self.metadata,
            calculated_at=calculated_at if calculated_at is not None else self.metadata.calculated_at,
            revision=RevisionLink(
                prior_cashflow_id=self.cashflow_id,
                revision_reason=revision_reason,
            ),
        )
        next_status = status if status is not None else self.status
        next_amount = amount if amount is not None else self.amount
        if state is not None:
            next_state = state
        else:
            base_state = (
                default_state_for(next_status, next_amount.certainty)
                if (status is not None or amount is not None)
                else (self.state or default_state_for(next_status, next_amount.certainty))
            )
            next_state = base_state.with_record(RecordStatus.AMENDED)
        return replace(
            self,
            cashflow_id=CashFlowId(str(new_cashflow_id)) if new_cashflow_id is not None else self.cashflow_id,
            amount=next_amount,
            direction=direction if direction is not None else self.direction,
            payment_date=payment_date if payment_date is not None else self.payment_date,
            status=next_status,
            state=next_state,
            components=components if components is not None else self.components,
            metadata=new_meta,
            version=self.version + 1,
        )


@runtime_checkable
class CashFlowProducerProtocol(Protocol):
    """Structural protocol for components that generate immutable :class:`CashFlow` records."""

    def produce_cashflows(self) -> tuple[CashFlow, ...]: ...
