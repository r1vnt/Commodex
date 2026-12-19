"""Battery Energy Storage System (BESS) dispatch payoff with SoC, efficiency, self-discharge, and cycling (Section 21.2)."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal

from .base import BaseStoragePayoff, StorageAssetClass, StorageContractMode
from .cycling import CyclingConstraintSpec
from .efficiency import StorageEfficiencySpec
from .injection import InjectionConstraintSpec
from .losses import StandingLossSpec
from .throughput_fee import ThroughputFeeBasis, ThroughputFeeSpec
from .withdrawal import WithdrawalConstraintSpec

__all__ = ("BatteryDispatchPayoff",)


@dataclass(frozen=True, kw_only=True)
class BatteryDispatchPayoff(BaseStoragePayoff):
    """Battery energy storage dispatch payoff supporting round-trip efficiency, SoC bounds, self-discharge, and FEC cycling."""

    asset_class: StorageAssetClass = StorageAssetClass.BATTERY
    contract_mode: StorageContractMode = StorageContractMode.MERCHANT_MARGIN
    inventory_unit: str = "MWh"

    def __post_init__(self) -> None:
        if self.asset_class is not StorageAssetClass.BATTERY:
            raise ValueError("BatteryDispatchPayoff requires asset_class=BATTERY")
        super().__post_init__()

    @classmethod
    def create_bess(
        cls,
        *,
        payoff_id: str,
        periods,
        currency: str,
        energy_capacity_mwh: Decimal,
        max_charge_mwh_per_period: Decimal,
        max_discharge_mwh_per_period: Decimal,
        min_soc_fraction: Decimal = Decimal("0.10"),
        max_soc_fraction: Decimal = Decimal("0.90"),
        initial_soc_fraction: Decimal = Decimal("0.50"),
        charge_efficiency: Decimal = Decimal("0.95"),
        discharge_efficiency: Decimal = Decimal("0.95"),
        self_discharge_rate: Decimal = Decimal("0"),
        max_cycles: Decimal | None = None,
        degradation_cost_per_mwh: Decimal = Decimal("0"),
        **kwargs,
    ) -> BatteryDispatchPayoff:
        """Convenience constructor building a BESS dispatch payoff from standard battery engineering specs."""
        min_inv = energy_capacity_mwh * min_soc_fraction
        max_inv = energy_capacity_mwh * max_soc_fraction
        init_inv = energy_capacity_mwh * initial_soc_fraction
        usable = max_inv - min_inv
        cyc = CyclingConstraintSpec(usable_capacity=usable, max_cycles=max_cycles) if max_cycles is not None else None
        tp = (
            ThroughputFeeSpec(rate_per_unit=degradation_cost_per_mwh, basis=ThroughputFeeBasis.WITHDRAWAL_ONLY)
            if degradation_cost_per_mwh > Decimal("0")
            else None
        )
        return cls(
            payoff_id=payoff_id,
            periods=tuple(periods),
            currency=currency,
            inventory_unit="MWh",
            min_inventory=min_inv,
            max_inventory=max_inv,
            initial_inventory=init_inv,
            injection_constraint=InjectionConstraintSpec(max_injection_rate=max_charge_mwh_per_period),
            withdrawal_constraint=WithdrawalConstraintSpec(max_withdrawal_rate=max_discharge_mwh_per_period),
            efficiency=StorageEfficiencySpec(
                injection_efficiency=charge_efficiency, withdrawal_efficiency=discharge_efficiency
            ),
            loss_spec=StandingLossSpec(proportional_loss_rate=self_discharge_rate, loss_description="self_discharge")
            if self_discharge_rate > Decimal("0")
            else None,
            cycling_constraint=cyc,
            throughput_fee=tp,
            **kwargs,
        )
