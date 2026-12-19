"""Demurrage payoff ``C_demurrage = R_demurrage * max(T_counted - T_allowed, 0)`` (Section 23.2)."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from typing import Any

from ...observables.logistics.laytime import LaytimeObservation
from ...specifications.identifiers import _text
from ..enums import EvaluationStatus, PayoffOutcomeType
from ..linear.base import _extract_mode, apply_rounding, resolve_linear_input
from ..primitives.types import _exact_decimal
from ..types import PayoffDependency, PayoffResult
from .base import (
    BaseFreightPayoff,
    FreightQuantityBasis,
    LaytimeTimeUnit,
    convert_time_duration,
    convert_time_rate,
)
from .laytime import LaytimePortSpec, evaluate_laytime_ports

__all__ = (
    "DemurrageEscalationTier",
    "compute_demurrage",
    "DemurragePayoff",
)

_ZERO = Decimal("0")


@dataclass(frozen=True, slots=True, kw_only=True)
class DemurrageEscalationTier:
    """Optional stepped demurrage rate tier applying after cumulative demurrage exceeds ``from_duration``."""

    from_duration: Decimal  # Threshold in payoff's rate_time_unit (e.g. after 5 days on demurrage)
    rate_multiplier: Decimal  # Multiplier on base demurrage rate (e.g. 1.25 = 125% rate)

    def __post_init__(self) -> None:
        fd = _exact_decimal(self.from_duration, "from_duration")
        if fd < _ZERO:
            raise ValueError("from_duration must be >= 0")
        rm = _exact_decimal(self.rate_multiplier, "rate_multiplier")
        if rm < _ZERO:
            raise ValueError("rate_multiplier must be >= 0")
        object.__setattr__(self, "from_duration", fd)
        object.__setattr__(self, "rate_multiplier", rm)


def compute_demurrage(
    counted_laytime: Decimal,
    allowed_laytime: Decimal,
    demurrage_rate: Decimal,
    *,
    laytime_unit: LaytimeTimeUnit = LaytimeTimeUnit.HOURS,
    rate_time_unit: LaytimeTimeUnit = LaytimeTimeUnit.DAYS,
    escalation_tiers: tuple[DemurrageEscalationTier, ...] = (),
    demurrage_cap: Decimal | None = None,
) -> tuple[Decimal, Decimal]:
    """Compute ``(demurrage_amount, excess_duration_in_rate_unit)`` with exact unit alignment."""
    tc = _exact_decimal(counted_laytime, "counted_laytime")
    ta = _exact_decimal(allowed_laytime, "allowed_laytime")
    rate = _exact_decimal(demurrage_rate, "demurrage_rate")
    if tc < _ZERO or ta < _ZERO or rate < _ZERO:
        raise ValueError("counted_laytime, allowed_laytime, and demurrage_rate must be >= 0")

    excess_in_laytime_unit = max(tc - ta, _ZERO)
    excess = convert_time_duration(excess_in_laytime_unit, laytime_unit, rate_time_unit)
    if excess == _ZERO:
        return _ZERO, _ZERO

    if not escalation_tiers:
        amount = rate * excess
    else:
        ordered = sorted(escalation_tiers, key=lambda t: t.from_duration)
        amount = _ZERO
        prev = _ZERO
        current_mult = Decimal("1")
        for tier in ordered:
            if excess <= tier.from_duration:
                break
            band = tier.from_duration - prev
            if band > _ZERO:
                amount += band * rate * current_mult
            prev = tier.from_duration
            current_mult = tier.rate_multiplier
        if excess > prev:
            amount += (excess - prev) * rate * current_mult

    if demurrage_cap is not None:
        cap = _exact_decimal(demurrage_cap, "demurrage_cap")
        if amount > cap:
            amount = cap
    return amount, excess


@dataclass(frozen=True, kw_only=True)
class DemurragePayoff(BaseFreightPayoff):
    """Contractual demurrage payoff ``R_demurrage * max(T_counted - T_allowed, 0)``.

    Consumes either structured operational :class:`LaytimePortSpec` statements (supporting
    NOR commencement, SHEX/WWD exclusions, reversible laytime, and once-on-demurrage rules),
    a :class:`LaytimeObservation` lookup key, or explicitly pre-counted chargeable laytime keys.
    """

    quantity_basis: FreightQuantityBasis = FreightQuantityBasis.DAYS
    quantity_unit: str = "day"
    demurrage_rate: Decimal | None = None
    demurrage_rate_key: str | None = None
    rate_time_unit: LaytimeTimeUnit = LaytimeTimeUnit.DAYS
    laytime_unit: LaytimeTimeUnit = LaytimeTimeUnit.HOURS
    # Mode A: structured operational laytime port statements
    laytime_ports: tuple[LaytimePortSpec, ...] = ()
    reversible_laytime: bool = False
    # Mode B: direct LaytimeObservation key in context
    laytime_observation_key: str | None = None
    # Mode C: explicitly counted chargeable laytime & allowed laytime
    counted_laytime_key: str | None = None
    allowed_laytime: Decimal | None = None
    allowed_laytime_key: str | None = None
    escalation_tiers: tuple[DemurrageEscalationTier, ...] = ()
    demurrage_cap: Decimal | None = None

    def __post_init__(self) -> None:
        super().__post_init__()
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
        object.__setattr__(self, "rate_time_unit", rtu)
        object.__setattr__(self, "laytime_unit", ltu)
        if self.demurrage_rate is not None:
            dr = _exact_decimal(self.demurrage_rate, "demurrage_rate")
            if dr < _ZERO:
                raise ValueError("demurrage_rate must be >= 0")
            object.__setattr__(self, "demurrage_rate", dr)
        if self.demurrage_rate_key is not None:
            object.__setattr__(self, "demurrage_rate_key", _text(self.demurrage_rate_key, "demurrage_rate_key"))
        if self.demurrage_rate is None and self.demurrage_rate_key is None:
            raise ValueError("DemurragePayoff requires demurrage_rate or demurrage_rate_key")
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
        if not ports and self.laytime_observation_key is None and self.counted_laytime_key is None:
            raise ValueError(
                "DemurragePayoff requires laytime_ports, laytime_observation_key, or counted_laytime_key"
            )
        if self.counted_laytime_key is not None and self.allowed_laytime is None and self.allowed_laytime_key is None:
            raise ValueError("counted_laytime_key requires allowed_laytime or allowed_laytime_key")
        tiers = tuple(self.escalation_tiers)
        for t in tiers:
            if not isinstance(t, DemurrageEscalationTier):
                raise TypeError("escalation_tiers must contain DemurrageEscalationTier instances")
        object.__setattr__(self, "escalation_tiers", tiers)
        if self.demurrage_cap is not None:
            cap = _exact_decimal(self.demurrage_cap, "demurrage_cap")
            if cap < _ZERO:
                raise ValueError("demurrage_cap must be >= 0")
            object.__setattr__(self, "demurrage_cap", cap)

    def get_dependencies(self) -> tuple[PayoffDependency, ...]:
        deps: list[PayoffDependency] = []
        for name, key in (
            ("demurrage_rate", self.demurrage_rate_key),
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
        rate, ok_r = resolve_linear_input(
            context,
            self.demurrage_rate_key,
            static_value=None if self.demurrage_rate_key is not None else self.demurrage_rate,
            is_parameter=True,
        )
        missing: list[str] = [] if (ok_r and rate is not None) else [self.demurrage_rate_key or "demurrage_rate"]

        dem_hours: Decimal | None = None
        counted_for_diag: Decimal | None = None
        allowed_for_diag: Decimal | None = None

        if self.laytime_ports:
            ev = evaluate_laytime_ports(self.laytime_ports, reversible=self.reversible_laytime)
            dem_hours = ev.demurrage_hours
            counted_for_diag = ev.counted_hours
            allowed_for_diag = ev.allowed_hours
        elif self.laytime_observation_key is not None:
            raw_obs = self._resolve_raw_object(context, self.laytime_observation_key)
            if raw_obs is None:
                missing.append(self.laytime_observation_key)
            elif not isinstance(raw_obs, LaytimeObservation):
                raise TypeError(
                    f"Expected LaytimeObservation for {self.laytime_observation_key!r} (got {type(raw_obs).__name__})"
                )
            else:
                port = LaytimePortSpec(
                    port_id=raw_obs.port_id,
                    observation=raw_obs,
                    allowed_laytime=self.allowed_laytime,
                    time_unit=self.laytime_unit,
                )
                ev = evaluate_laytime_ports((port,), reversible=False)
                dem_hours = ev.demurrage_hours
                counted_for_diag = ev.counted_hours
                allowed_for_diag = ev.allowed_hours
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
                dem_hours = max(tc_hrs - ta_hrs, _ZERO)
                counted_for_diag = tc_hrs
                allowed_for_diag = ta_hrs

        if missing or rate is None or dem_hours is None:
            return PayoffResult(
                payoff_id=self.payoff_id,
                status=EvaluationStatus.UNRESOLVED,
                outcome_type=PayoffOutcomeType.CASH,
                mode=eval_mode,
                value=None,
                currency=self.currency,
                unresolved_requirements=tuple(dict.fromkeys(missing)),
            )

        amount, excess_in_rate_unit = compute_demurrage(
            dem_hours,
            _ZERO,
            rate,
            laytime_unit=LaytimeTimeUnit.HOURS,
            rate_time_unit=self.rate_time_unit,
            escalation_tiers=self.escalation_tiers,
            demurrage_cap=self.demurrage_cap,
        )
        signed = apply_rounding(
            amount * self.contract_multiplier * self.position_side.sign, self.rounding, unit=self.currency
        )
        hourly_rate = convert_time_rate(rate, self.rate_time_unit, LaytimeTimeUnit.HOURS)
        return PayoffResult(
            payoff_id=self.payoff_id,
            status=EvaluationStatus.COMPLETE,
            outcome_type=PayoffOutcomeType.CASH,
            mode=eval_mode,
            value=signed,
            quantity=excess_in_rate_unit * self.contract_multiplier,
            currency=self.currency,
            unit=self.currency,
            diagnostics=(
                f"demurrage_hours={format(dem_hours.normalize(), 'f')}",
                f"counted_hours={format((counted_for_diag or _ZERO).normalize(), 'f')}",
                f"allowed_hours={format((allowed_for_diag or _ZERO).normalize(), 'f')}",
                f"hourly_demurrage_rate={format(hourly_rate.normalize(), 'f')}",
            ),
        )
