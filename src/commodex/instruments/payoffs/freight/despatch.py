"""Despatch payoff — contractual time-saving payment (WTS / ATS, half-demurrage, or free despatch) (Section 23.1)."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from enum import StrEnum
from typing import Any

from ...observables.logistics.laytime import LaytimeObservation
from ...specifications.identifiers import _text
from ..enums import EvaluationStatus, PayoffOutcomeType
from ..linear.base import _extract_mode, apply_rounding, resolve_linear_input
from ..primitives.types import _exact_decimal
from ..types import PayoffDependency, PayoffResult
from .base import BaseFreightPayoff, FreightQuantityBasis, LaytimeTimeUnit, convert_time_duration
from .laytime import LaytimePortSpec, evaluate_laytime_ports

__all__ = (
    "DespatchBasis",
    "compute_despatch",
    "DespatchPayoff",
)

_ZERO = Decimal("0")


class DespatchBasis(StrEnum):
    """Contractual despatch time-saving basis."""

    WORKING_TIME_SAVED = "working_time_saved"  # WTS: T_allowed - T_counted
    ALL_TIME_SAVED = "all_time_saved"  # ATS: WTS + saved excluded weekend/holiday hours


def compute_despatch(
    counted_laytime: Decimal,
    allowed_laytime: Decimal,
    despatch_rate: Decimal,
    *,
    laytime_unit: LaytimeTimeUnit = LaytimeTimeUnit.HOURS,
    rate_time_unit: LaytimeTimeUnit = LaytimeTimeUnit.DAYS,
    extra_all_time_saved: Decimal = _ZERO,
    free_despatch: bool = False,
) -> tuple[Decimal, Decimal]:
    """Compute ``(despatch_amount, saved_duration_in_rate_unit)``."""
    if free_despatch:
        return _ZERO, _ZERO
    tc = _exact_decimal(counted_laytime, "counted_laytime")
    ta = _exact_decimal(allowed_laytime, "allowed_laytime")
    rate = _exact_decimal(despatch_rate, "despatch_rate")
    extra = _exact_decimal(extra_all_time_saved, "extra_all_time_saved")
    if tc < _ZERO or ta < _ZERO or rate < _ZERO or extra < _ZERO:
        raise ValueError("counted_laytime, allowed_laytime, despatch_rate, and extra_all_time_saved must be >= 0")

    saved_raw = max(ta - tc, _ZERO)
    if saved_raw == _ZERO:
        return _ZERO, _ZERO
    total_saved = saved_raw + extra
    saved_in_rate_unit = convert_time_duration(total_saved, laytime_unit, rate_time_unit)
    return rate * saved_in_rate_unit, saved_in_rate_unit


@dataclass(frozen=True, kw_only=True)
class DespatchPayoff(BaseFreightPayoff):
    """Contractual despatch payment for completing loading/discharge ahead of allowed laytime."""

    quantity_basis: FreightQuantityBasis = FreightQuantityBasis.DAYS
    quantity_unit: str = "day"
    despatch_basis: DespatchBasis = DespatchBasis.WORKING_TIME_SAVED
    despatch_rate: Decimal | None = None
    despatch_rate_key: str | None = None
    demurrage_rate: Decimal | None = None
    despatch_fraction_of_demurrage: Decimal = Decimal("0.5")  # Standard DHD = half demurrage
    free_despatch: bool = False
    rate_time_unit: LaytimeTimeUnit = LaytimeTimeUnit.DAYS
    laytime_unit: LaytimeTimeUnit = LaytimeTimeUnit.HOURS
    laytime_ports: tuple[LaytimePortSpec, ...] = ()
    reversible_laytime: bool = False
    laytime_observation_key: str | None = None
    counted_laytime_key: str | None = None
    allowed_laytime: Decimal | None = None
    allowed_laytime_key: str | None = None

    def __post_init__(self) -> None:
        super().__post_init__()
        db = (
            self.despatch_basis
            if isinstance(self.despatch_basis, DespatchBasis)
            else DespatchBasis(str(self.despatch_basis))
        )
        rtu = (
            self.rate_time_unit
            if isinstance(self.rate_time_unit, LaytimeTimeUnit)
            else LaytimeTimeUnit(str(self.rate_time_unit))
        )
        ltu = (
            self.laytime_unit
            if isinstance(self.laytime_unit, LaytimeTimeUnit)
            else LaytimeTimeUnit(str(self.laytime_unit))
        )
        object.__setattr__(self, "despatch_basis", db)
        object.__setattr__(self, "rate_time_unit", rtu)
        object.__setattr__(self, "laytime_unit", ltu)

        frac = _exact_decimal(self.despatch_fraction_of_demurrage, "despatch_fraction_of_demurrage")
        if frac < _ZERO or frac > Decimal("1"):
            raise ValueError("despatch_fraction_of_demurrage must lie in [0, 1]")
        object.__setattr__(self, "despatch_fraction_of_demurrage", frac)

        if self.despatch_rate is not None:
            dr = _exact_decimal(self.despatch_rate, "despatch_rate")
            if dr < _ZERO:
                raise ValueError("despatch_rate must be >= 0")
            object.__setattr__(self, "despatch_rate", dr)
        if self.demurrage_rate is not None:
            dem = _exact_decimal(self.demurrage_rate, "demurrage_rate")
            if dem < _ZERO:
                raise ValueError("demurrage_rate must be >= 0")
            object.__setattr__(self, "demurrage_rate", dem)
        if self.despatch_rate_key is not None:
            object.__setattr__(self, "despatch_rate_key", _text(self.despatch_rate_key, "despatch_rate_key"))
        if not self.free_despatch and self.despatch_rate is None and self.despatch_rate_key is None and self.demurrage_rate is None:
            raise ValueError("DespatchPayoff requires despatch_rate, despatch_rate_key, demurrage_rate, or free_despatch=True")

        ports = tuple(self.laytime_ports)
        for p in ports:
            if not isinstance(p, LaytimePortSpec):
                raise TypeError("laytime_ports must contain LaytimePortSpec instances")
        object.__setattr__(self, "laytime_ports", ports)
        if self.laytime_observation_key is not None:
            object.__setattr__(
                self, "laytime_observation_key", _text(self.laytime_observation_key, "laytime_observation_key")
            )
        if self.counted_laytime_key is not None:
            object.__setattr__(self, "counted_laytime_key", _text(self.counted_laytime_key, "counted_laytime_key"))
        if self.allowed_laytime is not None:
            al = _exact_decimal(self.allowed_laytime, "allowed_laytime")
            if al < _ZERO:
                raise ValueError("allowed_laytime must be >= 0")
            object.__setattr__(self, "allowed_laytime", al)
        if self.allowed_laytime_key is not None:
            object.__setattr__(self, "allowed_laytime_key", _text(self.allowed_laytime_key, "allowed_laytime_key"))
        if not self.free_despatch and not ports and self.laytime_observation_key is None and self.counted_laytime_key is None:
            raise ValueError("DespatchPayoff requires laytime_ports, laytime_observation_key, or counted_laytime_key")

    def get_dependencies(self) -> tuple[PayoffDependency, ...]:
        deps: list[PayoffDependency] = []
        for name, key in (
            ("despatch_rate", self.despatch_rate_key),
            ("laytime_observation", self.laytime_observation_key),
            ("counted_laytime", self.counted_laytime_key),
            ("allowed_laytime", self.allowed_laytime_key),
        ):
            if key is not None:
                deps.append(
                    PayoffDependency(
                        dependency_id=f"{self.payoff_id}:{name}",
                        dependency_kind="logistics_observable",
                        target_reference=key,
                    )
                )
        return tuple(deps)

    def _resolve_raw_object(self, context: Any, key: str) -> Any:
        if context is None:
            return None
        if isinstance(context, dict):
            return context.get(key)
        if hasattr(context, "get_observation_value"):
            val, ok, _ = context.get_observation_value(key)
            if ok:
                return val
        params = getattr(context, "contractual_parameters", None)
        if params is not None:
            return params.get(key)
        return None

    def evaluate(self, context: Any) -> PayoffResult:
        eval_mode = _extract_mode(context)
        if self.free_despatch:
            return PayoffResult(
                payoff_id=self.payoff_id,
                status=EvaluationStatus.COMPLETE,
                outcome_type=PayoffOutcomeType.CASH,
                mode=eval_mode,
                value=_ZERO,
                quantity=_ZERO,
                currency=self.currency,
                unit=self.currency,
                diagnostics=("free_despatch=True",),
            )

        static_rate = (
            self.despatch_rate
            if self.despatch_rate is not None
            else (self.demurrage_rate * self.despatch_fraction_of_demurrage if self.demurrage_rate is not None else None)
        )
        rate, ok_r = resolve_linear_input(
            context,
            self.despatch_rate_key,
            static_value=None if self.despatch_rate_key is not None else static_rate,
            is_parameter=True,
        )
        missing: list[str] = [] if (ok_r and rate is not None) else [self.despatch_rate_key or "despatch_rate"]

        saved_hours: Decimal | None = None
        all_time = self.despatch_basis is DespatchBasis.ALL_TIME_SAVED

        if self.laytime_ports:
            ev = evaluate_laytime_ports(self.laytime_ports, reversible=self.reversible_laytime)
            saved_hours = ev.despatch_all_time_hours if all_time else ev.despatch_working_hours
        elif self.laytime_observation_key is not None:
            raw_obs = self._resolve_raw_object(context, self.laytime_observation_key)
            if raw_obs is None:
                missing.append(self.laytime_observation_key)
            elif not isinstance(raw_obs, LaytimeObservation):
                raise TypeError(f"Expected LaytimeObservation for {self.laytime_observation_key!r}")
            else:
                port = LaytimePortSpec(
                    port_id=raw_obs.port_id,
                    observation=raw_obs,
                    allowed_laytime=self.allowed_laytime,
                    time_unit=self.laytime_unit,
                )
                ev = evaluate_laytime_ports((port,), reversible=False)
                saved_hours = ev.despatch_all_time_hours if all_time else ev.despatch_working_hours
        else:
            tc, ok_c = resolve_linear_input(context, self.counted_laytime_key)
            ta, ok_a = resolve_linear_input(
                context,
                self.allowed_laytime_key,
                static_value=None if self.allowed_laytime_key is not None else self.allowed_laytime,
                is_parameter=True,
            )
            if not ok_c or tc is None:
                missing.append(self.counted_laytime_key or "counted_laytime")
            if not ok_a or ta is None:
                missing.append(self.allowed_laytime_key or "allowed_laytime")
            if tc is not None and ta is not None:
                tc_hrs = convert_time_duration(tc, self.laytime_unit, LaytimeTimeUnit.HOURS)
                ta_hrs = convert_time_duration(ta, self.laytime_unit, LaytimeTimeUnit.HOURS)
                saved_hours = max(ta_hrs - tc_hrs, _ZERO)

        if missing or rate is None or saved_hours is None:
            return PayoffResult(
                payoff_id=self.payoff_id,
                status=EvaluationStatus.UNRESOLVED,
                outcome_type=PayoffOutcomeType.CASH,
                mode=eval_mode,
                value=None,
                currency=self.currency,
                unresolved_requirements=tuple(dict.fromkeys(missing)),
            )

        amount, saved_in_rate_unit = compute_despatch(
            _ZERO,
            saved_hours,
            rate,
            laytime_unit=LaytimeTimeUnit.HOURS,
            rate_time_unit=self.rate_time_unit,
        )
        signed = apply_rounding(
            amount * self.contract_multiplier * self.position_side.sign, self.rounding, unit=self.currency
        )
        return PayoffResult(
            payoff_id=self.payoff_id,
            status=EvaluationStatus.COMPLETE,
            outcome_type=PayoffOutcomeType.CASH,
            mode=eval_mode,
            value=signed,
            quantity=saved_in_rate_unit * self.contract_multiplier,
            currency=self.currency,
            unit=self.currency,
            diagnostics=(
                f"despatch_basis={self.despatch_basis.value}",
                f"saved_hours={format(saved_hours.normalize(), 'f')}",
            ),
        )
