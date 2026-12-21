"""Non-stochastic future cashflow projection engine covering all six projection methodologies."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from datetime import date
from decimal import Decimal
from typing import Protocol, runtime_checkable

from ..amounts import (
    AmountAssumption,
    AnyCashFlowAmount,
    ConditionalAmount,
    FormulaAmount,
    KnownAmount,
    PartialAmount,
    ProjectedAmount,
    ScenarioAmount,
    UnresolvedAmount,
    ZeroAmount,
)
from ..base import CashFlow
from ..direction import direction_for_party, resolve_signed_obligation
from ..enums import (
    CalculationStatus,
    CashFlowStatus,
    CashFlowType,
    ObligationStatus,
)
from ..identifiers import (
    CashFlowId,
    CurrencyCode,
    InstrumentId,
    LegId,
    ObligationId,
)
from ..metadata import CashFlowMetadata
from ..money import _exact_decimal
from ..references import PartyReference
from ..status import CashFlowState
from .assumptions import ProjectionAssumptions, ScenarioDefinition
from .enums import ProjectionMethod, ProjectionMissingDataPolicy
from .models import (
    FutureCashFlowSpec,
    ProjectedCashFlowItem,
    ProjectionResult,
    ScenarioProjectionResult,
    ScenarioProjectionSet,
)

__all__ = (
    "CashFlowProjector",
    "CashFlowProjectionEngine",
    "build_future_swap_spec",
)

_ZERO = Decimal("0")


@runtime_checkable
class CashFlowProjector(Protocol):
    """Protocol implemented by future cashflow projection engines."""

    def project(
        self,
        specs: Sequence[FutureCashFlowSpec],
        assumptions: ProjectionAssumptions,
        *,
        perspective_party: PartyReference | str | None = None,
    ) -> ProjectionResult:
        ...

    def project_scenarios(
        self,
        specs: Sequence[FutureCashFlowSpec],
        scenarios: Sequence[ScenarioDefinition],
        *,
        perspective_party: PartyReference | str | None = None,
    ) -> ScenarioProjectionSet:
        ...


def build_future_swap_spec(
    *,
    cashflow_id: CashFlowId | str,
    instrument_id: InstrumentId | str,
    currency: CurrencyCode | str,
    fixed_payer: PartyReference,
    floating_payer: PartyReference,
    payment_date: date,
    fixed_price: Decimal | int | str,
    volume: Decimal | int | str,
    floating_price_key: str,
    method: ProjectionMethod = ProjectionMethod.INPUT_BASED,
    determination_date: date | None = None,
    accrual_start: date | None = None,
    accrual_end: date | None = None,
    leg_id: LegId | str | None = None,
    obligation_id: ObligationId | str | None = None,
    target_settlement_currency: CurrencyCode | str | None = None,
    fx_assumption_key: str | None = None,
    fx_invert: bool = False,
) -> FutureCashFlowSpec:
    """Create a :class:`FutureCashFlowSpec` for a fixed-floating swap settlement preserving known contractual terms.

    Preserves `payment_date`, `fixed_price`, and `volume` even when `floating_price_key` has not yet been
    supplied, computing `volume * (floating_price - fixed_price)` (positive = floating payer pays fixed payer)
    once a forward price or scenario assumption is supplied.
    """
    k_fixed = _exact_decimal(fixed_price, "fixed_price")
    q_vol = _exact_decimal(volume, "volume")
    if q_vol < _ZERO:
        raise ValueError("volume must be >= 0")

    def _eval_swap(inputs: Mapping[str, Decimal]) -> Decimal:
        s_float = inputs[floating_price_key]
        return q_vol * (s_float - k_fixed)

    return FutureCashFlowSpec(
        cashflow_id=cashflow_id,
        instrument_id=instrument_id,
        cashflow_type=CashFlowType.SWAP_SETTLEMENT,
        currency=currency,
        nominal_payer=floating_payer,
        nominal_receiver=fixed_payer,
        payment_date=payment_date,
        determination_date=determination_date,
        accrual_start=accrual_start,
        accrual_end=accrual_end,
        leg_id=leg_id,
        obligation_id=obligation_id,
        method=method,
        known_terms={
            "fixed_price": str(k_fixed),
            "volume": str(q_vol),
            "payment_date": payment_date.isoformat(),
        },
        formula_expression=f"{q_vol} * ({floating_price_key} - {k_fixed})",
        required_input_keys=(floating_price_key,),
        evaluator=_eval_swap,
        target_settlement_currency=target_settlement_currency,
        fx_assumption_key=fx_assumption_key,
        fx_invert=fx_invert,
    )


def _assumption_metadata(
    spec: FutureCashFlowSpec,
    assumptions: ProjectionAssumptions,
    *,
    is_determined: bool,
    used_keys: tuple[str, ...],
) -> CashFlowMetadata:
    attrs: dict[str, object] = {
        "projection_method": spec.method.value,
        "is_determined_obligation": is_determined,
        "market_observation_timestamp": assumptions.market_observation_timestamp.isoformat(),
        "evaluation_timestamp": assumptions.evaluation_timestamp.isoformat(),
        "missing_data_policy": assumptions.missing_data_policy.value,
    }
    if assumptions.scenario_id is not None:
        attrs["scenario_id"] = assumptions.scenario_id
    if assumptions.scenario_name is not None:
        attrs["scenario_name"] = assumptions.scenario_name
    if used_keys:
        attrs["used_assumption_keys"] = used_keys
    if spec.known_terms:
        attrs["known_terms"] = dict(spec.known_terms)

    return CashFlowMetadata(
        calculated_at=assumptions.evaluation_timestamp,
        source_specification_version=assumptions.specification_version,
        attributes=attrs,
    )


def _apply_optional_fx(
    signed_amount: Decimal,
    spec: FutureCashFlowSpec,
    assumptions: ProjectionAssumptions,
) -> tuple[Decimal | None, CurrencyCode, tuple[str, ...], tuple[str, ...]]:
    """Apply optional projected FX conversion using `assumptions.fx_assumptions`."""
    base_ccy = CurrencyCode(str(spec.currency))
    if spec.target_settlement_currency is None:
        return signed_amount, base_ccy, (), ()

    target_ccy = CurrencyCode(str(spec.target_settlement_currency))
    if target_ccy == base_ccy:
        return signed_amount, target_ccy, (), ()

    fx_key = spec.fx_assumption_key or f"{base_ccy}/{target_ccy}"
    if fx_key not in assumptions.fx_assumptions:
        return None, target_ccy, (), (fx_key,)

    rate = assumptions.fx_assumptions[fx_key]
    if rate <= _ZERO:
        raise ValueError(f"FX assumption {fx_key!r} must be positive, got {rate}")
    converted = (signed_amount / rate) if spec.fx_invert else (signed_amount * rate)
    return converted, target_ccy, (fx_key,), ()


class CashFlowProjectionEngine:
    """Non-stochastic future cashflow projector supporting all six projection methods.

    Strictly separates projected/scenario/symbolic/conditional/partial cashflows from determined
    contractual obligations and deliberately excludes stochastic expectations and discounting.
    """

    def project(
        self,
        specs: Sequence[FutureCashFlowSpec],
        assumptions: ProjectionAssumptions,
        *,
        perspective_party: PartyReference | str | None = None,
    ) -> ProjectionResult:
        """Project a sequence of :class:`FutureCashFlowSpec`s under explicit :class:`ProjectionAssumptions`."""
        if not isinstance(assumptions, ProjectionAssumptions):
            raise TypeError(f"Expected ProjectionAssumptions, got {type(assumptions).__name__}")

        items: list[ProjectedCashFlowItem] = []
        skipped: list[CashFlowId] = []

        for spec in specs:
            if not isinstance(spec, FutureCashFlowSpec):
                raise TypeError(f"Expected FutureCashFlowSpec, got {type(spec).__name__}")
            item = self._project_one(spec, assumptions, perspective_party=perspective_party)
            if item is None:
                skipped.append(
                    spec.cashflow_id if isinstance(spec.cashflow_id, CashFlowId) else CashFlowId(str(spec.cashflow_id))
                )
            else:
                items.append(item)

        return ProjectionResult(
            assumptions=assumptions,
            items=tuple(items),
            skipped_cashflow_ids=tuple(skipped),
        )

    def project_scenarios(
        self,
        specs: Sequence[FutureCashFlowSpec],
        scenarios: Sequence[ScenarioDefinition],
        *,
        perspective_party: PartyReference | str | None = None,
    ) -> ScenarioProjectionSet:
        """Evaluate future cashflows across multiple named hypothetical market scenarios independently."""
        if not scenarios:
            raise ValueError("project_scenarios requires at least one ScenarioDefinition")

        results: list[ScenarioProjectionResult] = []
        for sc in scenarios:
            if not isinstance(sc, ScenarioDefinition):
                raise TypeError(f"Expected ScenarioDefinition, got {type(sc).__name__}")
            # Ensure scenario_id is attached on assumptions
            sc_assumptions = (
                sc.assumptions
                if sc.assumptions.scenario_id == sc.scenario_id
                else ProjectionAssumptions(
                    market_observation_timestamp=sc.assumptions.market_observation_timestamp,
                    evaluation_timestamp=sc.assumptions.evaluation_timestamp,
                    scenario_id=sc.scenario_id,
                    scenario_name=sc.scenario_name or sc.assumptions.scenario_name,
                    forward_prices=sc.assumptions.forward_prices,
                    quantity_assumptions=sc.assumptions.quantity_assumptions,
                    exercise_assumptions=sc.assumptions.exercise_assumptions,
                    delivery_assumptions=sc.assumptions.delivery_assumptions,
                    fx_assumptions=sc.assumptions.fx_assumptions,
                    interest_rate_assumptions=sc.assumptions.interest_rate_assumptions,
                    missing_data_policy=sc.assumptions.missing_data_policy,
                    specification_version=sc.assumptions.specification_version,
                    attributes=sc.assumptions.attributes,
                )
            )
            res = self.project(specs, sc_assumptions, perspective_party=perspective_party)
            results.append(
                ScenarioProjectionResult(
                    scenario_id=sc.scenario_id,
                    scenario_name=sc.scenario_name,
                    result=res,
                )
            )
        return ScenarioProjectionSet(scenarios=tuple(results))

    def _project_one(
        self,
        spec: FutureCashFlowSpec,
        assumptions: ProjectionAssumptions,
        *,
        perspective_party: PartyReference | str | None,
    ) -> ProjectedCashFlowItem | None:
        base_ccy = CurrencyCode(str(spec.currency))
        target_ccy = (
            CurrencyCode(str(spec.target_settlement_currency))
            if spec.target_settlement_currency is not None
            else base_ccy
        )
        persp = perspective_party if perspective_party is not None else spec.nominal_payer
        nominal_dir = direction_for_party(persp, payer=spec.nominal_payer, receiver=spec.nominal_receiver)
        method = spec.method

        # ------------------------------------------------------------------
        # 1. DETERMINISTIC: future contractual amount already definitively known
        # ------------------------------------------------------------------
        if method is ProjectionMethod.DETERMINISTIC:
            if spec.deterministic_amount is None:
                raise ValueError(f"DETERMINISTIC spec {spec.cashflow_id} requires deterministic_amount")
            conv_amt, out_ccy, fx_used, fx_missing = _apply_optional_fx(
                spec.deterministic_amount, spec, assumptions
            )
            if conv_amt is None:
                return self._handle_missing(spec, assumptions, target_ccy, nominal_dir, fx_missing)
            obl = resolve_signed_obligation(
                conv_amt,
                str(out_ccy),
                nominal_payer=spec.nominal_payer,
                nominal_receiver=spec.nominal_receiver,
            )
            # If converted via projected FX assumption, it is NO LONGER a determined obligation!
            is_det = len(fx_used) == 0
            if is_det:
                amt_obj: AnyCashFlowAmount = (
                    ZeroAmount(currency=out_ccy, known_inputs=spec.known_terms)
                    if obl.magnitude == _ZERO
                    else KnownAmount(value=obl.magnitude, currency=out_ccy, known_inputs=spec.known_terms)
                )
                status = CashFlowStatus.SCHEDULED
                calc_status = CalculationStatus.DETERMINED
            else:
                amt_obj = self._projected_or_scenario_amount(
                    value=obl.magnitude,
                    currency=out_ccy,
                    assumptions=assumptions,
                    used_keys=fx_used,
                    known_inputs=spec.known_terms,
                    formula=spec.formula_expression,
                )
                status = CashFlowStatus.PROJECTED
                calc_status = CalculationStatus.PROJECTED

            cf = CashFlow(
                cashflow_id=spec.cashflow_id,
                instrument_id=spec.instrument_id,
                cashflow_type=spec.cashflow_type,
                economic_purpose=spec.economic_purpose,
                amount=amt_obj,
                currency=out_ccy,
                direction=obl.direction_for(persp),
                payment_date=spec.payment_date,
                determination_date=spec.determination_date,
                accrual_start=spec.accrual_start,
                accrual_end=spec.accrual_end,
                payer=obl.payer,
                receiver=obl.receiver,
                leg_id=spec.leg_id,
                obligation_id=spec.obligation_id,
                status=status,
                state=CashFlowState(calculation_status=calc_status),
                metadata=_assumption_metadata(spec, assumptions, is_determined=is_det, used_keys=fx_used),
            )
            return ProjectedCashFlowItem(
                method=method,
                cashflow=cf,
                is_determined_obligation=is_det,
                used_assumption_keys=fx_used,
            )

        # ------------------------------------------------------------------
        # 2. SYMBOLIC: unevaluated contractual expression preserving known terms
        # ------------------------------------------------------------------
        if method is ProjectionMethod.SYMBOLIC:
            formula = spec.formula_expression or f"symbolic:{spec.cashflow_id}"
            cf = CashFlow(
                cashflow_id=spec.cashflow_id,
                instrument_id=spec.instrument_id,
                cashflow_type=spec.cashflow_type,
                economic_purpose=spec.economic_purpose,
                amount=FormulaAmount(
                    currency=target_ccy,
                    formula=formula,
                    known_inputs=spec.known_terms,
                    outstanding_inputs=spec.required_input_keys,
                ),
                currency=target_ccy,
                direction=nominal_dir,
                payment_date=spec.payment_date,
                determination_date=spec.determination_date,
                accrual_start=spec.accrual_start,
                accrual_end=spec.accrual_end,
                payer=spec.nominal_payer,
                receiver=spec.nominal_receiver,
                leg_id=spec.leg_id,
                obligation_id=spec.obligation_id,
                status=CashFlowStatus.UNRESOLVED,
                state=CashFlowState(calculation_status=CalculationStatus.UNRESOLVED),
                metadata=_assumption_metadata(spec, assumptions, is_determined=False, used_keys=()),
            )
            return ProjectedCashFlowItem(
                method=method,
                cashflow=cf,
                is_determined_obligation=False,
                missing_input_keys=spec.required_input_keys,
            )

        # ------------------------------------------------------------------
        # 3. PARTIAL: known realised component(s) + unresolved remaining components
        # ------------------------------------------------------------------
        if method is ProjectionMethod.PARTIAL:
            if spec.realised_known_amount is None:
                raise ValueError(f"PARTIAL spec {spec.cashflow_id} requires realised_known_amount")
            outstanding = spec.required_input_keys or ("remaining_unresolved_components",)
            amt_obj = PartialAmount(
                known_value=spec.realised_known_amount,
                currency=target_ccy,
                formula=spec.formula_expression,
                known_inputs=spec.known_terms,
                outstanding_inputs=outstanding,
                resolved_component_ids=spec.resolved_component_ids,
                unresolved_component_ids=spec.unresolved_component_ids,
            )
            cf = CashFlow(
                cashflow_id=spec.cashflow_id,
                instrument_id=spec.instrument_id,
                cashflow_type=spec.cashflow_type,
                economic_purpose=spec.economic_purpose,
                amount=amt_obj,
                currency=target_ccy,
                direction=nominal_dir,
                payment_date=spec.payment_date,
                determination_date=spec.determination_date,
                accrual_start=spec.accrual_start,
                accrual_end=spec.accrual_end,
                payer=spec.nominal_payer,
                receiver=spec.nominal_receiver,
                leg_id=spec.leg_id,
                obligation_id=spec.obligation_id,
                status=CashFlowStatus.UNRESOLVED,
                state=CashFlowState(calculation_status=CalculationStatus.PARTIAL),
                metadata=_assumption_metadata(spec, assumptions, is_determined=False, used_keys=()),
            )
            return ProjectedCashFlowItem(
                method=method,
                cashflow=cf,
                is_determined_obligation=False,
                missing_input_keys=outstanding,
            )

        # ------------------------------------------------------------------
        # 4. CONDITIONAL: dependent on unresolved future exercise/delivery/event
        # ------------------------------------------------------------------
        if method is ProjectionMethod.CONDITIONAL:
            cond_key = spec.condition_key or f"condition:{spec.cashflow_id}"
            cond_val: bool | None = None
            if cond_key in assumptions.exercise_assumptions:
                raw_c = assumptions.exercise_assumptions[cond_key]
                cond_val = bool(raw_c) if isinstance(raw_c, bool) else (raw_c > _ZERO)
            elif cond_key in assumptions.delivery_assumptions:
                raw_c = assumptions.delivery_assumptions[cond_key]
                if isinstance(raw_c, bool):
                    cond_val = raw_c
                elif isinstance(raw_c, Mapping) and "confirmed" in raw_c:
                    cond_val = bool(raw_c["confirmed"])

            # Resolve numeric inputs if available (for conditional if_true branch or assumed-true projection)
            resolved_inputs, missing_inputs = self._resolve_numeric_inputs(spec, assumptions)
            if cond_val is None:
                if_true_amt: AnyCashFlowAmount | None = None
                if not missing_inputs and spec.evaluator is not None:
                    raw_val = spec.evaluator(resolved_inputs)
                    conv_val, out_ccy, fx_used, fx_missing = _apply_optional_fx(raw_val, spec, assumptions)
                    if conv_val is not None and not fx_missing:
                        if_true_amt = self._projected_or_scenario_amount(
                            value=abs(conv_val),
                            currency=out_ccy,
                            assumptions=assumptions,
                            used_keys=(*resolved_inputs.keys(), *fx_used),
                            known_inputs=spec.known_terms,
                            formula=spec.formula_expression,
                        )
                elif spec.deterministic_amount is not None:
                    if_true_amt = ProjectedAmount(
                        value=abs(spec.deterministic_amount),
                        currency=target_ccy,
                        known_inputs=spec.known_terms,
                    )

                cf = CashFlow(
                    cashflow_id=spec.cashflow_id,
                    instrument_id=spec.instrument_id,
                    cashflow_type=spec.cashflow_type,
                    economic_purpose=spec.economic_purpose,
                    amount=ConditionalAmount(
                        currency=target_ccy,
                        condition_expression=spec.condition_expression or cond_key,
                        formula=spec.formula_expression,
                        if_true_amount=if_true_amt,
                        if_false_amount=ZeroAmount(currency=target_ccy),
                        known_inputs=spec.known_terms,
                        outstanding_inputs=(cond_key, *missing_inputs),
                    ),
                    currency=target_ccy,
                    direction=nominal_dir,
                    payment_date=spec.payment_date,
                    determination_date=spec.determination_date,
                    accrual_start=spec.accrual_start,
                    accrual_end=spec.accrual_end,
                    payer=spec.nominal_payer,
                    receiver=spec.nominal_receiver,
                    leg_id=spec.leg_id,
                    obligation_id=spec.obligation_id,
                    status=CashFlowStatus.UNRESOLVED,
                    state=CashFlowState(
                        calculation_status=CalculationStatus.UNRESOLVED,
                        obligation_status=ObligationStatus.CONDITIONAL,
                    ),
                    metadata=_assumption_metadata(spec, assumptions, is_determined=False, used_keys=()),
                )
                return ProjectedCashFlowItem(
                    method=method,
                    cashflow=cf,
                    is_determined_obligation=False,
                    missing_input_keys=(cond_key, *missing_inputs),
                )

            if cond_val is False:
                amt_obj = self._projected_or_scenario_amount(
                    value=_ZERO,
                    currency=target_ccy,
                    assumptions=assumptions,
                    used_keys=(cond_key,),
                    known_inputs=spec.known_terms,
                    formula=spec.formula_expression,
                )
                cf = CashFlow(
                    cashflow_id=spec.cashflow_id,
                    instrument_id=spec.instrument_id,
                    cashflow_type=spec.cashflow_type,
                    economic_purpose=spec.economic_purpose,
                    amount=amt_obj,
                    currency=target_ccy,
                    direction=nominal_dir,
                    payment_date=spec.payment_date,
                    determination_date=spec.determination_date,
                    accrual_start=spec.accrual_start,
                    accrual_end=spec.accrual_end,
                    payer=spec.nominal_payer,
                    receiver=spec.nominal_receiver,
                    leg_id=spec.leg_id,
                    obligation_id=spec.obligation_id,
                    status=CashFlowStatus.PROJECTED,
                    state=CashFlowState(
                        calculation_status=CalculationStatus.PROJECTED,
                        obligation_status=ObligationStatus.CONDITIONAL,
                    ),
                    metadata=_assumption_metadata(spec, assumptions, is_determined=False, used_keys=(cond_key,)),
                )
                return ProjectedCashFlowItem(
                    method=method,
                    cashflow=cf,
                    is_determined_obligation=False,
                    used_assumption_keys=(cond_key,),
                )

            # cond_val is True -> fall through to evaluate under assumed-true condition
            if missing_inputs:
                return self._handle_missing(spec, assumptions, target_ccy, nominal_dir, missing_inputs)
            if spec.evaluator is not None:
                raw_val = spec.evaluator(resolved_inputs)
            elif spec.deterministic_amount is not None:
                raw_val = spec.deterministic_amount
            else:
                raise ValueError(f"CONDITIONAL spec {spec.cashflow_id} requires evaluator or deterministic_amount")
            conv_val, out_ccy, fx_used, fx_missing = _apply_optional_fx(raw_val, spec, assumptions)
            if conv_val is None:
                return self._handle_missing(spec, assumptions, target_ccy, nominal_dir, fx_missing)
            used = (cond_key, *resolved_inputs.keys(), *fx_used)
            return self._build_projected_item(
                spec=spec,
                assumptions=assumptions,
                signed_amount=conv_val,
                currency=out_ccy,
                used_keys=used,
                perspective_party=persp,
                obligation_status=ObligationStatus.CONDITIONAL,
            )

        # ------------------------------------------------------------------
        # 5 & 6. INPUT_BASED and SCENARIO_BASED: evaluate using supplied assumptions
        # ------------------------------------------------------------------
        resolved_inputs, missing_inputs = self._resolve_numeric_inputs(spec, assumptions)
        if missing_inputs:
            return self._handle_missing(spec, assumptions, target_ccy, nominal_dir, missing_inputs)

        if spec.evaluator is None:
            raise ValueError(f"{method.value} spec {spec.cashflow_id} requires an evaluator callable")

        raw_signed = spec.evaluator(resolved_inputs)
        conv_signed, out_ccy, fx_used, fx_missing = _apply_optional_fx(raw_signed, spec, assumptions)
        if conv_signed is None:
            return self._handle_missing(spec, assumptions, target_ccy, nominal_dir, fx_missing)

        used = (*resolved_inputs.keys(), *fx_used)
        return self._build_projected_item(
            spec=spec,
            assumptions=assumptions,
            signed_amount=conv_signed,
            currency=out_ccy,
            used_keys=used,
            perspective_party=persp,
            obligation_status=ObligationStatus.ACTIVE,
        )

    def _resolve_numeric_inputs(
        self,
        spec: FutureCashFlowSpec,
        assumptions: ProjectionAssumptions,
    ) -> tuple[dict[str, Decimal], tuple[str, ...]]:
        resolved: dict[str, Decimal] = {}
        missing: list[str] = []
        for key in spec.required_input_keys:
            hit = assumptions.lookup_numeric(key)
            if hit is None:
                missing.append(key)
            else:
                resolved[key] = hit[1]
        return resolved, tuple(missing)

    def _projected_or_scenario_amount(
        self,
        *,
        value: Decimal,
        currency: CurrencyCode,
        assumptions: ProjectionAssumptions,
        used_keys: tuple[str, ...],
        known_inputs: Mapping[str, object],
        formula: str | None,
    ) -> ProjectedAmount | ScenarioAmount:
        amt_assumptions: tuple[AmountAssumption, ...] = assumptions.to_amount_assumptions(keys=used_keys)
        if assumptions.scenario_id is not None:
            return ScenarioAmount(
                scenario_id=assumptions.scenario_id,
                scenario_name=assumptions.scenario_name,
                value=value,
                currency=currency,
                formula=formula,
                known_inputs=known_inputs,
                assumptions=amt_assumptions,
            )
        return ProjectedAmount(
            value=value,
            currency=currency,
            formula=formula,
            known_inputs=known_inputs,
            assumptions=amt_assumptions,
        )

    def _build_projected_item(
        self,
        *,
        spec: FutureCashFlowSpec,
        assumptions: ProjectionAssumptions,
        signed_amount: Decimal,
        currency: CurrencyCode,
        used_keys: tuple[str, ...],
        perspective_party: PartyReference | str,
        obligation_status: ObligationStatus,
    ) -> ProjectedCashFlowItem:
        obl = resolve_signed_obligation(
            signed_amount,
            str(currency),
            nominal_payer=spec.nominal_payer,
            nominal_receiver=spec.nominal_receiver,
        )
        amt_obj = self._projected_or_scenario_amount(
            value=obl.magnitude,
            currency=currency,
            assumptions=assumptions,
            used_keys=used_keys,
            known_inputs=spec.known_terms,
            formula=spec.formula_expression,
        )
        cf = CashFlow(
            cashflow_id=spec.cashflow_id,
            instrument_id=spec.instrument_id,
            cashflow_type=spec.cashflow_type,
            economic_purpose=spec.economic_purpose,
            amount=amt_obj,
            currency=currency,
            direction=obl.direction_for(perspective_party),
            payment_date=spec.payment_date,
            determination_date=spec.determination_date,
            accrual_start=spec.accrual_start,
            accrual_end=spec.accrual_end,
            payer=obl.payer,
            receiver=obl.receiver,
            leg_id=spec.leg_id,
            obligation_id=spec.obligation_id,
            status=CashFlowStatus.PROJECTED,
            state=CashFlowState(
                calculation_status=CalculationStatus.PROJECTED,
                obligation_status=obligation_status,
            ),
            metadata=_assumption_metadata(spec, assumptions, is_determined=False, used_keys=used_keys),
        )
        return ProjectedCashFlowItem(
            method=spec.method,
            cashflow=cf,
            is_determined_obligation=False,
            used_assumption_keys=used_keys,
        )

    def _handle_missing(
        self,
        spec: FutureCashFlowSpec,
        assumptions: ProjectionAssumptions,
        target_ccy: CurrencyCode,
        nominal_dir: object,
        missing_inputs: tuple[str, ...],
    ) -> ProjectedCashFlowItem | None:
        policy = assumptions.missing_data_policy
        if policy is ProjectionMissingDataPolicy.ERROR:
            raise ValueError(
                f"Missing required projection inputs for cashflow {spec.cashflow_id}: {', '.join(missing_inputs)}"
            )
        if policy is ProjectionMissingDataPolicy.SKIP:
            return None

        if policy is ProjectionMissingDataPolicy.EMIT_SYMBOLIC:
            amt_obj: AnyCashFlowAmount = FormulaAmount(
                currency=target_ccy,
                formula=spec.formula_expression or f"symbolic:{spec.cashflow_id}",
                known_inputs=spec.known_terms,
                outstanding_inputs=missing_inputs,
            )
        else:
            amt_obj = UnresolvedAmount(
                currency=target_ccy,
                formula=spec.formula_expression,
                known_inputs=spec.known_terms,
                outstanding_inputs=missing_inputs,
                unresolved_reason=f"Missing future projection assumptions: {', '.join(missing_inputs)}",
            )

        cf = CashFlow(
            cashflow_id=spec.cashflow_id,
            instrument_id=spec.instrument_id,
            cashflow_type=spec.cashflow_type,
            economic_purpose=spec.economic_purpose,
            amount=amt_obj,
            currency=target_ccy,
            direction=nominal_dir,  # type: ignore[arg-type]
            payment_date=spec.payment_date,
            determination_date=spec.determination_date,
            accrual_start=spec.accrual_start,
            accrual_end=spec.accrual_end,
            payer=spec.nominal_payer,
            receiver=spec.nominal_receiver,
            leg_id=spec.leg_id,
            obligation_id=spec.obligation_id,
            status=CashFlowStatus.UNRESOLVED,
            state=CashFlowState(calculation_status=CalculationStatus.UNRESOLVED),
            metadata=_assumption_metadata(spec, assumptions, is_determined=False, used_keys=()),
        )
        return ProjectedCashFlowItem(
            method=spec.method,
            cashflow=cf,
            is_determined_obligation=False,
            missing_input_keys=missing_inputs,
        )


_PROJ_PROTO_CHECK: CashFlowProjector = CashFlowProjectionEngine()
