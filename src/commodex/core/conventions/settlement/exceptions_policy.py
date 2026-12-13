"""Explicit contractual responses to settlement disruptions and exception states.

Models contractual rules for missing or discontinued benchmarks, exchange
closures, missing FX, unavailable quantity/quality, delivery shortfalls and
excesses, force majeure, settlement disputes, and payment or delivery failures.

This module never automatically resolves legal disputes, force majeure events,
or payment/delivery defaults. It represents their contractual status and
applies only rules that are explicitly supplied on the policy.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal
from enum import StrEnum
from typing import cast

from ...calendar.provenance import freeze_audit_value
from .types import SettlementAdjustment, SettlementObligation

__all__ = [
    "DisruptionEvent",
    "DisruptionOutcome",
    "DisruptionOutcomeStatus",
    "DisruptionResponseAction",
    "DisruptionRule",
    "SettlementDisruptionType",
    "SettlementExceptionsPolicy",
    "apply_exceptions_policy",
    "default_settlement_exceptions_policy",
]


class SettlementDisruptionType(StrEnum):
    """Contractual settlement disruption or exception category."""

    MISSING_BENCHMARK = "missing_benchmark"
    """Expected benchmark observation is missing."""

    BENCHMARK_DISCONTINUED = "benchmark_discontinued"
    """Contractual benchmark has been discontinued or permanently ceased."""

    EXCHANGE_CLOSURE = "exchange_closure"
    """Relevant exchange or settlement venue is closed."""

    MISSING_FX = "missing_fx"
    """Required FX reference rate is unavailable."""

    QUANTITY_UNAVAILABLE = "quantity_unavailable"
    """Final physical quantity measurement is not yet available."""

    QUALITY_UNAVAILABLE = "quality_unavailable"
    """Final quality or assay measurement is not yet available."""

    DELIVERY_SHORTFALL = "delivery_shortfall"
    """Delivered physical quantity is below contractual quantity."""

    DELIVERY_EXCESS = "delivery_excess"
    """Delivered physical quantity exceeds contractual quantity."""

    FORCE_MAJEURE = "force_majeure"
    """Force majeure event affecting settlement performance."""

    SETTLEMENT_DISPUTE = "settlement_dispute"
    """Disputed settlement calculation, invoice, or discharge obligation."""

    FAILED_PAYMENT = "failed_payment"
    """Failure to discharge a monetary settlement obligation."""

    FAILED_DELIVERY = "failed_delivery"
    """Failure to discharge a physical delivery obligation."""


class DisruptionResponseAction(StrEnum):
    """Explicit contractual action permitted in response to a disruption."""

    FAIL = "fail"
    DEFER = "defer"
    USE_FALLBACK = "use_fallback"
    SUBSTITUTE_BENCHMARK = "substitute_benchmark"
    ADJUST_CALENDAR = "adjust_calendar"
    PROVISIONAL_CALCULATION = "provisional_calculation"
    PRODUCE_SHORTFALL_OBLIGATION = "produce_shortfall_obligation"
    APPLY_TOLERANCE_OR_ADJUSTMENT = "apply_tolerance_or_adjustment"
    REQUIRE_CONTRACTUAL_RESOLUTION = "require_contractual_resolution"
    FLAG_FOR_REVIEW = "flag_for_review"
    RECORD_FAILURE_STATUS = "record_failure_status"


class DisruptionOutcomeStatus(StrEnum):
    """Contractual status produced after applying an exceptions policy rule."""

    DEFERRED = "deferred"
    FALLBACK_APPLIED = "fallback_applied"
    BENCHMARK_SUBSTITUTED = "benchmark_substituted"
    DATE_ADJUSTED = "date_adjusted"
    PROVISIONAL = "provisional"
    SHORTFALL_OBLIGATION_CREATED = "shortfall_obligation_created"
    TOLERANCE_OR_ADJUSTMENT_APPLIED = "tolerance_or_adjustment_applied"
    REQUIRES_CONTRACTUAL_RESOLUTION = "requires_contractual_resolution"
    FLAGGED_FOR_REVIEW = "flagged_for_review"
    FAILED_PAYMENT = "failed_payment"
    FAILED_DELIVERY = "failed_delivery"


_NON_AUTO_RESOLVABLE_DISRUPTIONS = frozenset(
    {
        SettlementDisruptionType.FORCE_MAJEURE,
        SettlementDisruptionType.SETTLEMENT_DISPUTE,
        SettlementDisruptionType.FAILED_PAYMENT,
        SettlementDisruptionType.FAILED_DELIVERY,
    }
)

_ALLOWED_ACTIONS_BY_DISRUPTION: dict[
    SettlementDisruptionType, frozenset[DisruptionResponseAction]
] = {
    SettlementDisruptionType.MISSING_BENCHMARK: frozenset(
        {
            DisruptionResponseAction.FAIL,
            DisruptionResponseAction.DEFER,
            DisruptionResponseAction.USE_FALLBACK,
            DisruptionResponseAction.SUBSTITUTE_BENCHMARK,
        }
    ),
    SettlementDisruptionType.BENCHMARK_DISCONTINUED: frozenset(
        {
            DisruptionResponseAction.FAIL,
            DisruptionResponseAction.SUBSTITUTE_BENCHMARK,
            DisruptionResponseAction.REQUIRE_CONTRACTUAL_RESOLUTION,
        }
    ),
    SettlementDisruptionType.EXCHANGE_CLOSURE: frozenset(
        {
            DisruptionResponseAction.FAIL,
            DisruptionResponseAction.DEFER,
            DisruptionResponseAction.ADJUST_CALENDAR,
        }
    ),
    SettlementDisruptionType.MISSING_FX: frozenset(
        {
            DisruptionResponseAction.FAIL,
            DisruptionResponseAction.DEFER,
            DisruptionResponseAction.USE_FALLBACK,
        }
    ),
    SettlementDisruptionType.QUANTITY_UNAVAILABLE: frozenset(
        {
            DisruptionResponseAction.FAIL,
            DisruptionResponseAction.DEFER,
            DisruptionResponseAction.PROVISIONAL_CALCULATION,
        }
    ),
    SettlementDisruptionType.QUALITY_UNAVAILABLE: frozenset(
        {
            DisruptionResponseAction.FAIL,
            DisruptionResponseAction.DEFER,
            DisruptionResponseAction.PROVISIONAL_CALCULATION,
        }
    ),
    SettlementDisruptionType.DELIVERY_SHORTFALL: frozenset(
        {
            DisruptionResponseAction.FAIL,
            DisruptionResponseAction.PRODUCE_SHORTFALL_OBLIGATION,
            DisruptionResponseAction.FLAG_FOR_REVIEW,
            DisruptionResponseAction.RECORD_FAILURE_STATUS,
        }
    ),
    SettlementDisruptionType.DELIVERY_EXCESS: frozenset(
        {
            DisruptionResponseAction.FAIL,
            DisruptionResponseAction.APPLY_TOLERANCE_OR_ADJUSTMENT,
            DisruptionResponseAction.FLAG_FOR_REVIEW,
        }
    ),
    SettlementDisruptionType.FORCE_MAJEURE: frozenset(
        {
            DisruptionResponseAction.REQUIRE_CONTRACTUAL_RESOLUTION,
            DisruptionResponseAction.FLAG_FOR_REVIEW,
            DisruptionResponseAction.FAIL,
        }
    ),
    SettlementDisruptionType.SETTLEMENT_DISPUTE: frozenset(
        {
            DisruptionResponseAction.FLAG_FOR_REVIEW,
            DisruptionResponseAction.REQUIRE_CONTRACTUAL_RESOLUTION,
            DisruptionResponseAction.FAIL,
        }
    ),
    SettlementDisruptionType.FAILED_PAYMENT: frozenset(
        {
            DisruptionResponseAction.RECORD_FAILURE_STATUS,
            DisruptionResponseAction.FLAG_FOR_REVIEW,
            DisruptionResponseAction.FAIL,
        }
    ),
    SettlementDisruptionType.FAILED_DELIVERY: frozenset(
        {
            DisruptionResponseAction.RECORD_FAILURE_STATUS,
            DisruptionResponseAction.FLAG_FOR_REVIEW,
            DisruptionResponseAction.FAIL,
        }
    ),
}


def _text(value: object, name: str) -> str:
    if not isinstance(value, str):
        raise TypeError(f"{name} must be a string")
    cleaned = value.strip()
    if not cleaned:
        raise ValueError(f"{name} cannot be blank")
    return cleaned


def _opt_text(value: object, name: str) -> str | None:
    if value is None:
        return None
    return _text(value, name)


def _exact_date(value: object, name: str) -> date:
    if type(value) is not date:
        raise TypeError(f"{name} must be an exact date")
    return value


def _exact_bool(value: object, name: str) -> bool:
    if type(value) is not bool:
        raise TypeError(f"{name} must be a bool")
    return value


def _decimal(
    value: object,
    name: str,
    *,
    allow_negative: bool = True,
    allow_zero: bool = True,
) -> Decimal:
    if isinstance(value, bool) or not isinstance(value, (Decimal, int)):
        raise TypeError(f"{name} must be a Decimal or int")
    result = Decimal(value) if isinstance(value, int) else value
    if not result.is_finite():
        raise ValueError(f"{name} must be finite")
    if not allow_negative and result < 0:
        raise ValueError(f"{name} cannot be negative")
    if not allow_zero and result == 0:
        raise ValueError(f"{name} must be non-zero")
    return result


def _freeze(data: Mapping[str, object]) -> Mapping[str, object]:
    if not isinstance(data, Mapping):
        raise TypeError("Expected a mapping")
    return cast(Mapping[str, object], freeze_audit_value(data))


@dataclass(frozen=True, slots=True)
class DisruptionRule:
    """Explicit contractual response rule for a single disruption category."""

    disruption: SettlementDisruptionType | str
    action: DisruptionResponseAction | str
    requires_authorisation: bool = False
    fallback_reference: str | None = None
    calendar_id: str | None = None
    tolerance_quantity: Decimal | None = None
    tolerance_fraction: Decimal | None = None
    description: str = ""
    parameters: Mapping[str, object] = field(default_factory=dict)

    def __post_init__(self) -> None:
        disruption = SettlementDisruptionType(self.disruption)
        action = DisruptionResponseAction(self.action)
        if action not in _ALLOWED_ACTIONS_BY_DISRUPTION[disruption]:
            allowed = ", ".join(sorted(a.value for a in _ALLOWED_ACTIONS_BY_DISRUPTION[disruption]))
            raise ValueError(
                f"Action {action.value!r} is not permitted for disruption {disruption.value!r}; "
                f"allowed actions: [{allowed}]"
            )
        object.__setattr__(self, "disruption", disruption)
        object.__setattr__(self, "action", action)
        _exact_bool(self.requires_authorisation, "requires_authorisation")
        fb = _opt_text(self.fallback_reference, "fallback_reference")
        cal = _opt_text(self.calendar_id, "calendar_id")
        if action is DisruptionResponseAction.SUBSTITUTE_BENCHMARK and fb is None:
            raise ValueError("SUBSTITUTE_BENCHMARK requires fallback_reference (approved benchmark)")
        if action is DisruptionResponseAction.USE_FALLBACK and fb is None:
            raise ValueError("USE_FALLBACK requires fallback_reference")
        if action is DisruptionResponseAction.ADJUST_CALENDAR and cal is None:
            raise ValueError("ADJUST_CALENDAR requires calendar_id")
        object.__setattr__(self, "fallback_reference", fb)
        object.__setattr__(self, "calendar_id", cal)
        if self.tolerance_quantity is not None:
            object.__setattr__(
                self,
                "tolerance_quantity",
                _decimal(self.tolerance_quantity, "tolerance_quantity", allow_negative=False),
            )
        if self.tolerance_fraction is not None:
            object.__setattr__(
                self,
                "tolerance_fraction",
                _decimal(self.tolerance_fraction, "tolerance_fraction", allow_negative=False),
            )
        if not isinstance(self.description, str):
            raise TypeError("description must be a string")
        object.__setattr__(self, "parameters", _freeze(self.parameters))


@dataclass(frozen=True, slots=True)
class SettlementExceptionsPolicy:
    """Explicit collection of contractual disruption response rules."""

    policy_id: str
    version: str = "1"
    rules: Iterable[DisruptionRule] = ()
    allow_provisional: bool = False
    metadata: Mapping[str, object] = field(default_factory=dict)

    def __post_init__(self) -> None:
        object.__setattr__(self, "policy_id", _text(self.policy_id, "policy_id"))
        object.__setattr__(self, "version", _text(self.version, "version"))
        rule_tuple = tuple(self.rules)
        if not all(isinstance(r, DisruptionRule) for r in rule_tuple):
            raise TypeError("rules must contain DisruptionRule instances")
        seen: set[SettlementDisruptionType] = set()
        for r in rule_tuple:
            d = cast(SettlementDisruptionType, r.disruption)
            if d in seen:
                raise ValueError(f"Duplicate DisruptionRule for {d.value!r}")
            seen.add(d)
        object.__setattr__(self, "rules", rule_tuple)
        _exact_bool(self.allow_provisional, "allow_provisional")
        object.__setattr__(self, "metadata", _freeze(self.metadata))

    def rule_for(self, disruption: SettlementDisruptionType | str) -> DisruptionRule | None:
        """Return the configured :class:`DisruptionRule`, or ``None`` if not configured."""
        target = SettlementDisruptionType(disruption)
        for rule in self.rules:
            if rule.disruption is target:
                return rule
        return None

    def has_rule(self, disruption: SettlementDisruptionType | str) -> bool:
        """Return whether an explicit contractual rule exists for ``disruption``."""
        return self.rule_for(disruption) is not None


@dataclass(frozen=True, slots=True)
class DisruptionEvent:
    """Observed settlement disruption instance evaluated against an exceptions policy."""

    event_id: str
    contract_id: str
    disruption: SettlementDisruptionType | str
    occurred_on: date
    affected_obligation_ids: Iterable[str] = ()
    reason: str = ""
    authorised_by_contract: bool = False
    adjusted_date: date | None = None
    contracted_quantity: Decimal | None = None
    delivered_quantity: Decimal | None = None
    quantity_unit: str | None = None
    shortfall_obligation: SettlementObligation | None = None
    excess_adjustment: SettlementAdjustment | None = None
    parameters: Mapping[str, object] = field(default_factory=dict)

    def __post_init__(self) -> None:
        object.__setattr__(self, "event_id", _text(self.event_id, "event_id"))
        object.__setattr__(self, "contract_id", _text(self.contract_id, "contract_id"))
        object.__setattr__(self, "disruption", SettlementDisruptionType(self.disruption))
        _exact_date(self.occurred_on, "occurred_on")
        if isinstance(self.affected_obligation_ids, str):
            raise TypeError("affected_obligation_ids must be a sequence of obligation IDs")
        object.__setattr__(
            self,
            "affected_obligation_ids",
            tuple(_text(ob_id, "affected_obligation_ids") for ob_id in self.affected_obligation_ids),
        )
        if not isinstance(self.reason, str):
            raise TypeError("reason must be a string")
        _exact_bool(self.authorised_by_contract, "authorised_by_contract")
        if self.adjusted_date is not None:
            _exact_date(self.adjusted_date, "adjusted_date")
        if self.contracted_quantity is not None:
            object.__setattr__(
                self,
                "contracted_quantity",
                _decimal(self.contracted_quantity, "contracted_quantity", allow_negative=False),
            )
        if self.delivered_quantity is not None:
            object.__setattr__(
                self,
                "delivered_quantity",
                _decimal(self.delivered_quantity, "delivered_quantity", allow_negative=False),
            )
        object.__setattr__(self, "quantity_unit", _opt_text(self.quantity_unit, "quantity_unit"))
        if self.shortfall_obligation is not None and not isinstance(
            self.shortfall_obligation, SettlementObligation
        ):
            raise TypeError("shortfall_obligation must be a SettlementObligation")
        if self.excess_adjustment is not None and not isinstance(
            self.excess_adjustment, SettlementAdjustment
        ):
            raise TypeError("excess_adjustment must be a SettlementAdjustment")
        object.__setattr__(self, "parameters", _freeze(self.parameters))


@dataclass(frozen=True, slots=True)
class DisruptionOutcome:
    """Auditable contractual status produced by applying an explicit exceptions policy."""

    event_id: str
    contract_id: str
    disruption: SettlementDisruptionType
    action_applied: DisruptionResponseAction
    status: DisruptionOutcomeStatus
    requires_manual_resolution: bool
    auto_resolved: bool
    affected_obligation_ids: tuple[str, ...] = ()
    flagged_obligation_ids: tuple[str, ...] = ()
    resulting_obligations: tuple[SettlementObligation, ...] = ()
    resulting_adjustments: tuple[SettlementAdjustment, ...] = ()
    adjusted_date: date | None = None
    substitute_reference: str | None = None
    variance_quantity: Decimal | None = None
    within_tolerance: bool | None = None
    metadata: Mapping[str, object] = field(default_factory=dict)

    def __post_init__(self) -> None:
        if self.disruption in _NON_AUTO_RESOLVABLE_DISRUPTIONS and self.auto_resolved:
            raise ValueError(
                f"Disruption {self.disruption.value!r} cannot be marked auto_resolved=True"
            )
        object.__setattr__(self, "metadata", _freeze(self.metadata))


def default_settlement_exceptions_policy(
    *,
    policy_id: str = "DEFAULT-SETTLEMENT-EXCEPTIONS",
    version: str = "1",
    calendar_id: str = "UTC",
    fallback_benchmark_id: str = "CONTRACTUAL-FALLBACK-BENCHMARK",
    substitute_benchmark_id: str = "APPROVED-SUBSTITUTE-BENCHMARK",
    fallback_fx_reference: str = "CONTRACTUAL-FALLBACK-FX",
    allow_provisional: bool = True,
    excess_tolerance_fraction: Decimal = Decimal("0.05"),
) -> SettlementExceptionsPolicy:
    """Build a baseline explicit policy covering all 12 contractual disruption types."""
    return SettlementExceptionsPolicy(
        policy_id=policy_id,
        version=version,
        allow_provisional=allow_provisional,
        rules=(
            DisruptionRule(
                SettlementDisruptionType.MISSING_BENCHMARK,
                DisruptionResponseAction.USE_FALLBACK,
                requires_authorisation=True,
                fallback_reference=fallback_benchmark_id,
            ),
            DisruptionRule(
                SettlementDisruptionType.BENCHMARK_DISCONTINUED,
                DisruptionResponseAction.SUBSTITUTE_BENCHMARK,
                requires_authorisation=True,
                fallback_reference=substitute_benchmark_id,
            ),
            DisruptionRule(
                SettlementDisruptionType.EXCHANGE_CLOSURE,
                DisruptionResponseAction.ADJUST_CALENDAR,
                calendar_id=calendar_id,
            ),
            DisruptionRule(
                SettlementDisruptionType.MISSING_FX,
                DisruptionResponseAction.USE_FALLBACK,
                requires_authorisation=True,
                fallback_reference=fallback_fx_reference,
            ),
            DisruptionRule(
                SettlementDisruptionType.QUANTITY_UNAVAILABLE,
                DisruptionResponseAction.PROVISIONAL_CALCULATION,
            ),
            DisruptionRule(
                SettlementDisruptionType.QUALITY_UNAVAILABLE,
                DisruptionResponseAction.PROVISIONAL_CALCULATION,
                requires_authorisation=True,
            ),
            DisruptionRule(
                SettlementDisruptionType.DELIVERY_SHORTFALL,
                DisruptionResponseAction.PRODUCE_SHORTFALL_OBLIGATION,
            ),
            DisruptionRule(
                SettlementDisruptionType.DELIVERY_EXCESS,
                DisruptionResponseAction.APPLY_TOLERANCE_OR_ADJUSTMENT,
                tolerance_fraction=excess_tolerance_fraction,
            ),
            DisruptionRule(
                SettlementDisruptionType.FORCE_MAJEURE,
                DisruptionResponseAction.REQUIRE_CONTRACTUAL_RESOLUTION,
            ),
            DisruptionRule(
                SettlementDisruptionType.SETTLEMENT_DISPUTE,
                DisruptionResponseAction.FLAG_FOR_REVIEW,
            ),
            DisruptionRule(
                SettlementDisruptionType.FAILED_PAYMENT,
                DisruptionResponseAction.RECORD_FAILURE_STATUS,
            ),
            DisruptionRule(
                SettlementDisruptionType.FAILED_DELIVERY,
                DisruptionResponseAction.RECORD_FAILURE_STATUS,
            ),
        ),
    )


def apply_exceptions_policy(
    policy: SettlementExceptionsPolicy,
    event: DisruptionEvent,
) -> DisruptionOutcome:
    """Apply an explicitly configured :class:`SettlementExceptionsPolicy` rule to a disruption."""
    if not isinstance(policy, SettlementExceptionsPolicy):
        raise TypeError("policy must be a SettlementExceptionsPolicy")
    if not isinstance(event, DisruptionEvent):
        raise TypeError("event must be a DisruptionEvent")

    disruption = cast(SettlementDisruptionType, event.disruption)
    rule = policy.rule_for(disruption)
    if rule is None:
        raise ValueError(
            f"No explicit contractual rule configured in policy {policy.policy_id!r} "
            f"for disruption {disruption.value!r}"
        )

    if rule.requires_authorisation and not event.authorised_by_contract:
        raise ValueError(
            f"Rule for {disruption.value!r} ({rule.action.value!r}) requires explicit "
            "contractual authorisation (authorised_by_contract=True)"
        )

    action = cast(DisruptionResponseAction, rule.action)
    affected = tuple(event.affected_obligation_ids)
    base_meta: dict[str, object] = {
        "policy_id": policy.policy_id,
        "policy_version": policy.version,
        "occurred_on": event.occurred_on,
        "reason": event.reason,
    }

    if action is DisruptionResponseAction.FAIL:
        raise ValueError(
            f"Settlement halted for {disruption.value!r} on contract {event.contract_id!r}: "
            f"{event.reason or 'policy mandates failure'}"
        )

    if action is DisruptionResponseAction.DEFER:
        return DisruptionOutcome(
            event_id=event.event_id,
            contract_id=event.contract_id,
            disruption=disruption,
            action_applied=action,
            status=DisruptionOutcomeStatus.DEFERRED,
            requires_manual_resolution=True,
            auto_resolved=False,
            affected_obligation_ids=affected,
            metadata=base_meta,
        )

    if action is DisruptionResponseAction.USE_FALLBACK:
        return DisruptionOutcome(
            event_id=event.event_id,
            contract_id=event.contract_id,
            disruption=disruption,
            action_applied=action,
            status=DisruptionOutcomeStatus.FALLBACK_APPLIED,
            requires_manual_resolution=False,
            auto_resolved=True,
            affected_obligation_ids=affected,
            substitute_reference=rule.fallback_reference,
            metadata=base_meta,
        )

    if action is DisruptionResponseAction.SUBSTITUTE_BENCHMARK:
        return DisruptionOutcome(
            event_id=event.event_id,
            contract_id=event.contract_id,
            disruption=disruption,
            action_applied=action,
            status=DisruptionOutcomeStatus.BENCHMARK_SUBSTITUTED,
            requires_manual_resolution=False,
            auto_resolved=True,
            affected_obligation_ids=affected,
            substitute_reference=rule.fallback_reference,
            metadata=base_meta,
        )

    if action is DisruptionResponseAction.ADJUST_CALENDAR:
        if event.adjusted_date is None:
            raise ValueError(
                f"ADJUST_CALENDAR for {disruption.value!r} requires a calendar-adjusted_date"
            )
        base_meta["calendar_id"] = rule.calendar_id
        return DisruptionOutcome(
            event_id=event.event_id,
            contract_id=event.contract_id,
            disruption=disruption,
            action_applied=action,
            status=DisruptionOutcomeStatus.DATE_ADJUSTED,
            requires_manual_resolution=False,
            auto_resolved=True,
            affected_obligation_ids=affected,
            adjusted_date=event.adjusted_date,
            metadata=base_meta,
        )

    if action is DisruptionResponseAction.PROVISIONAL_CALCULATION:
        if not policy.allow_provisional:
            raise ValueError(
                f"Policy {policy.policy_id!r} does not permit provisional calculation for "
                f"{disruption.value!r}"
            )
        return DisruptionOutcome(
            event_id=event.event_id,
            contract_id=event.contract_id,
            disruption=disruption,
            action_applied=action,
            status=DisruptionOutcomeStatus.PROVISIONAL,
            requires_manual_resolution=True,
            auto_resolved=False,
            affected_obligation_ids=affected,
            metadata=base_meta,
        )

    if action is DisruptionResponseAction.PRODUCE_SHORTFALL_OBLIGATION:
        variance: Decimal | None = None
        if event.contracted_quantity is not None and event.delivered_quantity is not None:
            if event.delivered_quantity >= event.contracted_quantity:
                raise ValueError(
                    "DELIVERY_SHORTFALL requires delivered_quantity < contracted_quantity"
                )
            variance = event.contracted_quantity - event.delivered_quantity
        if event.shortfall_obligation is None:
            raise ValueError(
                "PRODUCE_SHORTFALL_OBLIGATION requires an explicitly supplied shortfall_obligation"
            )
        return DisruptionOutcome(
            event_id=event.event_id,
            contract_id=event.contract_id,
            disruption=disruption,
            action_applied=action,
            status=DisruptionOutcomeStatus.SHORTFALL_OBLIGATION_CREATED,
            requires_manual_resolution=False,
            auto_resolved=True,
            affected_obligation_ids=affected,
            resulting_obligations=(event.shortfall_obligation,),
            variance_quantity=variance,
            metadata=base_meta,
        )

    if action is DisruptionResponseAction.APPLY_TOLERANCE_OR_ADJUSTMENT:
        excess: Decimal | None = None
        within_tol: bool | None = None
        if event.contracted_quantity is not None and event.delivered_quantity is not None:
            if event.delivered_quantity <= event.contracted_quantity:
                raise ValueError(
                    "DELIVERY_EXCESS requires delivered_quantity > contracted_quantity"
                )
            excess = event.delivered_quantity - event.contracted_quantity
            tol_limits: list[Decimal] = []
            if rule.tolerance_quantity is not None:
                tol_limits.append(rule.tolerance_quantity)
            if rule.tolerance_fraction is not None:
                tol_limits.append(event.contracted_quantity * rule.tolerance_fraction)
            if tol_limits:
                within_tol = excess <= min(tol_limits)
        adjustments = (event.excess_adjustment,) if event.excess_adjustment is not None else ()
        needs_manual = within_tol is False and not adjustments
        return DisruptionOutcome(
            event_id=event.event_id,
            contract_id=event.contract_id,
            disruption=disruption,
            action_applied=action,
            status=DisruptionOutcomeStatus.TOLERANCE_OR_ADJUSTMENT_APPLIED,
            requires_manual_resolution=needs_manual,
            auto_resolved=not needs_manual,
            affected_obligation_ids=affected,
            flagged_obligation_ids=affected if needs_manual else (),
            resulting_adjustments=adjustments,
            variance_quantity=excess,
            within_tolerance=within_tol,
            metadata=base_meta,
        )

    if action is DisruptionResponseAction.REQUIRE_CONTRACTUAL_RESOLUTION:
        return DisruptionOutcome(
            event_id=event.event_id,
            contract_id=event.contract_id,
            disruption=disruption,
            action_applied=action,
            status=DisruptionOutcomeStatus.REQUIRES_CONTRACTUAL_RESOLUTION,
            requires_manual_resolution=True,
            auto_resolved=False,
            affected_obligation_ids=affected,
            flagged_obligation_ids=affected,
            metadata=base_meta,
        )

    if action is DisruptionResponseAction.FLAG_FOR_REVIEW:
        return DisruptionOutcome(
            event_id=event.event_id,
            contract_id=event.contract_id,
            disruption=disruption,
            action_applied=action,
            status=DisruptionOutcomeStatus.FLAGGED_FOR_REVIEW,
            requires_manual_resolution=True,
            auto_resolved=False,
            affected_obligation_ids=affected,
            flagged_obligation_ids=affected,
            metadata=base_meta,
        )

    # DisruptionResponseAction.RECORD_FAILURE_STATUS
    failure_status = (
        DisruptionOutcomeStatus.FAILED_PAYMENT
        if disruption is SettlementDisruptionType.FAILED_PAYMENT
        else DisruptionOutcomeStatus.FAILED_DELIVERY
    )
    return DisruptionOutcome(
        event_id=event.event_id,
        contract_id=event.contract_id,
        disruption=disruption,
        action_applied=action,
        status=failure_status,
        requires_manual_resolution=True,
        auto_resolved=False,
        affected_obligation_ids=affected,
        flagged_obligation_ids=affected,
        metadata=base_meta,
    )
