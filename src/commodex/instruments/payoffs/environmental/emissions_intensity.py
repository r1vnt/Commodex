"""Emissions-intensity-linked bonus/malus payoff (Section 25.1)."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from typing import Any

from ...observables.environmental.emissions_intensity import EmissionsIntensityObservation
from ...specifications.identifiers import _text
from ..enums import EvaluationStatus, PayoffOutcomeType
from ..linear.base import _extract_mode, apply_rounding, resolve_linear_input
from ..primitives.types import _exact_decimal
from ..types import PayoffDependency, PayoffResult
from .base import BaseEnvironmentalPayoff, resolve_environmental_object

__all__ = ("EmissionsIntensityPayoff",)

_ZERO = Decimal("0")


@dataclass(frozen=True, kw_only=True)
class EmissionsIntensityPayoff(BaseEnvironmentalPayoff):
    """Intensity-linked adjustment ``Q * (I_benchmark - I_observed) * rate`` (cleaner = bonus, dirtier = charge)."""

    activity_quantity_key: str
    observed_intensity_key: str
    benchmark_intensity: Decimal
    price_per_intensity_unit: Decimal | None = None
    price_per_intensity_unit_key: str | None = None
    bonus_only: bool = False  # If True, floors negative malus at 0
    malus_only: bool = False  # If True, caps positive bonus at 0

    def __post_init__(self) -> None:
        super().__post_init__()
        object.__setattr__(self, "activity_quantity_key", _text(self.activity_quantity_key, "activity_quantity_key"))
        object.__setattr__(self, "observed_intensity_key", _text(self.observed_intensity_key, "observed_intensity_key"))
        bi = _exact_decimal(self.benchmark_intensity, "benchmark_intensity")
        if bi < _ZERO:
            raise ValueError("benchmark_intensity must be >= 0")
        object.__setattr__(self, "benchmark_intensity", bi)
        if self.price_per_intensity_unit is not None:
            r = _exact_decimal(self.price_per_intensity_unit, "price_per_intensity_unit")
            if r < _ZERO:
                raise ValueError("price_per_intensity_unit must be >= 0")
            object.__setattr__(self, "price_per_intensity_unit", r)
        if self.price_per_intensity_unit_key is not None:
            object.__setattr__(
                self, "price_per_intensity_unit_key", _text(self.price_per_intensity_unit_key, "price_per_intensity_unit_key")
            )
        if self.price_per_intensity_unit is None and self.price_per_intensity_unit_key is None:
            raise ValueError("EmissionsIntensityPayoff requires price_per_intensity_unit or price_per_intensity_unit_key")
        if self.bonus_only and self.malus_only:
            raise ValueError("bonus_only and malus_only cannot both be True")

    def get_dependencies(self) -> tuple[PayoffDependency, ...]:
        deps = [
            PayoffDependency(
                dependency_id=f"{self.payoff_id}:activity",
                dependency_kind="observable",
                target_reference=self.activity_quantity_key,
            ),
            PayoffDependency(
                dependency_id=f"{self.payoff_id}:intensity",
                dependency_kind="environmental_observable",
                target_reference=self.observed_intensity_key,
            ),
        ]
        if self.price_per_intensity_unit_key is not None:
            deps.append(
                PayoffDependency(
                    dependency_id=f"{self.payoff_id}:rate",
                    dependency_kind="observable",
                    target_reference=self.price_per_intensity_unit_key,
                )
            )
        return tuple(deps)

    def evaluate(self, context: Any) -> PayoffResult:
        eval_mode = _extract_mode(context)
        q, ok_q = resolve_linear_input(context, self.activity_quantity_key)

        raw_i, ok_ri = resolve_environmental_object(context, self.observed_intensity_key)
        obs_i: Decimal | None = None
        if ok_ri and isinstance(raw_i, EmissionsIntensityObservation):
            obs_i = raw_i.intensity_value
        else:
            val_i, ok_i = resolve_linear_input(context, self.observed_intensity_key)
            if ok_i:
                obs_i = val_i

        rate, ok_r = resolve_linear_input(
            context,
            self.price_per_intensity_unit_key,
            static_value=None if self.price_per_intensity_unit_key is not None else self.price_per_intensity_unit,
            is_parameter=True,
        )
        missing = [
            *([] if (ok_q and q is not None) else [self.activity_quantity_key]),
            *([] if obs_i is not None else [self.observed_intensity_key]),
            *([] if (ok_r and rate is not None) else [self.price_per_intensity_unit_key or "price_per_intensity_unit"]),
        ]
        if missing or q is None or obs_i is None or rate is None:
            return PayoffResult(
                payoff_id=self.payoff_id,
                status=EvaluationStatus.UNRESOLVED,
                outcome_type=PayoffOutcomeType.CASH,
                mode=eval_mode,
                value=None,
                currency=self.currency,
                unresolved_requirements=tuple(missing),
            )

        diff = self.benchmark_intensity - obs_i
        if self.bonus_only and diff < _ZERO:
            diff = _ZERO
        if self.malus_only and diff > _ZERO:
            diff = _ZERO

        amt = q * diff * rate
        signed = apply_rounding(
            amt * self.contract_multiplier * self.position_side.sign, self.rounding, unit=self.currency
        )
        return PayoffResult(
            payoff_id=self.payoff_id,
            status=EvaluationStatus.COMPLETE,
            outcome_type=PayoffOutcomeType.CASH,
            mode=eval_mode,
            value=signed,
            quantity=q * self.contract_multiplier,
            currency=self.currency,
            unit=self.currency,
            diagnostics=(
                f"benchmark_intensity={format(self.benchmark_intensity.normalize(), 'f')}",
                f"observed_intensity={format(obs_i.normalize(), 'f')}",
                f"intensity_delta={format(diff.normalize(), 'f')}",
            ),
        )
