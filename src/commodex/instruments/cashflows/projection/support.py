"""Shared plumbing for the per-method projectors (deterministic, conditional, partial, scenario, unresolved).

:class:`SpecContext` bundles one :class:`~.models.FutureCashFlowSpec` with the
assumptions it is projected under and the facts every method needs: the
output currency, the perspective party and the nominal direction. It also
builds the pieces every method assembles: assumption metadata, optional FX
conversion, projected-or-scenario amounts and the :class:`~..base.CashFlow`
itself.
"""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from typing import Any

from ..amounts import AmountAssumption, ProjectedAmount, ScenarioAmount
from ..base import CashFlow
from ..direction import direction_for_party, resolve_signed_obligation
from ..enums import CalculationStatus, CashFlowDirection, CashFlowStatus, ObligationStatus
from ..identifiers import CurrencyCode
from ..metadata import CashFlowMetadata
from ..references import PartyReference
from ..status import CashFlowState
from .assumptions import ProjectionAssumptions
from .models import FutureCashFlowSpec, ProjectedCashFlowItem

__all__ = ["ZERO", "SpecContext", "resolve_numeric_inputs"]

ZERO = Decimal("0")


def resolve_numeric_inputs(
    spec: FutureCashFlowSpec,
    assumptions: ProjectionAssumptions,
) -> tuple[dict[str, Decimal], tuple[str, ...]]:
    """Values for ``spec.required_input_keys`` found in the assumptions, and the keys not found."""
    resolved: dict[str, Decimal] = {}
    missing: list[str] = []
    for key in spec.required_input_keys:
        hit = assumptions.lookup_numeric(key)
        if hit is None:
            missing.append(key)
        else:
            resolved[key] = hit[1]
    return resolved, tuple(missing)


@dataclass(frozen=True, slots=True)
class SpecContext:
    """One spec under one set of assumptions, as seen from one party."""

    spec: FutureCashFlowSpec
    assumptions: ProjectionAssumptions
    target_currency: CurrencyCode
    perspective: PartyReference | str
    nominal_direction: CashFlowDirection

    @classmethod
    def build(
        cls,
        spec: FutureCashFlowSpec,
        assumptions: ProjectionAssumptions,
        perspective_party: PartyReference | str | None = None,
    ) -> SpecContext:
        target = CurrencyCode(str(spec.target_settlement_currency or spec.currency))
        persp = perspective_party if perspective_party is not None else spec.nominal_payer
        return cls(
            spec, assumptions, target, persp,
            direction_for_party(persp, payer=spec.nominal_payer, receiver=spec.nominal_receiver),
        )

    def metadata(self, *, is_determined: bool, used_keys: tuple[str, ...]) -> CashFlowMetadata:
        """Projection method, determinacy, assumption timestamps, scenario, used keys and known terms."""
        a = self.assumptions
        attrs: dict[str, object] = {
            "projection_method": self.spec.method.value,
            "is_determined_obligation": is_determined,
            "market_observation_timestamp": a.market_observation_timestamp.isoformat(),
            "evaluation_timestamp": a.evaluation_timestamp.isoformat(),
            "missing_data_policy": a.missing_data_policy.value,
        }
        if a.scenario_id is not None:
            attrs["scenario_id"] = a.scenario_id
        if a.scenario_name is not None:
            attrs["scenario_name"] = a.scenario_name
        if used_keys:
            attrs["used_assumption_keys"] = used_keys
        if self.spec.known_terms:
            attrs["known_terms"] = dict(self.spec.known_terms)
        return CashFlowMetadata(
            calculated_at=a.evaluation_timestamp,
            source_specification_version=a.specification_version,
            attributes=attrs,
        )

    def apply_fx(self, signed_amount: Decimal) -> tuple[Decimal | None, CurrencyCode, tuple[str, ...], tuple[str, ...]]:
        """``(converted, currency, fx_keys_used, fx_keys_missing)`` for the spec's optional settlement conversion."""
        spec = self.spec
        base = CurrencyCode(str(spec.currency))
        if spec.target_settlement_currency is None:
            return signed_amount, base, (), ()
        target = CurrencyCode(str(spec.target_settlement_currency))
        if target == base:
            return signed_amount, target, (), ()
        key = spec.fx_assumption_key or f"{base}/{target}"
        if key not in self.assumptions.fx_assumptions:
            return None, target, (), (key,)
        rate = self.assumptions.fx_assumptions[key]
        if rate <= ZERO:
            raise ValueError(f"FX assumption {key!r} must be positive, got {rate}")
        return (signed_amount / rate if spec.fx_invert else signed_amount * rate), target, (key,), ()

    def projected_amount(
        self,
        value: Decimal,
        currency: CurrencyCode,
        used_keys: tuple[str, ...],
    ) -> ProjectedAmount | ScenarioAmount:
        """A scenario amount when the assumptions name a scenario, otherwise a projected amount."""
        a = self.assumptions
        amount_assumptions: tuple[AmountAssumption, ...] = a.to_amount_assumptions(keys=used_keys)
        common: dict[str, Any] = dict(
            value=value, currency=currency, formula=self.spec.formula_expression,
            known_inputs=self.spec.known_terms, assumptions=amount_assumptions,
        )
        if a.scenario_id is not None:
            return ScenarioAmount(scenario_id=a.scenario_id, scenario_name=a.scenario_name, **common)
        return ProjectedAmount(**common)

    def cashflow(self, **fields: Any) -> CashFlow:
        """A cashflow with the spec's identity, dates and nominal parties; ``fields`` override or complete them."""
        s = self.spec
        base: dict[str, Any] = dict(
            cashflow_id=s.cashflow_id,
            instrument_id=s.instrument_id,
            cashflow_type=s.cashflow_type,
            economic_purpose=s.economic_purpose,
            currency=self.target_currency,
            direction=self.nominal_direction,
            payment_date=s.payment_date,
            determination_date=s.determination_date,
            accrual_start=s.accrual_start,
            accrual_end=s.accrual_end,
            payer=s.nominal_payer,
            receiver=s.nominal_receiver,
            leg_id=s.leg_id,
            obligation_id=s.obligation_id,
        )
        base.update(fields)
        return CashFlow(**base)

    def projected_item(
        self,
        signed_amount: Decimal,
        currency: CurrencyCode,
        used_keys: tuple[str, ...],
        obligation_status: ObligationStatus,
    ) -> ProjectedCashFlowItem:
        """A projected cashflow whose sign decides who pays."""
        s = self.spec
        obl = resolve_signed_obligation(
            signed_amount, str(currency), nominal_payer=s.nominal_payer, nominal_receiver=s.nominal_receiver,
        )
        cf = self.cashflow(
            amount=self.projected_amount(obl.magnitude, currency, used_keys),
            currency=currency,
            direction=obl.direction_for(self.perspective),
            payer=obl.payer,
            receiver=obl.receiver,
            status=CashFlowStatus.PROJECTED,
            state=CashFlowState(calculation_status=CalculationStatus.PROJECTED, obligation_status=obligation_status),
            metadata=self.metadata(is_determined=False, used_keys=used_keys),
        )
        return ProjectedCashFlowItem(method=s.method, cashflow=cf, is_determined_obligation=False,
                                     used_assumption_keys=used_keys)

