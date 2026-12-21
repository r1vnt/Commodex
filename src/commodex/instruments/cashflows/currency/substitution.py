"""Multiple payment-currency splits and contractually permitted currency substitutions."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, replace
from datetime import date
from decimal import Decimal
from enum import StrEnum

from ....core.units.currencies import FXFixing, FXRateSet
from ...specifications.identifiers import _text
from ..amounts import KnownAmount, ZeroAmount
from ..base import CashFlow
from ..identifiers import CashFlowId, CurrencyCode
from ..money import _exact_decimal, resolve_currency_unit
from .fx import (
    CashFlowFXConversionOutcome,
    ContractualFixedFXRate,
    FXFixingRequirement,
    convert_cashflow_currency,
)
from .roles import CurrencyRole
from .rounding import RoundingAuditRecord, RoundingLevel, RoundingSchedule

__all__ = (
    "CurrencySplitLeg",
    "MultiCurrencySplitResult",
    "split_cashflow_payment_currencies",
    "CurrencySubstitutionTrigger",
    "CurrencySubstitutionRule",
    "CurrencySubstitutionOutcome",
    "substitute_cashflow_currency",
)

_ZERO = Decimal("0")
_ONE = Decimal("1")


@dataclass(frozen=True, slots=True, kw_only=True)
class CurrencySplitLeg:
    """Single payment-currency allocation slice of a multi-currency settlement split."""

    payment_currency: CurrencyCode
    share: Decimal
    conversion_date: date
    cashflow_id_suffix: str | None = None
    required_source: str | None = None
    triangulation_pivot: CurrencyCode | None = None
    fx_fixing: FXFixing | None = None
    fx_rate_set: FXRateSet | None = None
    fixed_rate: ContractualFixedFXRate | None = None

    def __post_init__(self) -> None:
        res = resolve_currency_unit(self.payment_currency)
        if res.is_fractional:
            raise ValueError("CurrencySplitLeg.payment_currency must be a major ISO currency")
        s = _exact_decimal(self.share, "CurrencySplitLeg.share")
        if s <= _ZERO or s > _ONE:
            raise ValueError(f"CurrencySplitLeg.share must be in (0, 1], got {s}")
        if type(self.conversion_date) is not date:
            raise TypeError("CurrencySplitLeg.conversion_date must be a datetime.date")
        object.__setattr__(self, "payment_currency", res.major_currency)
        object.__setattr__(self, "share", s)
        if self.triangulation_pivot is not None:
            p_res = resolve_currency_unit(self.triangulation_pivot)
            if p_res.is_fractional:
                raise ValueError("triangulation_pivot must be a major ISO currency")
            object.__setattr__(self, "triangulation_pivot", p_res.major_currency)


@dataclass(frozen=True, slots=True, kw_only=True)
class MultiCurrencySplitResult:
    """Result of splitting a contractual cashflow across multiple explicit payment currencies."""

    source_cashflow_id: CashFlowId
    source_currency: CurrencyCode
    leg_outcomes: tuple[CashFlowFXConversionOutcome, ...]
    final_payment_rounding_audits: tuple[RoundingAuditRecord | None, ...]

    @property
    def cashflows(self) -> tuple[CashFlow, ...]:
        return tuple(o.cashflow for o in self.leg_outcomes)


def split_cashflow_payment_currencies(
    cashflow: CashFlow,
    legs: Sequence[CurrencySplitLeg],
    *,
    rounding_schedule: RoundingSchedule | None = None,
) -> MultiCurrencySplitResult:
    """Split a :class:`CashFlow` into multiple payment-currency cashflows whose shares sum exactly to 1."""
    if not isinstance(cashflow, CashFlow):
        raise TypeError(f"Expected CashFlow, got {type(cashflow).__name__}")
    split_legs = tuple(legs)
    if not split_legs:
        raise ValueError("split_cashflow_payment_currencies requires at least one CurrencySplitLeg")
    total_share = sum((leg.share for leg in split_legs), _ZERO)
    if total_share != _ONE:
        raise ValueError(f"CurrencySplitLeg shares must sum exactly to 1, got {total_share}")

    outcomes: list[CashFlowFXConversionOutcome] = []
    final_audits: list[RoundingAuditRecord | None] = []
    base_id = str(cashflow.cashflow_id)

    for idx, leg in enumerate(split_legs):
        suffix = leg.cashflow_id_suffix or f"{leg.payment_currency}-{idx + 1}"
        leg_cf_id = CashFlowId(f"{base_id}-{suffix}")

        if cashflow.amount.has_value and cashflow.amount.value is not None:
            sliced_val = cashflow.amount.value * leg.share
            sliced_amount = (
                ZeroAmount(currency=cashflow.currency)
                if sliced_val == _ZERO
                else KnownAmount(value=sliced_val, currency=cashflow.currency)
            )
            sliced_cf = replace(
                cashflow,
                amount=sliced_amount,
                metadata=replace(
                    cashflow.metadata,
                    attributes={
                        **dict(cashflow.metadata.attributes),
                        "split_source_cashflow_id": base_id,
                        "payment_currency_share": str(leg.share),
                    },
                ),
            )
        else:
            sliced_cf = replace(
                cashflow,
                metadata=replace(
                    cashflow.metadata,
                    attributes={
                        **dict(cashflow.metadata.attributes),
                        "split_source_cashflow_id": base_id,
                        "payment_currency_share": str(leg.share),
                    },
                ),
            )

        req = FXFixingRequirement(
            source_currency=str(cashflow.currency),
            target_currency=leg.payment_currency,
            conversion_date=leg.conversion_date,
            source_role=CurrencyRole.CONTRACT,
            target_role=CurrencyRole.SETTLEMENT,
            required_source=leg.required_source,
            triangulation_pivot=leg.triangulation_pivot,
            allow_triangulation=leg.fx_rate_set is not None,
        )
        outcome = convert_cashflow_currency(
            sliced_cf,
            req,
            new_cashflow_id=leg_cf_id,
            fx_fixing=leg.fx_fixing,
            fx_rate_set=leg.fx_rate_set,
            fixed_rate=leg.fixed_rate,
            rounding_schedule=rounding_schedule,
        )

        fp_audit: RoundingAuditRecord | None = None
        if (
            rounding_schedule is not None
            and outcome.conversion.resolved
            and outcome.cashflow.amount.has_value
            and outcome.cashflow.amount.value is not None
        ):
            fp_audit = rounding_schedule.round_final_payment(
                outcome.cashflow.amount.value,
                currency=leg.payment_currency,
                as_of=leg.conversion_date,
            )
            if fp_audit.was_rounded:
                rounded_amt = (
                    ZeroAmount(currency=leg.payment_currency)
                    if fp_audit.rounded_value == _ZERO
                    else KnownAmount(value=fp_audit.rounded_value, currency=leg.payment_currency)
                )
                updated_cf = replace(
                    outcome.cashflow,
                    amount=rounded_amt,
                    metadata=replace(
                        outcome.cashflow.metadata,
                        attributes={
                            **dict(outcome.cashflow.metadata.attributes),
                            "final_payment_unrounded_amount": str(fp_audit.unrounded_value),
                            "final_payment_rounding_difference": str(fp_audit.rounding_difference),
                        },
                    ),
                )
                outcome = CashFlowFXConversionOutcome(conversion=outcome.conversion, cashflow=updated_cf)

        outcomes.append(outcome)
        final_audits.append(fp_audit)

    return MultiCurrencySplitResult(
        source_cashflow_id=cashflow.cashflow_id,
        source_currency=cashflow.currency,
        leg_outcomes=tuple(outcomes),
        final_payment_rounding_audits=tuple(final_audits),
    )


class CurrencySubstitutionTrigger(StrEnum):
    """Contractually defined trigger permitting settlement in a substitute currency."""

    FX_DISRUPTION = "fx_disruption"
    CONVERTIBILITY_EVENT = "convertibility_event"
    TRANSFERABILITY_EVENT = "transferability_event"
    SANCTIONS_FALLBACK = "sanctions_fallback"
    PAYMENT_SYSTEM_OUTAGE = "payment_system_outage"
    MUTUAL_ELECTION = "mutual_election"
    CONTRACTUAL_OPTION = "contractual_option"


@dataclass(frozen=True, slots=True, kw_only=True)
class CurrencySubstitutionRule:
    """Contractual clause governing which substitute currencies and triggers are permitted."""

    contracted_currency: CurrencyCode
    permitted_substitute_currencies: tuple[CurrencyCode, ...]
    allowed_triggers: tuple[CurrencySubstitutionTrigger, ...]
    clause_reference: str | None = None
    requires_counterparty_consent: bool = False

    def __post_init__(self) -> None:
        base_res = resolve_currency_unit(self.contracted_currency)
        if base_res.is_fractional:
            raise ValueError("contracted_currency must be a major ISO currency")
        subs = tuple(
            resolve_currency_unit(c).major_currency for c in self.permitted_substitute_currencies
        )
        if not subs:
            raise ValueError("CurrencySubstitutionRule requires at least one permitted substitute currency")
        if base_res.major_currency in subs:
            raise ValueError("permitted_substitute_currencies must not include contracted_currency")
        trigs = tuple(
            t if isinstance(t, CurrencySubstitutionTrigger) else CurrencySubstitutionTrigger(str(t))
            for t in self.allowed_triggers
        )
        if not trigs:
            raise ValueError("CurrencySubstitutionRule requires at least one allowed trigger")
        object.__setattr__(self, "contracted_currency", base_res.major_currency)
        object.__setattr__(self, "permitted_substitute_currencies", tuple(dict.fromkeys(subs)))
        object.__setattr__(self, "allowed_triggers", tuple(dict.fromkeys(trigs)))
        if self.clause_reference is not None:
            object.__setattr__(self, "clause_reference", _text(self.clause_reference, "clause_reference"))


@dataclass(frozen=True, slots=True, kw_only=True)
class CurrencySubstitutionOutcome:
    """Auditable outcome of a contractually permitted currency substitution."""

    original_currency: CurrencyCode
    substitute_currency: CurrencyCode
    trigger: CurrencySubstitutionTrigger
    clause_reference: str | None
    conversion_outcome: CashFlowFXConversionOutcome

    @property
    def cashflow(self) -> CashFlow:
        return self.conversion_outcome.cashflow


def substitute_cashflow_currency(
    cashflow: CashFlow,
    *,
    rule: CurrencySubstitutionRule,
    substitute_currency: CurrencyCode | str,
    trigger: CurrencySubstitutionTrigger | str,
    conversion_date: date,
    counterparty_consent_obtained: bool = False,
    new_cashflow_id: CashFlowId | str | None = None,
    required_source: str | None = None,
    fx_fixing: FXFixing | None = None,
    fx_rate_set: FXRateSet | None = None,
    fixed_rate: ContractualFixedFXRate | None = None,
    rounding_schedule: RoundingSchedule | None = None,
) -> CurrencySubstitutionOutcome:
    """Substitute a cashflow's settlement currency only when permitted by `rule` and backed by an explicit FX rate."""
    if not isinstance(cashflow, CashFlow):
        raise TypeError(f"Expected CashFlow, got {type(cashflow).__name__}")
    if not isinstance(rule, CurrencySubstitutionRule):
        raise TypeError(f"Expected CurrencySubstitutionRule, got {type(rule).__name__}")

    if cashflow.currency != rule.contracted_currency:
        raise ValueError(
            f"CashFlow currency ({cashflow.currency}) does not match substitution rule contracted_currency ({rule.contracted_currency})"
        )

    sub_ccy = resolve_currency_unit(substitute_currency).major_currency
    if sub_ccy not in rule.permitted_substitute_currencies:
        raise ValueError(
            f"Substitute currency {sub_ccy} is not contractually permitted "
            f"(permitted: {tuple(str(c) for c in rule.permitted_substitute_currencies)})"
        )

    trig = trigger if isinstance(trigger, CurrencySubstitutionTrigger) else CurrencySubstitutionTrigger(str(trigger))
    if trig not in rule.allowed_triggers:
        raise ValueError(
            f"Substitution trigger {trig.value!r} is not permitted by contractual rule "
            f"(allowed: {tuple(t.value for t in rule.allowed_triggers)})"
        )

    if rule.requires_counterparty_consent and not counterparty_consent_obtained:
        raise ValueError("Currency substitution requires counterparty consent, which has not been obtained")

    req = FXFixingRequirement(
        source_currency=str(cashflow.currency),
        target_currency=sub_ccy,
        conversion_date=conversion_date,
        source_role=CurrencyRole.SETTLEMENT,
        target_role=CurrencyRole.SETTLEMENT,
        required_source=required_source,
        allow_triangulation=fx_rate_set is not None,
    )
    conv_outcome = convert_cashflow_currency(
        cashflow,
        req,
        new_cashflow_id=new_cashflow_id,
        fx_fixing=fx_fixing,
        fx_rate_set=fx_rate_set,
        fixed_rate=fixed_rate,
        rounding_schedule=rounding_schedule,
    )

    sub_attrs = {
        **dict(conv_outcome.cashflow.metadata.attributes),
        "currency_substitution_applied": True,
        "original_contracted_currency": str(rule.contracted_currency),
        "substitution_trigger": trig.value,
    }
    if rule.clause_reference is not None:
        sub_attrs["substitution_clause_reference"] = rule.clause_reference

    tagged_cf = replace(
        conv_outcome.cashflow,
        metadata=replace(conv_outcome.cashflow.metadata, attributes=sub_attrs),
    )
    return CurrencySubstitutionOutcome(
        original_currency=rule.contracted_currency,
        substitute_currency=sub_ccy,
        trigger=trig,
        clause_reference=rule.clause_reference,
        conversion_outcome=CashFlowFXConversionOutcome(conversion=conv_outcome.conversion, cashflow=tagged_cf),
    )
