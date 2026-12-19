"""Sequential state-propagating storage dispatch evaluator (never optimising dispatch sequence) (Section 21)."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from decimal import Decimal
from typing import Any

from ...specifications.identifiers import _text
from ..linear.base import resolve_linear_input
from ..primitives.types import _exact_decimal
from .cycling import CyclingCheckResult, CyclingConstraintSpec, check_cycling_constraints
from .efficiency import StorageEfficiencySpec
from .fixed_capacity_fee import FixedCapacityFeeSpec, compute_fixed_capacity_fee
from .fuel_use import FuelUseSpec
from .injection import InjectionConstraintSpec, check_injection_feasibility
from .injection_fee import InjectionFeeSpec, compute_injection_fee
from .inventory import StorageInventoryState
from .inventory_balance import InventoryStepResult, step_inventory_balance
from .losses import StandingLossSpec
from .penalties import StoragePenaltySpec, evaluate_storage_penalties
from .ratchets import StorageRatchetSchedule
from .terminal_inventory import TerminalInventoryOutcome, TerminalInventorySpec, evaluate_terminal_inventory
from .throughput_fee import ThroughputFeeSpec, compute_throughput_fee
from .withdrawal import WithdrawalConstraintSpec, check_withdrawal_feasibility
from .withdrawal_fee import WithdrawalFeeSpec, compute_withdrawal_fee

__all__ = (
    "StorageDispatchDecision",
    "StoragePeriodSpec",
    "StoragePeriodOutcome",
    "StorageScheduleEvaluation",
    "extract_storage_dispatch",
    "evaluate_storage_schedule",
)


@dataclass(frozen=True, slots=True, kw_only=True)
class StorageDispatchDecision:
    """Externally supplied injection/charging and withdrawal/discharging volumes for one period."""

    period_id: str
    injection_quantity: Decimal = Decimal("0")
    withdrawal_quantity: Decimal = Decimal("0")

    def __post_init__(self) -> None:
        object.__setattr__(self, "period_id", _text(self.period_id, "period_id"))
        qi = _exact_decimal(self.injection_quantity, "injection_quantity")
        qo = _exact_decimal(self.withdrawal_quantity, "withdrawal_quantity")
        if qi < Decimal("0") or qo < Decimal("0"):
            raise ValueError("Dispatch injection_quantity and withdrawal_quantity must be >= 0")
        object.__setattr__(self, "injection_quantity", qi)
        object.__setattr__(self, "withdrawal_quantity", qo)


@dataclass(frozen=True, slots=True, kw_only=True)
class StoragePeriodSpec:
    """Single contractual storage period with optional time-dependent capacity, rate overrides, and availability."""

    period_id: str
    price_key: str | None = None  # Common price key if P_in == P_out
    injection_price_key: str | None = None
    withdrawal_price_key: str | None = None
    min_inventory: Decimal | None = None  # Time-dependent I_t^min override
    max_inventory: Decimal | None = None  # Time-dependent I_t^max override
    max_injection_rate: Decimal | None = None  # Time-dependent q_t^{in,max} override
    max_withdrawal_rate: Decimal | None = None  # Time-dependent q_t^{out,max} override
    availability_factor: Decimal = Decimal("1")  # in [0, 1]; 0 = outage
    availability_key: str | None = None

    def __post_init__(self) -> None:
        object.__setattr__(self, "period_id", _text(self.period_id, "period_id"))
        for attr in ("price_key", "injection_price_key", "withdrawal_price_key", "availability_key"):
            v = getattr(self, attr)
            if v is not None:
                object.__setattr__(self, attr, _text(v, attr))
        for attr in ("min_inventory", "max_inventory", "max_injection_rate", "max_withdrawal_rate"):
            v = getattr(self, attr)
            if v is not None:
                d = _exact_decimal(v, attr)
                if d < Decimal("0"):
                    raise ValueError(f"{attr} must be >= 0")
                object.__setattr__(self, attr, d)
        if self.min_inventory is not None and self.max_inventory is not None and self.max_inventory < self.min_inventory:
            raise ValueError("Period max_inventory cannot be less than min_inventory")
        av = _exact_decimal(self.availability_factor, "availability_factor")
        if av < Decimal("0") or av > Decimal("1"):
            raise ValueError("availability_factor must lie in [0, 1]")
        object.__setattr__(self, "availability_factor", av)


@dataclass(frozen=True, slots=True, kw_only=True)
class StoragePeriodOutcome:
    """Evaluated inventory transition, trading margin (if merchant), fees, and feasibility for period ``t``."""

    period_id: str
    inventory_step: InventoryStepResult
    trading_margin: Decimal  # P_out*q_out - P_in*q_in (0 in SERVICE_ONLY mode)
    variable_fees: Decimal  # injection + withdrawal + throughput + cash fuel fees
    penalties: Decimal
    period_cash_flow: Decimal  # trading_margin - variable_fees - penalties
    is_feasible: bool
    violations: tuple[str, ...]


@dataclass(frozen=True, slots=True, kw_only=True)
class StorageScheduleEvaluation:
    """Complete evaluation of a supplied storage dispatch sequence."""

    is_complete: bool
    is_partial: bool
    is_feasible: bool
    trading_margin_total: Decimal
    variable_fees_total: Decimal
    fixed_capacity_fee: Decimal
    penalties_total: Decimal
    terminal_cash_value: Decimal
    net_cash_flow: Decimal | None  # trading_margin - variable_fees - fixed_fee - penalties + terminal_cash
    period_outcomes: tuple[StoragePeriodOutcome, ...]
    final_state: StorageInventoryState
    cycling_check: CyclingCheckResult | None = None
    terminal_outcome: TerminalInventoryOutcome | None = None
    violations: tuple[str, ...] = ()
    unresolved: tuple[str, ...] = ()


def extract_storage_dispatch(
    context: Any,
    period_ids: Sequence[str],
    *,
    dispatch_key: str = "storage_dispatch",
) -> Mapping[str, StorageDispatchDecision]:
    """Extract supplied storage dispatch decisions without ever optimising missing steps."""
    out: dict[str, StorageDispatchDecision] = {}
    if context is None:
        return out

    raw: Any = None
    if isinstance(context, Mapping):
        raw = context.get(dispatch_key)
    else:
        params = getattr(context, "contractual_parameters", None)
        if params is not None:
            raw = params.get(dispatch_key)

    if raw is None:
        return out

    if isinstance(raw, Mapping):
        for pid, val in raw.items():
            if isinstance(val, StorageDispatchDecision):
                out[pid] = val
            elif isinstance(val, tuple) and len(val) == 2:
                out[str(pid)] = StorageDispatchDecision(
                    period_id=str(pid), injection_quantity=val[0], withdrawal_quantity=val[1]
                )
            else:
                raise TypeError(f"Unsupported dispatch entry for {pid!r}")
        return out

    if isinstance(raw, Sequence) and not isinstance(raw, (str, bytes)):
        for idx, item in enumerate(raw):
            if isinstance(item, StorageDispatchDecision):
                out[item.period_id] = item
            elif isinstance(item, tuple) and len(item) == 2 and idx < len(period_ids):
                pid = period_ids[idx]
                out[pid] = StorageDispatchDecision(
                    period_id=pid, injection_quantity=item[0], withdrawal_quantity=item[1]
                )
            else:
                raise TypeError(f"Unsupported dispatch sequence entry at index {idx}")
        return out

    raise TypeError(f"Unsupported storage dispatch container: {type(raw).__name__}")


def evaluate_storage_schedule(
    *,
    periods: Sequence[StoragePeriodSpec],
    dispatch: Mapping[str, StorageDispatchDecision],
    initial_state: StorageInventoryState,
    default_min_inventory: Decimal,
    default_max_inventory: Decimal,
    injection_constraint: InjectionConstraintSpec,
    withdrawal_constraint: WithdrawalConstraintSpec,
    include_commodity_margin: bool,  # True for MERCHANT_MARGIN, False for SERVICE_ONLY!
    efficiency: StorageEfficiencySpec | None = None,
    loss_spec: StandingLossSpec | None = None,
    fuel_spec: FuelUseSpec | None = None,
    ratchets: StorageRatchetSchedule | None = None,
    cycling_constraint: CyclingConstraintSpec | None = None,
    fixed_capacity_fee_spec: FixedCapacityFeeSpec | None = None,
    injection_fee_spec: InjectionFeeSpec | None = None,
    withdrawal_fee_spec: WithdrawalFeeSpec | None = None,
    throughput_fee_spec: ThroughputFeeSpec | None = None,
    terminal_spec: TerminalInventorySpec | None = None,
    penalty_spec: StoragePenaltySpec | None = None,
    context: Any = None,
) -> StorageScheduleEvaluation:
    """Sequentially verify and evaluate a supplied storage dispatch sequence."""
    state = initial_state
    outcomes: list[StoragePeriodOutcome] = []
    violations: list[str] = []
    unresolved: list[str] = []

    margin_total = Decimal("0")
    var_fees_total = Decimal("0")
    penalties_total = Decimal("0")

    for period in periods:
        dec = dispatch.get(period.period_id)
        if dec is None:
            unresolved.append(f"storage_dispatch[{period.period_id}]")
            continue

        imin = period.min_inventory if period.min_inventory is not None else default_min_inventory
        imax = period.max_inventory if period.max_inventory is not None else default_max_inventory

        # Resolve availability factor
        if period.availability_key is not None:
            av, ok_av = resolve_linear_input(context, period.availability_key)
            if not ok_av or av is None:
                unresolved.append(period.availability_key)
                continue
            avail = av
        else:
            avail = period.availability_factor

        # State-dependent ratchet bounds + time-dependent overrides
        r_in_max = period.max_injection_rate
        r_out_max = period.max_withdrawal_rate
        if ratchets is not None:
            rat_in, rat_out = ratchets.limits_for_inventory(
                state.inventory_level, min_inventory=imin, max_inventory=imax
            )
            r_in_max = rat_in if r_in_max is None else min(r_in_max, rat_in)
            r_out_max = rat_out if r_out_max is None else min(r_out_max, rat_out)

        in_chk = check_injection_feasibility(
            dec.injection_quantity,
            dec.withdrawal_quantity,
            injection_constraint,
            effective_max_override=r_in_max,
            availability_factor=avail,
        )
        out_chk = check_withdrawal_feasibility(
            dec.injection_quantity,
            dec.withdrawal_quantity,
            withdrawal_constraint,
            effective_max_override=r_out_max,
            availability_factor=avail,
        )

        # Resolve trading prices ONLY if include_commodity_margin=True (never required in SERVICE_ONLY!)
        period_margin = Decimal("0")
        p_miss: list[str] = []
        if include_commodity_margin:
            if dec.injection_quantity > Decimal("0"):
                in_key = period.injection_price_key or period.price_key
                if in_key is None:
                    p_miss.append(f"{period.period_id}:injection_price")
                else:
                    p_in, ok_in = resolve_linear_input(context, in_key)
                    if not ok_in or p_in is None:
                        p_miss.append(in_key)
                    else:
                        period_margin -= p_in * dec.injection_quantity
            if dec.withdrawal_quantity > Decimal("0"):
                out_key = period.withdrawal_price_key or period.price_key
                if out_key is None:
                    p_miss.append(f"{period.period_id}:withdrawal_price")
                else:
                    p_out, ok_out = resolve_linear_input(context, out_key)
                    if not ok_out or p_out is None:
                        p_miss.append(out_key)
                    else:
                        period_margin += p_out * dec.withdrawal_quantity

        # Resolve variable fees
        f_in, miss_fin = compute_injection_fee(dec.injection_quantity, injection_fee_spec, context)
        f_out, miss_fout = compute_withdrawal_fee(dec.withdrawal_quantity, withdrawal_fee_spec, context)
        f_tp, miss_ftp = compute_throughput_fee(
            dec.injection_quantity, dec.withdrawal_quantity, throughput_fee_spec, context
        )
        step_miss = (*p_miss, *miss_fin, *miss_fout, *miss_ftp)
        if step_miss or f_in is None or f_out is None or f_tp is None:
            unresolved.extend(step_miss)
            continue

        # Inventory balance step
        inv_step = step_inventory_balance(
            state,
            q_in=dec.injection_quantity,
            q_out=dec.withdrawal_quantity,
            min_inventory=imin,
            max_inventory=imax,
            efficiency=efficiency,
            loss_spec=loss_spec,
            fuel_spec=fuel_spec,
        )
        step_viols = tuple(dict.fromkeys((*in_chk.violations, *out_chk.violations, *inv_step.violations)))
        step_pen = evaluate_storage_penalties(
            under_min_inventory=inv_step.under_min_breach,
            over_max_inventory=inv_step.over_max_breach,
            rate_breach=in_chk.breach_magnitude + out_chk.breach_magnitude,
            spec=penalty_spec,
        )

        var_fee = f_in + f_out + f_tp + inv_step.fuel_outcome.cash_charge
        period_cf = period_margin - var_fee - step_pen

        state = inv_step.next_state
        margin_total += period_margin
        var_fees_total += var_fee
        penalties_total += step_pen
        if step_viols:
            violations.extend(f"{period.period_id}:{v}" for v in step_viols)

        outcomes.append(
            StoragePeriodOutcome(
                period_id=period.period_id,
                inventory_step=inv_step,
                trading_margin=period_margin,
                variable_fees=var_fee,
                penalties=step_pen,
                period_cash_flow=period_cf,
                is_feasible=(len(step_viols) == 0),
                violations=step_viols,
            )
        )

    fixed_fee = compute_fixed_capacity_fee(fixed_capacity_fee_spec, period_count=len(periods))
    cyc_chk = check_cycling_constraints(state, cycling_constraint)
    if not cyc_chk.is_feasible:
        violations.extend(cyc_chk.violations)

    if unresolved:
        return StorageScheduleEvaluation(
            is_complete=False,
            is_partial=(len(outcomes) > 0),
            is_feasible=(len(violations) == 0),
            trading_margin_total=margin_total,
            variable_fees_total=var_fees_total,
            fixed_capacity_fee=fixed_fee,
            penalties_total=penalties_total,
            terminal_cash_value=Decimal("0"),
            net_cash_flow=None,
            period_outcomes=tuple(outcomes),
            final_state=state,
            cycling_check=cyc_chk,
            violations=tuple(dict.fromkeys(violations)),
            unresolved=tuple(dict.fromkeys(unresolved)),
        )

    term_out = evaluate_terminal_inventory(state.inventory_level, terminal_spec, context)
    if not term_out.is_complete:
        return StorageScheduleEvaluation(
            is_complete=False,
            is_partial=True,
            is_feasible=(len(violations) == 0),
            trading_margin_total=margin_total,
            variable_fees_total=var_fees_total,
            fixed_capacity_fee=fixed_fee,
            penalties_total=penalties_total,
            terminal_cash_value=Decimal("0"),
            net_cash_flow=None,
            period_outcomes=tuple(outcomes),
            final_state=state,
            cycling_check=cyc_chk,
            terminal_outcome=term_out,
            violations=tuple(dict.fromkeys(violations)),
            unresolved=term_out.unresolved,
        )
    if not term_out.is_compliant:
        violations.extend(term_out.violations)

    net_cf = margin_total - var_fees_total - fixed_fee - penalties_total + term_out.terminal_cash_value
    return StorageScheduleEvaluation(
        is_complete=True,
        is_partial=False,
        is_feasible=(len(violations) == 0),
        trading_margin_total=margin_total,
        variable_fees_total=var_fees_total,
        fixed_capacity_fee=fixed_fee,
        penalties_total=penalties_total,
        terminal_cash_value=term_out.terminal_cash_value,
        net_cash_flow=net_cf,
        period_outcomes=tuple(outcomes),
        final_state=state,
        cycling_check=cyc_chk,
        terminal_outcome=term_out,
        violations=tuple(dict.fromkeys(violations)),
    )
