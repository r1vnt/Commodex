"""Shared immutable base for compound options (Section 16.2).

Enforces strict separation from valuation:
- Instrument-settled compound options produce typed instrument-creation/transfer instructions
  (``CompoundInstrumentInstruction``) without collapsing into a cash amount.
- Cash-settled compound options MUST consume an externally supplied option valuation via
  ``underlying_value_key`` and NEVER independently value the underlying option.
"""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from enum import StrEnum
from typing import Any, ClassVar

from ...specifications.identifiers import _text
from ..base import NonLinearPayoff, PayoffCapability
from ..enums import EvaluationStatus, ExerciseTreatment, PayoffOutcomeType, PayoffRight
from ..linear.base import (
    RoundingConfig,
    _extract_mode,
    _normalize_ccy,
    apply_rounding,
    resolve_linear_input,
    validate_contract_multiplier,
)
from ..primitives.types import _exact_decimal
from ..types import PayoffDependency, PayoffResult
from ..vanilla.base import OptionPositionSide, _extract_exercise_decision
from ..vanilla.intrinsic import call_intrinsic_per_unit, put_intrinsic_per_unit

__all__ = (
    "CompoundOptionKind",
    "CompoundSettlementMode",
    "CompoundInstrumentInstruction",
    "CompoundOptionPayoff",
)


class CompoundOptionKind(StrEnum):
    """Outer-on-inner option structure."""

    CALL_ON_CALL = "call_on_call"
    CALL_ON_PUT = "call_on_put"
    PUT_ON_CALL = "put_on_call"
    PUT_ON_PUT = "put_on_put"

    @property
    def outer_right(self) -> PayoffRight:
        if self in (CompoundOptionKind.CALL_ON_CALL, CompoundOptionKind.CALL_ON_PUT):
            return PayoffRight.CALL
        return PayoffRight.PUT

    @property
    def inner_right(self) -> PayoffRight:
        if self in (CompoundOptionKind.CALL_ON_CALL, CompoundOptionKind.PUT_ON_CALL):
            return PayoffRight.CALL
        return PayoffRight.PUT


class CompoundSettlementMode(StrEnum):
    """Instrument creation/transfer vs cash settlement against an externally supplied valuation."""

    INSTRUMENT_TRANSFER = "instrument_transfer"
    CASH_SETTLED = "cash_settled"


@dataclass(frozen=True, slots=True, kw_only=True)
class CompoundInstrumentInstruction:
    """Typed instrument-creation or transfer instruction produced upon exercising a compound option."""

    exercised: bool
    compound_kind: CompoundOptionKind
    instruction_action: str  # "CREATE_OR_BUY_OPTION" | "SELL_OR_TRANSFER_OPTION" | "NO_ACTION"
    underlying_option_reference: str
    compound_strike: Decimal
    quantity: Decimal
    currency: str
    decision_id: str | None = None


@dataclass(frozen=True, kw_only=True)
class CompoundOptionPayoff(NonLinearPayoff):
    """Compound option conferring a right over another option (Section 16.2)."""

    CAPABILITIES: ClassVar[frozenset[PayoffCapability]] = frozenset(
        {
            PayoffCapability.NON_LINEAR,
            PayoffCapability.TERMINAL,
            PayoffCapability.COMPOSITE,
        }
    )

    compound_kind: CompoundOptionKind
    underlying_option_reference: str
    compound_strike: Decimal
    currency: str
    settlement_mode: CompoundSettlementMode = CompoundSettlementMode.INSTRUMENT_TRANSFER
    exercise_treatment: ExerciseTreatment = ExerciseTreatment.EXPLICIT
    underlying_value_key: str | None = None
    quantity: Decimal | None = Decimal("1")
    quantity_reference: str | None = None
    contract_multiplier: Decimal = Decimal("1")
    position_side: OptionPositionSide = OptionPositionSide.HOLDER
    rounding: RoundingConfig | None = None

    def __post_init__(self) -> None:
        sm = (
            self.settlement_mode
            if isinstance(self.settlement_mode, CompoundSettlementMode)
            else CompoundSettlementMode(str(self.settlement_mode))
        )
        object.__setattr__(self, "settlement_mode", sm)
        extra_caps = set(self.capabilities)
        if sm is CompoundSettlementMode.CASH_SETTLED:
            extra_caps.add(PayoffCapability.SCALAR)
        object.__setattr__(self, "capabilities", frozenset(extra_caps))

        super().__post_init__()
        ck = (
            self.compound_kind
            if isinstance(self.compound_kind, CompoundOptionKind)
            else CompoundOptionKind(str(self.compound_kind))
        )
        object.__setattr__(self, "compound_kind", ck)
        object.__setattr__(
            self, "underlying_option_reference", _text(self.underlying_option_reference, "underlying_option_reference")
        )
        k1 = _exact_decimal(self.compound_strike, "compound_strike")
        if k1 < Decimal("0"):
            raise ValueError(f"compound_strike must be >= 0 (got {k1})")
        object.__setattr__(self, "compound_strike", k1)
        object.__setattr__(self, "currency", _normalize_ccy(self.currency, "currency"))

        et = (
            self.exercise_treatment
            if isinstance(self.exercise_treatment, ExerciseTreatment)
            else ExerciseTreatment(str(self.exercise_treatment))
        )
        if et is ExerciseTreatment.NOT_APPLICABLE:
            raise ValueError("CompoundOptionPayoff requires EXPLICIT, AUTOMATIC, or CONDITIONAL exercise_treatment")
        object.__setattr__(self, "exercise_treatment", et)

        if self.underlying_value_key is not None:
            object.__setattr__(self, "underlying_value_key", _text(self.underlying_value_key, "underlying_value_key"))
        if sm is CompoundSettlementMode.CASH_SETTLED and self.underlying_value_key is None:
            raise ValueError(
                "CASH_SETTLED CompoundOptionPayoff requires an explicit external underlying_value_key "
                "(Payoffs must never independently value the underlying option)"
            )
        if et is ExerciseTreatment.AUTOMATIC and self.underlying_value_key is None:
            raise ValueError(
                "AUTOMATIC CompoundOptionPayoff requires an externally supplied underlying_value_key"
            )

        q = _exact_decimal(self.quantity, "quantity") if self.quantity is not None else None
        if q is not None and q < Decimal("0"):
            raise ValueError("quantity must be >= 0")
        object.__setattr__(self, "quantity", q)
        if self.quantity_reference is not None:
            object.__setattr__(self, "quantity_reference", _text(self.quantity_reference, "quantity_reference"))
        if self.quantity is None and self.quantity_reference is None:
            raise ValueError("CompoundOptionPayoff requires either quantity or quantity_reference")
        object.__setattr__(self, "contract_multiplier", validate_contract_multiplier(self.contract_multiplier))
        ps = (
            self.position_side
            if isinstance(self.position_side, OptionPositionSide)
            else OptionPositionSide(str(self.position_side))
        )
        object.__setattr__(self, "position_side", ps)

    def get_underlying_references(self) -> tuple[str, ...]:
        refs = [self.underlying_option_reference]
        if self.underlying_value_key is not None:
            refs.append(self.underlying_value_key)
        return tuple(dict.fromkeys(refs))

    def get_dependencies(self) -> tuple[PayoffDependency, ...]:
        deps: list[PayoffDependency] = [
            PayoffDependency(
                dependency_id=f"{self.payoff_id}:underlying_option",
                dependency_kind="instrument",
                target_reference=self.underlying_option_reference,
            )
        ]
        if self.underlying_value_key is not None:
            deps.append(
                PayoffDependency(
                    dependency_id=f"{self.payoff_id}:external_option_valuation",
                    dependency_kind="external_valuation",
                    target_reference=self.underlying_value_key,
                )
            )
        return tuple(deps)

    def _intrinsic_from_external_value(self, external_value: Decimal) -> Decimal:
        if self.compound_kind.outer_right is PayoffRight.CALL:
            return call_intrinsic_per_unit(external_value, self.compound_strike)
        return put_intrinsic_per_unit(external_value, self.compound_strike)

    def evaluate_instrument_instruction(self, context: Any) -> CompoundInstrumentInstruction | None:
        """Return typed instrument-creation/transfer instruction, or ``None`` if unresolved."""
        q_val, ok_q = resolve_linear_input(context, self.quantity_reference, static_value=self.quantity)
        if not ok_q or q_val is None:
            return None
        total_qty = q_val * self.contract_multiplier

        dec = _extract_exercise_decision(context)
        if self.exercise_treatment is ExerciseTreatment.EXPLICIT:
            if dec is None:
                return None
            exercised = dec.exercised
            decision_id = dec.decision_id
            if dec.exercised and dec.exercise_quantity is not None:
                total_qty = dec.exercise_quantity * self.contract_multiplier
        else:
            assert self.underlying_value_key is not None
            ext_val, ok_v = resolve_linear_input(context, self.underlying_value_key)
            if not ok_v or ext_val is None:
                return None
            exercised = self._intrinsic_from_external_value(ext_val) > Decimal("0")
            decision_id = dec.decision_id if dec is not None else None

        if not exercised:
            return CompoundInstrumentInstruction(
                exercised=False,
                compound_kind=self.compound_kind,
                instruction_action="NO_ACTION",
                underlying_option_reference=self.underlying_option_reference,
                compound_strike=self.compound_strike,
                quantity=Decimal("0"),
                currency=self.currency,
                decision_id=decision_id,
            )

        # Call-on-* holder buys/creates underlying option; Put-on-* holder sells/transfers underlying option.
        # Writer has the opposite obligation.
        holder_buys = self.compound_kind.outer_right is PayoffRight.CALL
        party_buys = holder_buys if self.position_side is OptionPositionSide.HOLDER else (not holder_buys)
        action = "CREATE_OR_BUY_OPTION" if party_buys else "SELL_OR_TRANSFER_OPTION"
        return CompoundInstrumentInstruction(
            exercised=True,
            compound_kind=self.compound_kind,
            instruction_action=action,
            underlying_option_reference=self.underlying_option_reference,
            compound_strike=self.compound_strike,
            quantity=total_qty,
            currency=self.currency,
            decision_id=decision_id,
        )

    def evaluate(self, context: Any) -> PayoffResult:
        eval_mode = _extract_mode(context)
        q_val, ok_q = resolve_linear_input(context, self.quantity_reference, static_value=self.quantity)
        q_miss = () if (ok_q and q_val is not None) else (self.quantity_reference or "quantity",)

        if self.settlement_mode is CompoundSettlementMode.CASH_SETTLED:
            assert self.underlying_value_key is not None
            ext_val, ok_v = resolve_linear_input(context, self.underlying_value_key)
            v_miss = () if (ok_v and ext_val is not None) else (self.underlying_value_key,)
            dec = _extract_exercise_decision(context)
            d_miss = ("exercise_decision",) if (self.exercise_treatment is ExerciseTreatment.EXPLICIT and dec is None) else ()

            unres = tuple(dict.fromkeys((*v_miss, *q_miss, *d_miss)))
            if unres or ext_val is None or q_val is None:
                return PayoffResult(
                    payoff_id=self.payoff_id,
                    status=EvaluationStatus.UNRESOLVED,
                    outcome_type=PayoffOutcomeType.CASH,
                    mode=eval_mode,
                    value=None,
                    currency=self.currency,
                    unresolved_requirements=unres,
                )

            if self.exercise_treatment is ExerciseTreatment.EXPLICIT and dec is not None and not dec.exercised:
                per_unit = Decimal("0")
                eff_qty = q_val * self.contract_multiplier
            else:
                per_unit = self._intrinsic_from_external_value(ext_val)
                eff_qty = (
                    dec.exercise_quantity * self.contract_multiplier
                    if (dec is not None and dec.exercised and dec.exercise_quantity is not None)
                    else q_val * self.contract_multiplier
                )

            signed = apply_rounding(
                per_unit * eff_qty * self.position_side.sign, self.rounding, unit=self.currency
            )
            return PayoffResult(
                payoff_id=self.payoff_id,
                status=EvaluationStatus.COMPLETE,
                outcome_type=PayoffOutcomeType.CASH,
                mode=eval_mode,
                value=signed,
                quantity=eff_qty,
                currency=self.currency,
                unit=self.currency,
                diagnostics=(
                    f"compound_kind={self.compound_kind.value}",
                    f"external_option_value={format(ext_val.normalize(), 'f')}",
                    f"payoff_per_unit={format(per_unit.normalize(), 'f')}",
                ),
            )

        # INSTRUMENT_TRANSFER mode: emit instrument creation/transfer instruction, NEVER collapse to cash!
        instr = self.evaluate_instrument_instruction(context)
        if instr is None:
            missing = list(q_miss)
            if self.exercise_treatment is ExerciseTreatment.EXPLICIT:
                if _extract_exercise_decision(context) is None:
                    missing.append("exercise_decision")
            elif self.underlying_value_key is not None:
                missing.append(self.underlying_value_key)
            return PayoffResult(
                payoff_id=self.payoff_id,
                status=EvaluationStatus.UNRESOLVED,
                outcome_type=PayoffOutcomeType.POSITION_CREATION,
                mode=eval_mode,
                value=None,
                currency=self.currency,
                unresolved_requirements=tuple(dict.fromkeys(missing)),
            )

        if not instr.exercised:
            return PayoffResult(
                payoff_id=self.payoff_id,
                status=EvaluationStatus.COMPLETE,
                outcome_type=PayoffOutcomeType.POSITION_CREATION,
                mode=eval_mode,
                value=None,
                currency=self.currency,
                diagnostics=(
                    f"compound_kind={self.compound_kind.value}",
                    "exercised=False",
                    "instruction_action=NO_ACTION",
                ),
            )

        cash_sign = Decimal("-1") if instr.instruction_action == "CREATE_OR_BUY_OPTION" else Decimal("1")
        strike_cash = instr.compound_strike * instr.quantity * cash_sign
        pos_comp = PayoffResult(
            payoff_id=f"{self.payoff_id}:option_transfer",
            status=EvaluationStatus.COMPLETE,
            outcome_type=PayoffOutcomeType.POSITION_CREATION,
            mode=eval_mode,
            value=None,
            quantity=instr.quantity,
            currency=self.currency,
            diagnostics=(
                f"instruction_action={instr.instruction_action}",
                f"underlying_option={instr.underlying_option_reference}",
                f"inner_right={self.compound_kind.inner_right.value}",
            ),
        )
        cash_comp = PayoffResult(
            payoff_id=f"{self.payoff_id}:strike_payment",
            status=EvaluationStatus.COMPLETE,
            outcome_type=PayoffOutcomeType.CASH,
            mode=eval_mode,
            value=strike_cash,
            currency=self.currency,
            unit=self.currency,
        )
        return PayoffResult(
            payoff_id=self.payoff_id,
            status=EvaluationStatus.COMPLETE,
            outcome_type=PayoffOutcomeType.COMPOSITE,
            mode=eval_mode,
            value=None,
            currency=self.currency,
            component_results=(pos_comp, cash_comp),
            diagnostics=(
                f"compound_kind={self.compound_kind.value}",
                "exercised=True",
                f"instruction_action={instr.instruction_action}",
                f"underlying_option={instr.underlying_option_reference}",
            ),
        )
