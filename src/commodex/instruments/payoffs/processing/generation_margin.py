"""Power generation margin payoff converting fuel and emissions exposure into electricity (Section 22.3)."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal

from .base import ProcessCategory, ProcessStreamSpec
from .emissions_adjustment import EmissionsAdjustmentSpec
from .heat_rate import HeatRateSpec
from .processing_margin import ProcessingMarginPayoff

__all__ = ("GenerationMarginPayoff",)


@dataclass(frozen=True, kw_only=True)
class GenerationMarginPayoff(ProcessingMarginPayoff):
    """Power generation input-output margin (fuel + carbon emissions -> electricity)."""

    process_category: ProcessCategory = ProcessCategory.POWER_GENERATION
    run_unit: str = "MWh"

    @classmethod
    def from_heat_rate(
        cls,
        *,
        payoff_id: str,
        currency: str,
        power_price_key: str,
        fuel_price_key: str,
        fuel_commodity: str,
        heat_rate_spec: HeatRateSpec,
        emissions_spec: EmissionsAdjustmentSpec | None = None,
        run_quantity: Decimal | None = Decimal("1"),
        run_quantity_key: str | None = None,
        variable_operating_cost_per_unit: Decimal = Decimal("0"),
        fixed_operating_cost: Decimal = Decimal("0"),
        **kwargs,
    ) -> GenerationMarginPayoff:
        """Build a power-generation margin payoff directly from a :class:`HeatRateSpec` and optional emissions spec."""
        return cls(
            payoff_id=payoff_id,
            currency=currency,
            run_unit=heat_rate_spec.power_unit,
            run_quantity=run_quantity,
            run_quantity_key=run_quantity_key,
            input_streams=(
                ProcessStreamSpec(
                    stream_id="fuel",
                    commodity_reference=fuel_commodity,
                    price_key=fuel_price_key,
                    ratio_per_run_unit=heat_rate_spec.effective_heat_rate,
                    unit=heat_rate_spec.fuel_unit,
                ),
            ),
            output_streams=(
                ProcessStreamSpec(
                    stream_id="electricity",
                    commodity_reference="POWER",
                    price_key=power_price_key,
                    ratio_per_run_unit=Decimal("1"),
                    unit=heat_rate_spec.power_unit,
                ),
            ),
            emissions_spec=emissions_spec,
            variable_operating_cost_per_unit=variable_operating_cost_per_unit,
            fixed_operating_cost=fixed_operating_cost,
            **kwargs,
        )
