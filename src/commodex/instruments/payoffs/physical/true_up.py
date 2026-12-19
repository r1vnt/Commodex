"""Provisional-to-final true-up payoff distinguishing obligation correction from residual cash payment (Section 18.4)."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from decimal import Decimal
from typing import Any, ClassVar

from ....core.conventions.settlement.provisional import true_up_amount
from ...specifications.identifiers import _text
from ..base import NonLinearPayoff, PayoffCapability
from ..enums import EvaluationStatus, PayoffOutcomeType
from ..linear.base import RoundingConfig, _extract_mode, _normalize_ccy, apply_rounding, resolve_linear_input
from ..primitives.types import _exact_decimal
from ..types import PayoffDependency, PayoffResult
from .base import BasePhysicalPayoff, PhysicalSide
from .provisional import ProvisionalSettlementEntry

__all__ = (
    "TrueUpOutcome",
    "TrueUpPhysicalPayoff",
)


@dataclass(frozen=True, slots=True, kw_only=True)
class TrueUpOutcome:
    """Explicit separation between obligation correction and residual cash payment (Section 18.4).

    - ``obligation_correction = V_final - V_previously_recognised`` (contractual accounting/obligation delta)
    - ``residual_cash_payment = V_final - V_previously_paid - authorised_offsets`` (actual cash still due)
    Positive values indicate buyer owes seller; signed ``party_*`` fields reflect ``side``.
    """

    side: PhysicalSide
    final_invoice_value: Decimal
    previously_recognised_total: Decimal
    previously_paid_total: Decimal
    authorised_offsets: Decimal
    obligation_correction: Decimal  # Buyer-to-seller obligation revision (V_final - V_recognised)
    residual_cash_payment: Decimal  # Buyer-to-seller residual cash due (V_final - V_paid - offsets)
    party_obligation_correction: Decimal  # Signed from reporting party perspective
    party_residual_cash_payment: Decimal  # Signed from reporting party perspective
    currency: str
    prior_entries: tuple[ProvisionalSettlementEntry, ...] = ()


def _extract_prior_entries(context: Any, key: str) -> tuple[ProvisionalSettlementEntry, ...] | None:
    raw: Any = None
    if isinstance(context, Mapping):
        raw = context.get(key)
    elif context is not None:
        params = getattr(context, "contractual_parameters", None)
        if params is not None:
            raw = params.get(key)
        if raw is None:
            state = getattr(context, "contractual_state", None)
            if state is not None and key in state.values:
                raw = state.values[key]
    if raw is None:
        return None
    if isinstance(raw, ProvisionalSettlementEntry):
        return (raw,)
    if isinstance(raw, Sequence) and not isinstance(raw, (str, bytes)):
        entries = tuple(raw)
        for e in entries:
            if not isinstance(e, ProvisionalSettlementEntry):
                raise TypeError("All prior provisional entries must be ProvisionalSettlementEntry instances")
        return entries
    raise TypeError(f"Prior provisional entries under {key!r} must be a sequence of ProvisionalSettlementEntry")


@dataclass(frozen=True, kw_only=True)
class TrueUpPhysicalPayoff(NonLinearPayoff):
    """True-up payoff ``C_true-up = V_final - V_previously_recognised`` plus separate residual cash payment (Section 18.4)."""

    CAPABILITIES: ClassVar[frozenset[PayoffCapability]] = frozenset(
        {
            PayoffCapability.PHYSICAL,
            PayoffCapability.COMPOSITE,
        }
    )

    final_payoff: BasePhysicalPayoff
    currency: str
    side: PhysicalSide = PhysicalSide.BUYER
    prior_entries_key: str = "provisional_entries"
    authorised_offsets: Decimal = Decimal("0")
    authorised_offsets_key: str | None = None
    rounding: RoundingConfig | None = None

    def __post_init__(self) -> None:
        super().__post_init__()
        if not isinstance(self.final_payoff, BasePhysicalPayoff):
            raise TypeError("final_payoff must be a BasePhysicalPayoff")
        object.__setattr__(self, "currency", _normalize_ccy(self.currency, "currency"))
        s = self.side if isinstance(self.side, PhysicalSide) else PhysicalSide(str(self.side))
        object.__setattr__(self, "side", s)
        object.__setattr__(self, "prior_entries_key", _text(self.prior_entries_key, "prior_entries_key"))
        object.__setattr__(self, "authorised_offsets", _exact_decimal(self.authorised_offsets, "authorised_offsets"))
        if self.authorised_offsets_key is not None:
            object.__setattr__(
                self, "authorised_offsets_key", _text(self.authorised_offsets_key, "authorised_offsets_key")
            )

    def get_underlying_references(self) -> tuple[str, ...]:
        return self.final_payoff.get_underlying_references()

    def get_dependencies(self) -> tuple[PayoffDependency, ...]:
        return (
            PayoffDependency(
                dependency_id=f"{self.payoff_id}:prior_provisional",
                dependency_kind="settlement_history",
                target_reference=self.prior_entries_key,
            ),
            *self.final_payoff.get_dependencies(),
        )

    def evaluate_true_up(self, context: Any) -> TrueUpOutcome | None:
        """Compute separated obligation correction and residual cash payment, or ``None`` if unresolved."""
        final_out = self.final_payoff.evaluate_physical(context)
        entries = _extract_prior_entries(context, self.prior_entries_key)
        if final_out is None or entries is None:
            return None

        offsets, ok_off = resolve_linear_input(
            context, self.authorised_offsets_key, static_value=self.authorised_offsets, is_parameter=True
        )
        if not ok_off or offsets is None:
            return None

        v_final = final_out.invoice_value
        v_recognised = sum((e.recognised_amount for e in entries), Decimal("0"))
        v_paid = sum((e.amount_paid for e in entries), Decimal("0"))

        # Delegate contractual obligation correction to Core Conventions true_up_amount()
        obl_corr = apply_rounding(true_up_amount(v_final, v_recognised), self.rounding, unit=self.currency)
        res_cash = apply_rounding(v_final - v_paid - offsets, self.rounding, unit=self.currency)

        return TrueUpOutcome(
            side=self.side,
            final_invoice_value=v_final,
            previously_recognised_total=v_recognised,
            previously_paid_total=v_paid,
            authorised_offsets=offsets,
            obligation_correction=obl_corr,
            residual_cash_payment=res_cash,
            party_obligation_correction=obl_corr * self.side.cash_sign,
            party_residual_cash_payment=res_cash * self.side.cash_sign,
            currency=self.currency,
            prior_entries=entries,
        )

    def evaluate(self, context: Any) -> PayoffResult:
        eval_mode = _extract_mode(context)
        tu = self.evaluate_true_up(context)
        if tu is None:
            missing: list[str] = []
            if _extract_prior_entries(context, self.prior_entries_key) is None:
                missing.append(self.prior_entries_key)
            f_res = self.final_payoff.evaluate(context)
            missing.extend(f_res.unresolved_requirements)
            return PayoffResult(
                payoff_id=self.payoff_id,
                status=EvaluationStatus.PARTIAL if f_res.status is EvaluationStatus.COMPLETE else EvaluationStatus.UNRESOLVED,
                outcome_type=PayoffOutcomeType.COMPOSITE,
                mode=eval_mode,
                value=None,
                currency=self.currency,
                unresolved_requirements=tuple(dict.fromkeys(missing)),
            )

        obl_comp = PayoffResult(
            payoff_id=f"{self.payoff_id}:obligation_correction",
            status=EvaluationStatus.COMPLETE,
            outcome_type=PayoffOutcomeType.CASH,
            mode=eval_mode,
            value=tu.party_obligation_correction,
            currency=self.currency,
            unit=self.currency,
            diagnostics=(
                "kind=obligation_correction",
                f"final_invoice={format(tu.final_invoice_value.normalize(), 'f')}",
                f"previously_recognised={format(tu.previously_recognised_total.normalize(), 'f')}",
            ),
        )
        cash_comp = PayoffResult(
            payoff_id=f"{self.payoff_id}:residual_cash_payment",
            status=EvaluationStatus.COMPLETE,
            outcome_type=PayoffOutcomeType.CASH,
            mode=eval_mode,
            value=tu.party_residual_cash_payment,
            currency=self.currency,
            unit=self.currency,
            diagnostics=(
                "kind=residual_cash_payment",
                f"previously_paid={format(tu.previously_paid_total.normalize(), 'f')}",
                f"authorised_offsets={format(tu.authorised_offsets.normalize(), 'f')}",
            ),
        )
        return PayoffResult(
            payoff_id=self.payoff_id,
            status=EvaluationStatus.COMPLETE,
            outcome_type=PayoffOutcomeType.COMPOSITE,
            mode=eval_mode,
            value=None,  # Deliberately None: obligation correction and residual cash payment are distinct!
            currency=self.currency,
            component_results=(obl_comp, cash_comp),
            diagnostics=(
                f"prior_provisional_count={len(tu.prior_entries)}",
                f"obligation_correction={format(tu.obligation_correction.normalize(), 'f')}",
                f"residual_cash_payment={format(tu.residual_cash_payment.normalize(), 'f')}",
            ),
        )
