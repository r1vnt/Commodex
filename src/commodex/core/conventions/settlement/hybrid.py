"""Hybrid and multi-obligation settlement conventions.

Many commodity contracts discharge through several simultaneous obligations
rather than a single scalar cash flow—for example, physical delivery paired
with invoice payment, quality or quantity-imbalance adjustments, provisional
and final payments, election-driven optional settlement, or multi-leg
combinations of monetary and physical obligations.

This module models those composite conventions and emits multi-obligation
:class:`SettlementResult` records without collapsing heterogeneous cash and
physical obligations into a single numerical amount.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from datetime import date
from enum import StrEnum
from types import MappingProxyType
from typing import cast

from ...calendar.provenance import freeze_audit_value
from ..types import (
    ConventionId,
    ConventionMetadata,
    ConventionVersion,
    EffectivePeriod,
)
from .enums import SettlementEvent, SettlementMethod
from .types import (
    CashObligation,
    PhysicalObligation,
    SettlementAdjustment,
    SettlementContext,
    SettlementConvention,
    SettlementElection,
    SettlementInstruction,
    SettlementObligation,
    SettlementReference,
    SettlementResult,
)

__all__ = [
    "HybridArrangement",
    "HybridObligationType",
    "HybridSettlementConvention",
    "HybridSettlementLeg",
    "LegSettlementAllocation",
    "default_hybrid_convention",
    "evaluate_hybrid_settlement",
    "group_obligations_by_commodity",
    "group_obligations_by_currency",
    "validate_hybrid_election",
]

_CASH_METHODS = frozenset(
    {
        SettlementMethod.CASH,
        SettlementMethod.NET_CASH,
        SettlementMethod.GROSS_CASH,
    }
)

_PHYSICAL_METHODS = frozenset(
    {
        SettlementMethod.PHYSICAL,
        SettlementMethod.NET_PHYSICAL,
        SettlementMethod.GROSS_PHYSICAL,
    }
)


class HybridArrangement(StrEnum):
    """Canonical multi-obligation commodity settlement arrangements."""

    PHYSICAL_DELIVERY = "physical_delivery"
    """Commodity delivery plus invoice payment."""

    QUALITY_ADJUSTMENT = "quality_adjustment"
    """Commodity delivery plus quality price adjustment."""

    QUANTITY_IMBALANCE = "quantity_imbalance"
    """Delivered quantity plus imbalance payment."""

    PROVISIONAL_PRICING = "provisional_pricing"
    """Physical transfer plus provisional and final financial payments."""

    OPTIONAL_SETTLEMENT = "optional_settlement"
    """Physical or cash obligation depending on a valid contractual election."""

    MULTI_LEG_SETTLEMENT = "multi_leg_settlement"
    """Several simultaneous monetary and physical obligations."""


class HybridObligationType(StrEnum):
    """Permitted obligation class for a leg in a hybrid settlement convention."""

    CASH = "cash"
    PHYSICAL = "physical"
    EITHER = "either"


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


def _exact_int(value: object, name: str, *, allow_negative: bool = True) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise TypeError(f"{name} must be an integer")
    if not allow_negative and value < 0:
        raise ValueError(f"{name} cannot be negative")
    return value


def _freeze(data: Mapping[str, object]) -> Mapping[str, object]:
    if not isinstance(data, Mapping):
        raise TypeError("Expected a mapping")
    return cast(Mapping[str, object], freeze_audit_value(data))


@dataclass(frozen=True, slots=True)
class HybridSettlementLeg:
    """Declarative specification of one obligation leg in a hybrid settlement."""

    leg_id: str
    obligation_type: HybridObligationType | str
    required: bool = True
    provisional: bool = False
    description: str = ""
    parameters: Mapping[str, object] = field(default_factory=dict)

    def __post_init__(self) -> None:
        object.__setattr__(self, "leg_id", _text(self.leg_id, "leg_id"))
        object.__setattr__(self, "obligation_type", HybridObligationType(self.obligation_type))
        _exact_bool(self.required, "required")
        _exact_bool(self.provisional, "provisional")
        if not isinstance(self.description, str):
            raise TypeError("description must be a string")
        object.__setattr__(self, "parameters", _freeze(self.parameters))


@dataclass(frozen=True, slots=True)
class HybridSettlementConvention:
    """Convention governing simultaneous monetary and/or physical settlement legs."""

    convention_id: ConventionId | str
    version: ConventionVersion | str
    arrangement: HybridArrangement | str
    legs: Iterable[HybridSettlementLeg]
    method: SettlementMethod | str = SettlementMethod.HYBRID
    event: SettlementEvent | str = SettlementEvent.FINAL_SETTLEMENT
    allow_provisional: bool = False
    allowed_elected_methods: Iterable[SettlementMethod | str] = ()
    election_deadline: date | None = None
    calendar_id: str | None = None
    settlement_lag_days: int = 0
    effective_period: EffectivePeriod = EffectivePeriod()
    metadata: ConventionMetadata = ConventionMetadata()
    parameters: Mapping[str, object] = field(default_factory=dict)

    def __post_init__(self) -> None:
        object.__setattr__(self, "convention_id", ConventionId(self.convention_id))
        object.__setattr__(self, "version", ConventionVersion(self.version))
        arrangement = HybridArrangement(self.arrangement)
        object.__setattr__(self, "arrangement", arrangement)

        leg_tuple = tuple(self.legs)
        if not leg_tuple:
            raise ValueError("HybridSettlementConvention requires at least one leg")
        if not all(isinstance(leg, HybridSettlementLeg) for leg in leg_tuple):
            raise TypeError("legs must contain HybridSettlementLeg instances")
        seen_ids: set[str] = set()
        for leg in leg_tuple:
            if leg.leg_id in seen_ids:
                raise ValueError(f"Duplicate leg_id {leg.leg_id!r}")
            seen_ids.add(leg.leg_id)
        object.__setattr__(self, "legs", leg_tuple)

        method = SettlementMethod(self.method)
        if arrangement is HybridArrangement.OPTIONAL_SETTLEMENT and method not in {
            SettlementMethod.OPTIONAL,
            SettlementMethod.HYBRID,
        }:
            raise ValueError(
                "OPTIONAL_SETTLEMENT arrangement requires method 'optional' or 'hybrid'"
            )
        has_cash_leg = any(leg.obligation_type is HybridObligationType.CASH for leg in leg_tuple)
        has_phys_leg = any(leg.obligation_type is HybridObligationType.PHYSICAL for leg in leg_tuple)
        if has_cash_leg and has_phys_leg and method in _CASH_METHODS:
            raise ValueError(
                f"Cash-only method {method.value!r} cannot be used with physical legs"
            )
        object.__setattr__(self, "method", method)
        object.__setattr__(self, "event", SettlementEvent(self.event))

        _exact_bool(self.allow_provisional, "allow_provisional")
        if any(leg.provisional for leg in leg_tuple) and not self.allow_provisional:
            raise ValueError(
                "allow_provisional must be True when a convention defines provisional legs"
            )

        if isinstance(self.allowed_elected_methods, str):
            raise TypeError("allowed_elected_methods must be a collection of SettlementMethod")
        elected_set = frozenset(SettlementMethod(m) for m in self.allowed_elected_methods)
        if SettlementMethod.OPTIONAL in elected_set:
            raise ValueError("allowed_elected_methods cannot include 'optional'")
        if not elected_set and (
            arrangement is HybridArrangement.OPTIONAL_SETTLEMENT
            or method is SettlementMethod.OPTIONAL
        ):
            elected_set = frozenset({SettlementMethod.CASH, SettlementMethod.PHYSICAL})
        object.__setattr__(self, "allowed_elected_methods", elected_set)

        if self.election_deadline is not None:
            _exact_date(self.election_deadline, "election_deadline")
        object.__setattr__(self, "calendar_id", _opt_text(self.calendar_id, "calendar_id"))
        _exact_int(self.settlement_lag_days, "settlement_lag_days", allow_negative=False)
        if not isinstance(self.effective_period, EffectivePeriod):
            raise TypeError("effective_period must be an EffectivePeriod")
        if not isinstance(self.metadata, ConventionMetadata):
            raise TypeError("metadata must be ConventionMetadata")
        object.__setattr__(self, "parameters", _freeze(self.parameters))

    @property
    def reference(self) -> SettlementReference:
        """Return the versioned :class:`SettlementReference` for this convention."""
        return SettlementReference(self.convention_id, self.version)

    @property
    def leg_ids(self) -> tuple[str, ...]:
        """Return all leg identifiers in declaration order."""
        return tuple(leg.leg_id for leg in self.legs)

    def get_leg(self, leg_id: str) -> HybridSettlementLeg:
        """Return the :class:`HybridSettlementLeg` matching ``leg_id``."""
        key = _text(leg_id, "leg_id")
        for leg in self.legs:
            if leg.leg_id == key:
                return leg
        raise KeyError(f"Unknown hybrid settlement leg {key!r}")

    def to_settlement_convention(self) -> SettlementConvention:
        """Project to a core :class:`SettlementConvention` for registry interoperability."""
        merged_params: dict[str, object] = dict(self.parameters)
        merged_params.update(
            {
                "hybrid_arrangement": cast(HybridArrangement, self.arrangement).value,
                "leg_ids": self.leg_ids,
                "allowed_elected_methods": tuple(
                    sorted(m.value for m in cast(frozenset[SettlementMethod], self.allowed_elected_methods))
                ),
            }
        )
        return SettlementConvention(
            convention_id=self.convention_id,
            version=self.version,
            method=self.method,
            event=self.event,
            calendar_id=self.calendar_id,
            settlement_lag_days=self.settlement_lag_days,
            allow_provisional=self.allow_provisional,
            effective_period=self.effective_period,
            metadata=self.metadata,
            parameters=merged_params,
        )


@dataclass(frozen=True, slots=True)
class LegSettlementAllocation:
    """Typed obligations, adjustments, and instructions assigned to one hybrid leg."""

    leg_id: str
    obligations: Iterable[SettlementObligation]
    adjustments: Iterable[SettlementAdjustment] = ()
    instructions: Iterable[SettlementInstruction] = ()

    def __post_init__(self) -> None:
        object.__setattr__(self, "leg_id", _text(self.leg_id, "leg_id"))
        obs = tuple(self.obligations)
        if not obs:
            raise ValueError(f"Allocation for leg {self.leg_id!r} must include at least one obligation")
        if not all(isinstance(ob, SettlementObligation) for ob in obs):
            raise TypeError("obligations must contain SettlementObligation instances")
        object.__setattr__(self, "obligations", obs)
        adjs = tuple(self.adjustments)
        if not all(isinstance(adj, SettlementAdjustment) for adj in adjs):
            raise TypeError("adjustments must contain SettlementAdjustment instances")
        object.__setattr__(self, "adjustments", adjs)
        insts = tuple(self.instructions)
        if not all(isinstance(inst, SettlementInstruction) for inst in insts):
            raise TypeError("instructions must contain SettlementInstruction instances")
        object.__setattr__(self, "instructions", insts)


def default_hybrid_convention(
    arrangement: HybridArrangement | str,
    *,
    convention_id: ConventionId | str | None = None,
    version: ConventionVersion | str = "1",
    legs: Iterable[HybridSettlementLeg] | None = None,
    allowed_elected_methods: Iterable[SettlementMethod | str] = (),
    election_deadline: date | None = None,
    calendar_id: str | None = None,
    settlement_lag_days: int = 0,
    effective_period: EffectivePeriod = EffectivePeriod(),
    metadata: ConventionMetadata = ConventionMetadata(),
    parameters: Mapping[str, object] | None = None,
) -> HybridSettlementConvention:
    """Build a canonical :class:`HybridSettlementConvention` for a supported arrangement."""
    arr = HybridArrangement(arrangement)
    cid = convention_id if convention_id is not None else f"HYBRID-{arr.value.upper()}"
    params = {} if parameters is None else parameters

    if arr is HybridArrangement.PHYSICAL_DELIVERY:
        default_legs = (
            HybridSettlementLeg(
                "commodity_delivery",
                HybridObligationType.PHYSICAL,
                required=True,
                description="Physical commodity delivery obligation",
            ),
            HybridSettlementLeg(
                "invoice_payment",
                HybridObligationType.CASH,
                required=True,
                description="Commercial invoice monetary payment",
            ),
        )
        return HybridSettlementConvention(
            convention_id=cid,
            version=version,
            arrangement=arr,
            legs=default_legs if legs is None else legs,
            method=SettlementMethod.HYBRID,
            calendar_id=calendar_id,
            settlement_lag_days=settlement_lag_days,
            effective_period=effective_period,
            metadata=metadata,
            parameters=params,
        )

    if arr is HybridArrangement.QUALITY_ADJUSTMENT:
        default_legs = (
            HybridSettlementLeg(
                "commodity_delivery",
                HybridObligationType.PHYSICAL,
                required=True,
                description="Physical commodity delivery obligation",
            ),
            HybridSettlementLeg(
                "quality_price_adjustment",
                HybridObligationType.CASH,
                required=True,
                description="Monetary price adjustment for delivered quality/grade differential",
            ),
            HybridSettlementLeg(
                "invoice_payment",
                HybridObligationType.CASH,
                required=False,
                description="Base commercial invoice payment if settled separately",
            ),
        )
        return HybridSettlementConvention(
            convention_id=cid,
            version=version,
            arrangement=arr,
            legs=default_legs if legs is None else legs,
            method=SettlementMethod.HYBRID,
            calendar_id=calendar_id,
            settlement_lag_days=settlement_lag_days,
            effective_period=effective_period,
            metadata=metadata,
            parameters=params,
        )

    if arr is HybridArrangement.QUANTITY_IMBALANCE:
        default_legs = (
            HybridSettlementLeg(
                "delivered_quantity",
                HybridObligationType.PHYSICAL,
                required=True,
                description="Delivered physical quantity",
            ),
            HybridSettlementLeg(
                "imbalance_payment",
                HybridObligationType.CASH,
                required=True,
                description="Cash imbalance settlement for over/under-delivery variance",
            ),
        )
        return HybridSettlementConvention(
            convention_id=cid,
            version=version,
            arrangement=arr,
            legs=default_legs if legs is None else legs,
            method=SettlementMethod.HYBRID,
            calendar_id=calendar_id,
            settlement_lag_days=settlement_lag_days,
            effective_period=effective_period,
            metadata=metadata,
            parameters=params,
        )

    if arr is HybridArrangement.PROVISIONAL_PRICING:
        default_legs = (
            HybridSettlementLeg(
                "physical_transfer",
                HybridObligationType.PHYSICAL,
                required=True,
                description="Physical transfer of the underlying commodity",
            ),
            HybridSettlementLeg(
                "provisional_payment",
                HybridObligationType.CASH,
                required=True,
                provisional=True,
                description="Initial provisional monetary payment",
            ),
            HybridSettlementLeg(
                "final_payment",
                HybridObligationType.CASH,
                required=False,
                description="Final or true-up monetary payment once final price/assay is known",
            ),
        )
        return HybridSettlementConvention(
            convention_id=cid,
            version=version,
            arrangement=arr,
            legs=default_legs if legs is None else legs,
            method=SettlementMethod.HYBRID,
            allow_provisional=True,
            calendar_id=calendar_id,
            settlement_lag_days=settlement_lag_days,
            effective_period=effective_period,
            metadata=metadata,
            parameters=params,
        )

    if arr is HybridArrangement.OPTIONAL_SETTLEMENT:
        default_legs = (
            HybridSettlementLeg(
                "elected_discharge",
                HybridObligationType.EITHER,
                required=True,
                description="Physical or cash obligation determined by a valid election",
            ),
        )
        return HybridSettlementConvention(
            convention_id=cid,
            version=version,
            arrangement=arr,
            legs=default_legs if legs is None else legs,
            method=SettlementMethod.OPTIONAL,
            allowed_elected_methods=allowed_elected_methods,
            election_deadline=election_deadline,
            calendar_id=calendar_id,
            settlement_lag_days=settlement_lag_days,
            effective_period=effective_period,
            metadata=metadata,
            parameters=params,
        )

    # HybridArrangement.MULTI_LEG_SETTLEMENT
    default_legs = (
        HybridSettlementLeg(
            "physical_legs",
            HybridObligationType.PHYSICAL,
            required=True,
            description="One or more physical commodity delivery obligations",
        ),
        HybridSettlementLeg(
            "cash_legs",
            HybridObligationType.CASH,
            required=True,
            description="One or more monetary settlement obligations",
        ),
    )
    return HybridSettlementConvention(
        convention_id=cid,
        version=version,
        arrangement=arr,
        legs=default_legs if legs is None else legs,
        method=SettlementMethod.HYBRID,
        calendar_id=calendar_id,
        settlement_lag_days=settlement_lag_days,
        effective_period=effective_period,
        metadata=metadata,
        parameters=params,
    )


def validate_hybrid_election(
    convention: HybridSettlementConvention,
    election: SettlementElection,
) -> None:
    """Validate a :class:`SettlementElection` against an optional/hybrid convention."""
    if not isinstance(convention, HybridSettlementConvention):
        raise TypeError("convention must be a HybridSettlementConvention")
    if not isinstance(election, SettlementElection):
        raise TypeError("election must be a SettlementElection")
    allowed = cast(frozenset[SettlementMethod], convention.allowed_elected_methods)
    if allowed and election.elected_method not in allowed:
        permitted = ", ".join(sorted(m.value for m in allowed))
        raise ValueError(
            f"Elected method {election.elected_method.value!r} is not permitted; "
            f"allowed methods: [{permitted}]"
        )
    if (
        convention.election_deadline is not None
        and election.election_date > convention.election_deadline
    ):
        raise ValueError(
            f"Election date {election.election_date.isoformat()} exceeds deadline "
            f"{convention.election_deadline.isoformat()}"
        )


def _validate_leg_obligations(
    leg: HybridSettlementLeg,
    obligations: tuple[SettlementObligation, ...],
    *,
    election: SettlementElection | None,
) -> None:
    if leg.obligation_type is HybridObligationType.CASH:
        if not all(isinstance(ob, CashObligation) for ob in obligations):
            raise ValueError(f"Leg {leg.leg_id!r} accepts only CashObligation records")
    elif leg.obligation_type is HybridObligationType.PHYSICAL:
        if not all(isinstance(ob, PhysicalObligation) for ob in obligations):
            raise ValueError(f"Leg {leg.leg_id!r} accepts only PhysicalObligation records")
    else:
        # HybridObligationType.EITHER — enforce elected method when present
        if election is None:
            return
        elected = cast(SettlementMethod, election.elected_method)
        if elected in _CASH_METHODS and not all(isinstance(ob, CashObligation) for ob in obligations):
            raise ValueError(
                f"Leg {leg.leg_id!r} elected {elected.value!r} and accepts only CashObligation records"
            )
        if elected in _PHYSICAL_METHODS and not all(
            isinstance(ob, PhysicalObligation) for ob in obligations
        ):
            raise ValueError(
                f"Leg {leg.leg_id!r} elected {elected.value!r} and accepts only PhysicalObligation records"
            )


def evaluate_hybrid_settlement(
    convention: HybridSettlementConvention,
    *,
    settlement_date: date,
    allocations: Iterable[LegSettlementAllocation],
    election: SettlementElection | None = None,
    event: SettlementEvent | str | None = None,
    context: SettlementContext | None = None,
    is_provisional: bool = False,
    metadata: Mapping[str, object] | None = None,
) -> SettlementResult:
    """Validate leg allocations and emit a multi-obligation :class:`SettlementResult`."""
    if not isinstance(convention, HybridSettlementConvention):
        raise TypeError("convention must be a HybridSettlementConvention")
    if context is not None and not isinstance(context, SettlementContext):
        raise TypeError("context must be a SettlementContext")
    due = _exact_date(settlement_date, "settlement_date")
    _exact_bool(is_provisional, "is_provisional")
    if is_provisional and not convention.allow_provisional:
        raise ValueError("HybridSettlementConvention does not permit provisional settlement")

    needs_election = (
        convention.method is SettlementMethod.OPTIONAL
        or convention.arrangement is HybridArrangement.OPTIONAL_SETTLEMENT
    )
    if needs_election and election is None:
        raise ValueError(
            "Optional hybrid settlement requires a valid SettlementElection"
        )
    if election is not None:
        validate_hybrid_election(convention, election)

    alloc_tuple = tuple(allocations)
    if not alloc_tuple:
        raise ValueError("allocations must contain at least one LegSettlementAllocation")
    if not all(isinstance(alloc, LegSettlementAllocation) for alloc in alloc_tuple):
        raise TypeError("allocations must contain LegSettlementAllocation instances")

    by_leg: dict[str, LegSettlementAllocation] = {}
    all_obligations: list[SettlementObligation] = []
    all_adjustments: list[SettlementAdjustment] = []
    all_instructions: list[SettlementInstruction] = []
    seen_ob_ids: set[str] = set()

    for alloc in alloc_tuple:
        if alloc.leg_id in by_leg:
            raise ValueError(f"Duplicate allocation for leg {alloc.leg_id!r}")
        try:
            leg = convention.get_leg(alloc.leg_id)
        except KeyError as exc:
            raise ValueError(f"Unknown leg_id {alloc.leg_id!r} for convention {convention.convention_id}") from exc
        _validate_leg_obligations(leg, tuple(alloc.obligations), election=election)
        for ob in alloc.obligations:
            if ob.obligation_id in seen_ob_ids:
                raise ValueError(f"Duplicate obligation_id {ob.obligation_id!r} across hybrid legs")
            seen_ob_ids.add(ob.obligation_id)
            all_obligations.append(ob)
        all_adjustments.extend(alloc.adjustments)
        all_instructions.extend(alloc.instructions)
        by_leg[alloc.leg_id] = alloc

    missing_legs = [
        leg.leg_id
        for leg in convention.legs
        if leg.required and leg.leg_id not in by_leg
    ]
    if missing_legs:
        raise ValueError(
            f"Missing required hybrid settlement legs: {', '.join(missing_legs)}"
        )

    resolved_event = convention.event if event is None else SettlementEvent(event)
    resolved_method = election.elected_method if election is not None else convention.method

    cash_count = sum(1 for ob in all_obligations if isinstance(ob, CashObligation))
    phys_count = sum(1 for ob in all_obligations if isinstance(ob, PhysicalObligation))
    leg_map = {
        leg_id: tuple(ob.obligation_id for ob in alloc.obligations)
        for leg_id, alloc in by_leg.items()
    }

    meta: dict[str, object] = {} if metadata is None else dict(metadata)
    meta.update(
        {
            "arrangement": cast(HybridArrangement, convention.arrangement).value,
            "leg_allocations": leg_map,
            "cash_obligation_count": cash_count,
            "physical_obligation_count": phys_count,
            "total_obligation_count": len(all_obligations),
        }
    )

    return SettlementResult(
        convention_id=convention.convention_id,
        reference_version=convention.version,
        event=resolved_event,
        method=resolved_method,
        settlement_date=due,
        obligations=all_obligations,
        adjustments=all_adjustments,
        instructions=all_instructions,
        election=election,
        is_provisional=is_provisional,
        settlement_period=context.settlement_period if context is not None else None,
        metadata=meta,
    )


def group_obligations_by_currency(
    result: SettlementResult,
) -> Mapping[str, tuple[CashObligation, ...]]:
    """Group monetary obligations on a :class:`SettlementResult` by currency without cross-currency summing."""
    if not isinstance(result, SettlementResult):
        raise TypeError("result must be a SettlementResult")
    grouped: dict[str, list[CashObligation]] = {}
    for ob in result.cash_obligations:
        grouped.setdefault(ob.currency, []).append(ob)
    return MappingProxyType({ccy: tuple(items) for ccy, items in grouped.items()})


def group_obligations_by_commodity(
    result: SettlementResult,
) -> Mapping[str, tuple[PhysicalObligation, ...]]:
    """Group physical obligations on a :class:`SettlementResult` by commodity identifier."""
    if not isinstance(result, SettlementResult):
        raise TypeError("result must be a SettlementResult")
    grouped: dict[str, list[PhysicalObligation]] = {}
    for ob in result.physical_obligations:
        grouped.setdefault(ob.commodity_id, []).append(ob)
    return MappingProxyType({cid: tuple(items) for cid, items in grouped.items()})
