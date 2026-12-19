"""Shared immutable base for commodity and battery storage payoffs (Section 21)."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from enum import StrEnum
from typing import Any, ClassVar

from ...specifications.identifiers import _text
from ..base import NonLinearPayoff, PayoffCapability
from ..enums import EvaluationStatus, PayoffOutcomeType
from ..linear.base import RoundingConfig, _extract_mode, _normalize_ccy, apply_rounding
from ..primitives.dimensional import validate_unit_string
from ..primitives.types import _exact_decimal
from ..state_dependent.base import extract_payoff_state
from ..types import PayoffDependency, PayoffResult
from ..vanilla.base import OptionPositionSide
from .cycling import CyclingConstraintSpec
from .decision_evaluation import (
    StoragePeriodSpec,
    StorageScheduleEvaluation,
    evaluate_storage_schedule,
    extract_storage_dispatch,
)
from .efficiency import StorageEfficiencySpec
from .fixed_capacity_fee import FixedCapacityFeeSpec
from .fuel_use import FuelUseSpec
from .injection import InjectionConstraintSpec
from .injection_fee import InjectionFeeSpec
from .inventory import StorageInventoryState
from .losses import StandingLossSpec
from .penalties import StoragePenaltySpec
from .ratchets import StorageRatchetSchedule
from .terminal_inventory import TerminalInventorySpec
from .throughput_fee import ThroughputFeeSpec
from .withdrawal import WithdrawalConstraintSpec
from .withdrawal_fee import WithdrawalFeeSpec

__all__ = (
    "StorageAssetClass",
    "StorageContractMode",
    "BaseStoragePayoff",
)


class StorageAssetClass(StrEnum):
    """Supported physical and energy storage classes (Section 21.2)."""

    GAS = "gas"
    OIL = "oil"
    LNG = "lng"
    METALS = "metals"
    AGRICULTURE = "agriculture"
    BATTERY = "battery"


class StorageContractMode(StrEnum):
    """Separates merchant storage ownership/margin from storage-service-only contracts (Section 21.2)."""

    MERCHANT_MARGIN = "merchant_margin"  # Earns P_out*q_out - P_in*q_in - C_t
    SERVICE_ONLY = "service_only"  # Storage fees & physical inventory tracking ONLY (no commodity margin!)


@dataclass(frozen=True, kw_only=True)
class BaseStoragePayoff(NonLinearPayoff):
    """State-aware contractual storage payoff supporting gas, oil, LNG, metals, agriculture, and batteries."""

    CAPABILITIES: ClassVar[frozenset[PayoffCapability]] = frozenset(
        {
            PayoffCapability.NON_LINEAR,
            PayoffCapability.PATH_DEPENDENT,
            PayoffCapability.STATE_DEPENDENT,
            PayoffCapability.PHYSICAL,
            PayoffCapability.QUANTITY,
            PayoffCapability.COMPOSITE,
        }
    )

    periods: tuple[StoragePeriodSpec, ...]
    currency: str
    inventory_unit: str
    min_inventory: Decimal = Decimal("0")
    max_inventory: Decimal
    initial_inventory: Decimal = Decimal("0")
    injection_constraint: InjectionConstraintSpec
    withdrawal_constraint: WithdrawalConstraintSpec
    asset_class: StorageAssetClass = StorageAssetClass.GAS
    contract_mode: StorageContractMode = StorageContractMode.SERVICE_ONLY
    efficiency: StorageEfficiencySpec | None = None
    loss_spec: StandingLossSpec | None = None
    fuel_spec: FuelUseSpec | None = None
    ratchets: StorageRatchetSchedule | None = None
    cycling_constraint: CyclingConstraintSpec | None = None
    fixed_capacity_fee: FixedCapacityFeeSpec | None = None
    injection_fee: InjectionFeeSpec | None = None
    withdrawal_fee: WithdrawalFeeSpec | None = None
    throughput_fee: ThroughputFeeSpec | None = None
    terminal_spec: TerminalInventorySpec | None = None
    penalty_spec: StoragePenaltySpec | None = None
    dispatch_key: str = "storage_dispatch"
    strict_feasibility: bool = True
    position_side: OptionPositionSide = OptionPositionSide.HOLDER  # HOLDER = storage user, WRITER = operator
    rounding: RoundingConfig | None = None

    def __post_init__(self) -> None:
        super().__post_init__()
        ps = tuple(self.periods)
        if not ps:
            raise ValueError("BaseStoragePayoff requires at least one StoragePeriodSpec")
        seen: set[str] = set()
        for p in ps:
            if not isinstance(p, StoragePeriodSpec):
                raise TypeError("All periods must be StoragePeriodSpec instances")
            if p.period_id in seen:
                raise ValueError(f"Duplicate storage period_id: {p.period_id!r}")
            seen.add(p.period_id)
        object.__setattr__(self, "periods", ps)
        object.__setattr__(self, "currency", _normalize_ccy(self.currency, "currency"))
        iu = _text(self.inventory_unit, "inventory_unit")
        validate_unit_string(iu)
        object.__setattr__(self, "inventory_unit", iu)

        imin = _exact_decimal(self.min_inventory, "min_inventory")
        imax = _exact_decimal(self.max_inventory, "max_inventory")
        i0 = _exact_decimal(self.initial_inventory, "initial_inventory")
        if imin < Decimal("0") or imax < imin:
            raise ValueError(f"Invalid inventory bounds [{imin}, {imax}]")
        if i0 < imin or i0 > imax:
            raise ValueError(f"initial_inventory ({i0}) must lie within [{imin}, {imax}]")
        object.__setattr__(self, "min_inventory", imin)
        object.__setattr__(self, "max_inventory", imax)
        object.__setattr__(self, "initial_inventory", i0)

        if not isinstance(self.injection_constraint, InjectionConstraintSpec):
            raise TypeError("injection_constraint must be an InjectionConstraintSpec")
        if not isinstance(self.withdrawal_constraint, WithdrawalConstraintSpec):
            raise TypeError("withdrawal_constraint must be a WithdrawalConstraintSpec")
        ac = self.asset_class if isinstance(self.asset_class, StorageAssetClass) else StorageAssetClass(str(self.asset_class))
        cm = self.contract_mode if isinstance(self.contract_mode, StorageContractMode) else StorageContractMode(str(self.contract_mode))
        object.__setattr__(self, "asset_class", ac)
        object.__setattr__(self, "contract_mode", cm)
        object.__setattr__(self, "dispatch_key", _text(self.dispatch_key, "dispatch_key"))
        pos = (
            self.position_side
            if isinstance(self.position_side, OptionPositionSide)
            else OptionPositionSide(str(self.position_side))
        )
        object.__setattr__(self, "position_side", pos)

    def get_underlying_references(self) -> tuple[str, ...]:
        refs: list[str] = []
        for p in self.periods:
            for k in (p.price_key, p.injection_price_key, p.withdrawal_price_key):
                if k is not None:
                    refs.append(k)
        return tuple(dict.fromkeys(refs))

    def get_dependencies(self) -> tuple[PayoffDependency, ...]:
        deps: list[PayoffDependency] = [
            PayoffDependency(
                dependency_id=f"{self.payoff_id}:dispatch",
                dependency_kind="dispatch_schedule",
                target_reference=self.dispatch_key,
            )
        ]
        if self.contract_mode is StorageContractMode.MERCHANT_MARGIN:
            for ref in self.get_underlying_references():
                deps.append(
                    PayoffDependency(
                        dependency_id=f"{self.payoff_id}:price:{ref}",
                        dependency_kind="observable",
                        target_reference=ref,
                    )
                )
        return tuple(deps)

    def _resolve_initial_state(self, context: Any) -> StorageInventoryState:
        if isinstance(context, dict) and isinstance(context.get("storage_state"), StorageInventoryState):
            return context["storage_state"]
        pstate = extract_payoff_state(context)
        if pstate is not None and pstate.inventory_level is not None:
            return StorageInventoryState.from_payoff_state(pstate)
        return StorageInventoryState(inventory_level=self.initial_inventory)

    def evaluate_schedule(self, context: Any) -> StorageScheduleEvaluation:
        period_ids = [p.period_id for p in self.periods]
        dispatch = extract_storage_dispatch(context, period_ids, dispatch_key=self.dispatch_key)
        init_state = self._resolve_initial_state(context)
        return evaluate_storage_schedule(
            periods=self.periods,
            dispatch=dispatch,
            initial_state=init_state,
            default_min_inventory=self.min_inventory,
            default_max_inventory=self.max_inventory,
            injection_constraint=self.injection_constraint,
            withdrawal_constraint=self.withdrawal_constraint,
            include_commodity_margin=(self.contract_mode is StorageContractMode.MERCHANT_MARGIN),
            efficiency=self.efficiency,
            loss_spec=self.loss_spec,
            fuel_spec=self.fuel_spec,
            ratchets=self.ratchets,
            cycling_constraint=self.cycling_constraint,
            fixed_capacity_fee_spec=self.fixed_capacity_fee,
            injection_fee_spec=self.injection_fee,
            withdrawal_fee_spec=self.withdrawal_fee,
            throughput_fee_spec=self.throughput_fee,
            terminal_spec=self.terminal_spec,
            penalty_spec=self.penalty_spec,
            context=context,
        )

    def evaluate(self, context: Any) -> PayoffResult:
        eval_mode = _extract_mode(context)
        se = self.evaluate_schedule(context)

        if not se.is_complete or se.net_cash_flow is None:
            return PayoffResult(
                payoff_id=self.payoff_id,
                status=EvaluationStatus.PARTIAL if se.is_partial else EvaluationStatus.UNRESOLVED,
                outcome_type=PayoffOutcomeType.COMPOSITE,
                mode=eval_mode,
                value=None,
                quantity=se.final_state.inventory_level,
                unit=self.inventory_unit,
                currency=self.currency,
                unresolved_requirements=se.unresolved,
                diagnostics=(
                    f"asset_class={self.asset_class.value}",
                    f"contract_mode={self.contract_mode.value}",
                    f"current_inventory={format(se.final_state.inventory_level.normalize(), 'f')}",
                    *se.violations,
                ),
            )

        if self.strict_feasibility and not se.is_feasible:
            return PayoffResult(
                payoff_id=self.payoff_id,
                status=EvaluationStatus.INVALID,
                outcome_type=PayoffOutcomeType.COMPOSITE,
                mode=eval_mode,
                value=None,
                quantity=se.final_state.inventory_level,
                unit=self.inventory_unit,
                currency=self.currency,
                diagnostics=("feasible=False", *se.violations),
            )

        signed_cash = apply_rounding(se.net_cash_flow * self.position_side.sign, self.rounding, unit=self.currency)
        comps: list[PayoffResult] = [
            PayoffResult(
                payoff_id=f"{self.payoff_id}:cash_component",
                status=EvaluationStatus.COMPLETE,
                outcome_type=PayoffOutcomeType.CASH,
                mode=eval_mode,
                value=signed_cash,
                currency=self.currency,
                unit=self.currency,
                diagnostics=(
                    f"trading_margin={format(se.trading_margin_total.normalize(), 'f')}",
                    f"variable_fees={format(se.variable_fees_total.normalize(), 'f')}",
                    f"fixed_capacity_fee={format(se.fixed_capacity_fee.normalize(), 'f')}",
                    f"terminal_cash={format(se.terminal_cash_value.normalize(), 'f')}",
                ),
            )
        ]

        if self.contract_mode is StorageContractMode.SERVICE_ONLY:
            comps.append(
                PayoffResult(
                    payoff_id=f"{self.payoff_id}:storage_service",
                    status=EvaluationStatus.COMPLETE,
                    outcome_type=PayoffOutcomeType.SERVICE,
                    mode=eval_mode,
                    value=None,
                    quantity=se.final_state.cumulative_throughput,
                    unit=self.inventory_unit,
                    currency=self.currency,
                )
            )

        res_phys = se.terminal_outcome.residual_physical_inventory if se.terminal_outcome is not None else se.final_state.inventory_level
        if res_phys > Decimal("0"):
            comps.append(
                PayoffResult(
                    payoff_id=f"{self.payoff_id}:terminal_inventory",
                    status=EvaluationStatus.COMPLETE,
                    outcome_type=PayoffOutcomeType.QUANTITY,
                    mode=eval_mode,
                    value=None,
                    quantity=res_phys,
                    unit=self.inventory_unit,
                    currency=self.currency,
                )
            )

        # In SERVICE_ONLY mode or when residual physical inventory remains, keep top-level outcome COMPOSITE
        top_value = signed_cash if (self.contract_mode is StorageContractMode.MERCHANT_MARGIN and res_phys == Decimal("0")) else None
        return PayoffResult(
            payoff_id=self.payoff_id,
            status=EvaluationStatus.COMPLETE,
            outcome_type=PayoffOutcomeType.COMPOSITE,
            mode=eval_mode,
            value=top_value,
            quantity=se.final_state.inventory_level,
            unit=self.inventory_unit,
            currency=self.currency,
            component_results=tuple(comps),
            diagnostics=(
                f"asset_class={self.asset_class.value}",
                f"contract_mode={self.contract_mode.value}",
                f"net_cash_flow={format(signed_cash.normalize(), 'f')}",
                f"terminal_inventory={format(se.final_state.inventory_level.normalize(), 'f')}",
                f"cumulative_losses={format(se.final_state.cumulative_losses.normalize(), 'f')}",
            ),
        )
