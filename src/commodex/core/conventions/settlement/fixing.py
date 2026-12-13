"""Contractual treatment and point-in-time interpretation of benchmark fixings.

Calendar conventions determine which fixing dates are expected. This module
interprets observations for those expected dates for settlement—handling single
and multiple fixings, scheduled windows, event-anchored pricing (delivery,
loading, bill-of-lading, publication dates), preliminary/final/corrected
observations, missing fixings, disrupted periods, benchmark substitution, and
strict point-in-time observation eligibility without look-ahead bias.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from datetime import UTC, date, datetime
from decimal import Decimal
from enum import StrEnum
from typing import cast

from ...calendar.provenance import freeze_audit_value
from ...calendar.types import UTCTimestamp
from .averaging import AveragingObservation
from .cash import PriceObservation
from .types import SettlementPeriod

__all__ = [
    "BenchmarkSubstitutionRule",
    "DisruptionPolicy",
    "FixingAnchorRule",
    "FixingAnchorType",
    "FixingConvention",
    "FixingMode",
    "FixingObservation",
    "FixingResolution",
    "FixingStatus",
    "MissingFixingPolicy",
    "ResolvedFixing",
    "is_observation_eligible_at",
    "resolve_fixings",
]


class FixingMode(StrEnum):
    """Cardinality and structure of expected benchmark fixings."""

    SINGLE_FIXING = "single_fixing"
    """Exactly one expected fixing date."""

    MULTIPLE_FIXINGS = "multiple_fixings"
    """An explicit sequence of expected fixing dates."""

    SCHEDULED_WINDOW = "scheduled_window"
    """Expected fixing dates falling within a scheduled settlement window."""


class FixingAnchorType(StrEnum):
    """Contractual event or date type relative to which pricing dates are anchored."""

    SCHEDULED_DATE = "scheduled_date"
    """Fixed calendar/contractual date schedule."""

    DELIVERY_DATE = "delivery_date"
    """Pricing relative to physical delivery date or period."""

    LOADING_DATE = "loading_date"
    """Pricing relative to cargo or physical loading date."""

    BILL_OF_LADING_DATE = "bill_of_lading_date"
    """Pricing relative to bill-of-lading (B/L) date."""

    PUBLICATION_DATE = "publication_date"
    """Pricing relative to benchmark publication date."""


class FixingStatus(StrEnum):
    """Lifecycle publication status of a benchmark fixing observation."""

    PRELIMINARY = "preliminary"
    """Initial preliminary/indicative fixing subject to finalisation."""

    FINAL = "final"
    """Final published benchmark fixing."""

    CORRECTED = "corrected"
    """Official restated or corrected benchmark fixing superseding earlier values."""


class MissingFixingPolicy(StrEnum):
    """Contractual treatment when an expected fixing observation is missing."""

    ERROR = "error"
    """Raise an error when any expected fixing is unavailable."""

    SKIP = "skip"
    """Exclude missing fixing dates (subject to minimum required fixings)."""

    CARRY_FORWARD = "carry_forward"
    """Carry forward the most recent prior eligible fixing on the same benchmark."""

    DEFER = "defer"
    """Mark the resolution incomplete/provisional pending availability."""

    SUBSTITUTE_BENCHMARK = "substitute_benchmark"
    """Resolve using a contractually authorised substitute benchmark."""


class DisruptionPolicy(StrEnum):
    """Contractual treatment of disrupted fixing dates or periods."""

    ERROR = "error"
    """Fail when an expected fixing date is disrupted."""

    POSTPONE = "postpone"
    """Use an authorised postponed replacement fixing date."""

    OMIT = "omit"
    """Omit disrupted dates from the fixing set (subject to minimum required fixings)."""

    FALLBACK_BENCHMARK = "fallback_benchmark"
    """Resolve disrupted dates via a contractually authorised substitute benchmark."""

    PROVISIONAL = "provisional"
    """Allow a preliminary fixing as provisional settlement during disruption."""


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
class FixingAnchorRule:
    """Declarative rule anchoring a fixing schedule to delivery, loading, B/L, or publication dates."""

    anchor_type: FixingAnchorType | str
    offset_before: int = 0
    offset_after: int = 0
    include_anchor_date: bool = True
    calendar_id: str | None = None
    description: str = ""
    parameters: Mapping[str, object] = field(default_factory=dict)

    def __post_init__(self) -> None:
        object.__setattr__(self, "anchor_type", FixingAnchorType(self.anchor_type))
        _exact_int(self.offset_before, "offset_before", allow_negative=False)
        _exact_int(self.offset_after, "offset_after", allow_negative=False)
        _exact_bool(self.include_anchor_date, "include_anchor_date")
        object.__setattr__(self, "calendar_id", _opt_text(self.calendar_id, "calendar_id"))
        if not isinstance(self.description, str):
            raise TypeError("description must be a string")
        object.__setattr__(self, "parameters", _freeze(self.parameters))


@dataclass(frozen=True, slots=True)
class BenchmarkSubstitutionRule:
    """Contractually authorised substitute benchmark chain and adjustment terms."""

    primary_benchmark_id: str
    substitute_benchmark_ids: Iterable[str]
    spread_adjustment: Decimal = Decimal(0)
    scale_factor: Decimal = Decimal(1)
    requires_disruption_or_missing: bool = True
    reason: str = ""

    def __post_init__(self) -> None:
        primary = _text(self.primary_benchmark_id, "primary_benchmark_id")
        object.__setattr__(self, "primary_benchmark_id", primary)
        if isinstance(self.substitute_benchmark_ids, str):
            raise TypeError("substitute_benchmark_ids must be a sequence of benchmark identifiers")
        subs: list[str] = []
        seen: set[str] = set()
        for item in self.substitute_benchmark_ids:
            sub = _text(item, "substitute_benchmark_ids")
            if sub == primary:
                raise ValueError("substitute_benchmark_ids cannot include primary_benchmark_id")
            if sub in seen:
                raise ValueError(f"Duplicate substitute benchmark {sub!r}")
            seen.add(sub)
            subs.append(sub)
        if not subs:
            raise ValueError("substitute_benchmark_ids must contain at least one substitute benchmark")
        object.__setattr__(self, "substitute_benchmark_ids", tuple(subs))
        object.__setattr__(
            self, "spread_adjustment", _decimal(self.spread_adjustment, "spread_adjustment")
        )
        object.__setattr__(
            self,
            "scale_factor",
            _decimal(self.scale_factor, "scale_factor", allow_negative=False, allow_zero=False),
        )
        _exact_bool(self.requires_disruption_or_missing, "requires_disruption_or_missing")
        if not isinstance(self.reason, str):
            raise TypeError("reason must be a string")

    def adjust_price(self, substitute_price: Decimal) -> Decimal:
        """Apply contractual scaling and spread adjustment to a substitute benchmark price."""
        return _decimal(substitute_price, "substitute_price") * self.scale_factor + self.spread_adjustment


@dataclass(frozen=True, slots=True)
class FixingObservation:
    """Single published benchmark observation with lifecycle status and point-in-time metadata."""

    benchmark_id: str
    fixing_date: date
    price: Decimal
    status: FixingStatus | str = FixingStatus.FINAL
    published_at: datetime | None = None
    publication_date: date | None = None
    revision: int = 0
    disrupted: bool = False
    replacement_for_date: date | None = None
    currency: str | None = None
    price_unit: str | None = None
    source: str | None = None
    parameters: Mapping[str, object] = field(default_factory=dict)

    def __post_init__(self) -> None:
        object.__setattr__(self, "benchmark_id", _text(self.benchmark_id, "benchmark_id"))
        _exact_date(self.fixing_date, "fixing_date")
        object.__setattr__(self, "price", _decimal(self.price, "price"))
        object.__setattr__(self, "status", FixingStatus(self.status))
        if self.published_at is not None:
            object.__setattr__(self, "published_at", UTCTimestamp(self.published_at).value)
        if self.publication_date is not None:
            _exact_date(self.publication_date, "publication_date")
        _exact_int(self.revision, "revision", allow_negative=False)
        _exact_bool(self.disrupted, "disrupted")
        if self.replacement_for_date is not None:
            repl = _exact_date(self.replacement_for_date, "replacement_for_date")
            if repl >= self.fixing_date:
                raise ValueError("replacement_for_date must precede the postponed fixing_date")
        object.__setattr__(self, "currency", _opt_text(self.currency, "currency"))
        object.__setattr__(self, "price_unit", _opt_text(self.price_unit, "price_unit"))
        object.__setattr__(self, "source", _opt_text(self.source, "source"))
        object.__setattr__(self, "parameters", _freeze(self.parameters))


@dataclass(frozen=True, slots=True)
class FixingConvention:
    """Declarative convention governing how benchmark fixings are interpreted for settlement."""

    benchmark_id: str
    mode: FixingMode | str = FixingMode.SINGLE_FIXING
    anchor_rule: FixingAnchorRule | None = None
    allow_preliminary: bool = False
    prefer_corrected: bool = True
    missing_policy: MissingFixingPolicy | str = MissingFixingPolicy.ERROR
    disruption_policy: DisruptionPolicy | str = DisruptionPolicy.ERROR
    max_disruption_days: int | None = None
    substitution_rule: BenchmarkSubstitutionRule | None = None
    min_required_fixings: int | None = None
    calendar_id: str | None = None
    currency: str | None = None
    price_unit: str | None = None
    parameters: Mapping[str, object] = field(default_factory=dict)

    def __post_init__(self) -> None:
        bm = _text(self.benchmark_id, "benchmark_id")
        object.__setattr__(self, "benchmark_id", bm)
        object.__setattr__(self, "mode", FixingMode(self.mode))
        if self.anchor_rule is not None and not isinstance(self.anchor_rule, FixingAnchorRule):
            raise TypeError("anchor_rule must be a FixingAnchorRule")
        _exact_bool(self.allow_preliminary, "allow_preliminary")
        _exact_bool(self.prefer_corrected, "prefer_corrected")
        missing = MissingFixingPolicy(self.missing_policy)
        disruption = DisruptionPolicy(self.disruption_policy)
        object.__setattr__(self, "missing_policy", missing)
        object.__setattr__(self, "disruption_policy", disruption)
        if self.max_disruption_days is not None:
            _exact_int(self.max_disruption_days, "max_disruption_days", allow_negative=False)
        if self.substitution_rule is not None:
            if not isinstance(self.substitution_rule, BenchmarkSubstitutionRule):
                raise TypeError("substitution_rule must be a BenchmarkSubstitutionRule")
            if self.substitution_rule.primary_benchmark_id != bm:
                raise ValueError(
                    f"substitution_rule primary benchmark {self.substitution_rule.primary_benchmark_id!r} "
                    f"does not match convention benchmark_id {bm!r}"
                )
        if missing is MissingFixingPolicy.SUBSTITUTE_BENCHMARK and self.substitution_rule is None:
            raise ValueError(
                "missing_policy='substitute_benchmark' requires a BenchmarkSubstitutionRule"
            )
        if disruption is DisruptionPolicy.FALLBACK_BENCHMARK and self.substitution_rule is None:
            raise ValueError(
                "disruption_policy='fallback_benchmark' requires a BenchmarkSubstitutionRule"
            )
        if self.min_required_fixings is not None:
            min_req = _exact_int(self.min_required_fixings, "min_required_fixings", allow_negative=False)
            if min_req == 0:
                raise ValueError("min_required_fixings must be at least 1")
        object.__setattr__(self, "calendar_id", _opt_text(self.calendar_id, "calendar_id"))
        object.__setattr__(self, "currency", _opt_text(self.currency, "currency"))
        object.__setattr__(self, "price_unit", _opt_text(self.price_unit, "price_unit"))
        object.__setattr__(self, "parameters", _freeze(self.parameters))


@dataclass(frozen=True, slots=True)
class ResolvedFixing:
    """Resolved settlement interpretation for a single expected fixing date."""

    fixing_date: date
    price: Decimal
    benchmark_id: str
    status: FixingStatus
    is_provisional: bool = False
    is_corrected: bool = False
    is_substituted: bool = False
    is_carried_forward: bool = False
    is_postponed: bool = False
    source_fixing_date: date | None = None
    publication_date: date | None = None
    published_at: datetime | None = None
    revision: int = 0

    def __post_init__(self) -> None:
        _exact_date(self.fixing_date, "fixing_date")
        object.__setattr__(self, "price", _decimal(self.price, "price"))
        object.__setattr__(self, "benchmark_id", _text(self.benchmark_id, "benchmark_id"))
        object.__setattr__(self, "status", FixingStatus(self.status))
        _exact_bool(self.is_provisional, "is_provisional")
        _exact_bool(self.is_corrected, "is_corrected")
        _exact_bool(self.is_substituted, "is_substituted")
        _exact_bool(self.is_carried_forward, "is_carried_forward")
        _exact_bool(self.is_postponed, "is_postponed")
        if self.source_fixing_date is not None:
            _exact_date(self.source_fixing_date, "source_fixing_date")
        if self.publication_date is not None:
            _exact_date(self.publication_date, "publication_date")
        if self.published_at is not None:
            object.__setattr__(self, "published_at", UTCTimestamp(self.published_at).value)
        _exact_int(self.revision, "revision", allow_negative=False)


@dataclass(frozen=True, slots=True)
class FixingResolution:
    """Complete settlement interpretation of expected fixing dates at an optional ``as_of``."""

    benchmark_id: str
    mode: FixingMode
    expected_dates: tuple[date, ...]
    resolved_fixings: tuple[ResolvedFixing, ...]
    missing_dates: tuple[date, ...] = ()
    disrupted_dates: tuple[date, ...] = ()
    is_provisional: bool = False
    is_complete: bool = True
    has_corrections: bool = False
    used_substitution: bool = False
    as_of: datetime | None = None
    anchor_type: FixingAnchorType | None = None
    anchor_date: date | None = None
    window: SettlementPeriod | None = None
    metadata: Mapping[str, object] = field(default_factory=dict)

    def __post_init__(self) -> None:
        object.__setattr__(self, "benchmark_id", _text(self.benchmark_id, "benchmark_id"))
        object.__setattr__(self, "mode", FixingMode(self.mode))
        object.__setattr__(
            self, "expected_dates", tuple(_exact_date(d, "expected_dates") for d in self.expected_dates)
        )
        res_tuple = tuple(self.resolved_fixings)
        if not all(isinstance(item, ResolvedFixing) for item in res_tuple):
            raise TypeError("resolved_fixings must contain ResolvedFixing instances")
        object.__setattr__(self, "resolved_fixings", res_tuple)
        object.__setattr__(
            self, "missing_dates", tuple(_exact_date(d, "missing_dates") for d in self.missing_dates)
        )
        object.__setattr__(
            self,
            "disrupted_dates",
            tuple(_exact_date(d, "disrupted_dates") for d in self.disrupted_dates),
        )
        _exact_bool(self.is_provisional, "is_provisional")
        _exact_bool(self.is_complete, "is_complete")
        _exact_bool(self.has_corrections, "has_corrections")
        _exact_bool(self.used_substitution, "used_substitution")
        if self.as_of is not None:
            object.__setattr__(self, "as_of", UTCTimestamp(self.as_of).value)
        if self.anchor_type is not None:
            object.__setattr__(self, "anchor_type", FixingAnchorType(self.anchor_type))
        if self.anchor_date is not None:
            _exact_date(self.anchor_date, "anchor_date")
        if self.window is not None and not isinstance(self.window, SettlementPeriod):
            raise TypeError("window must be a SettlementPeriod")
        object.__setattr__(self, "metadata", _freeze(self.metadata))

    def to_price_observations(self) -> tuple[PriceObservation, ...]:
        """Project resolved fixings to :class:`PriceObservation` records for cash settlement."""
        return tuple(
            PriceObservation(
                price=item.price,
                observation_date=item.fixing_date,
                source=item.benchmark_id,
                eligible=True,
            )
            for item in self.resolved_fixings
        )

    def to_averaging_observations(self) -> tuple[AveragingObservation, ...]:
        """Project resolved fixings to :class:`AveragingObservation` records for averaging."""
        return tuple(
            AveragingObservation(
                price=item.price,
                observation_date=item.fixing_date,
                source=item.benchmark_id,
                eligible=True,
            )
            for item in self.resolved_fixings
        )


def is_observation_eligible_at(
    observation: FixingObservation,
    *,
    as_of: datetime | None = None,
    allow_preliminary: bool = False,
) -> bool:
    """Return whether ``observation`` is eligible at point-in-time ``as_of`` without look-ahead."""
    if not isinstance(observation, FixingObservation):
        raise TypeError("observation must be a FixingObservation")
    _exact_bool(allow_preliminary, "allow_preliminary")
    if observation.disrupted:
        return False
    if observation.status is FixingStatus.PRELIMINARY and not allow_preliminary:
        return False
    if as_of is not None:
        cutoff = UTCTimestamp(as_of).value
        if observation.published_at is not None:
            if observation.published_at > cutoff:
                return False
        elif observation.publication_date is not None:
            if observation.publication_date > cutoff.date():
                return False
    return True


def _rank_key(obs: FixingObservation, *, prefer_corrected: bool) -> tuple[int, int, int, datetime]:
    if prefer_corrected:
        status_rank = {
            FixingStatus.PRELIMINARY: 1,
            FixingStatus.FINAL: 2,
            FixingStatus.CORRECTED: 3,
        }
    else:
        status_rank = {
            FixingStatus.PRELIMINARY: 1,
            FixingStatus.CORRECTED: 2,
            FixingStatus.FINAL: 3,
        }
    has_ts = 1 if obs.published_at is not None else 0
    ts = obs.published_at if obs.published_at is not None else datetime(1, 1, 1, tzinfo=UTC)
    return (status_rank[cast(FixingStatus, obs.status)], obs.revision, has_ts, ts)


def _pick_best(
    candidates: list[FixingObservation],
    *,
    prefer_corrected: bool,
) -> FixingObservation:
    return max(candidates, key=lambda obs: _rank_key(obs, prefer_corrected=prefer_corrected))


def _resolve_from_substitution(
    convention: FixingConvention,
    target_date: date,
    observations: tuple[FixingObservation, ...],
    *,
    as_of: datetime | None,
) -> ResolvedFixing | None:
    sub_rule = convention.substitution_rule
    if sub_rule is None:
        return None
    for sub_id in sub_rule.substitute_benchmark_ids:
        candidates = [
            obs
            for obs in observations
            if obs.benchmark_id == sub_id
            and obs.fixing_date == target_date
            and obs.replacement_for_date is None
            and is_observation_eligible_at(
                obs, as_of=as_of, allow_preliminary=convention.allow_preliminary
            )
        ]
        if candidates:
            chosen = _pick_best(candidates, prefer_corrected=convention.prefer_corrected)
            return ResolvedFixing(
                fixing_date=target_date,
                price=sub_rule.adjust_price(chosen.price),
                benchmark_id=chosen.benchmark_id,
                status=cast(FixingStatus, chosen.status),
                is_provisional=chosen.status is FixingStatus.PRELIMINARY,
                is_corrected=chosen.status is FixingStatus.CORRECTED,
                is_substituted=True,
                publication_date=chosen.publication_date,
                published_at=chosen.published_at,
                revision=chosen.revision,
            )
    return None


def resolve_fixings(
    convention: FixingConvention,
    *,
    expected_dates: Iterable[date],
    observations: Iterable[FixingObservation],
    as_of: datetime | None = None,
    disrupted_dates: Iterable[date] = (),
    anchor_date: date | None = None,
    window: SettlementPeriod | None = None,
) -> FixingResolution:
    """Interpret benchmark observations for calendar-determined expected fixing dates."""
    if not isinstance(convention, FixingConvention):
        raise TypeError("convention must be a FixingConvention")
    as_of_utc = UTCTimestamp(as_of).value if as_of is not None else None
    if anchor_date is not None:
        _exact_date(anchor_date, "anchor_date")
    if window is not None and not isinstance(window, SettlementPeriod):
        raise TypeError("window must be a SettlementPeriod")

    raw_dates = [_exact_date(d, "expected_dates") for d in expected_dates]
    if not raw_dates:
        raise ValueError("expected_dates must contain at least one fixing date")
    if len(set(raw_dates)) != len(raw_dates):
        raise ValueError("expected_dates cannot contain duplicate dates")
    ordered_dates = tuple(sorted(raw_dates))

    if convention.mode is FixingMode.SINGLE_FIXING and len(ordered_dates) != 1:
        raise ValueError(
            f"single_fixing mode requires exactly 1 expected date, got {len(ordered_dates)}"
        )
    if convention.mode is FixingMode.SCHEDULED_WINDOW and window is not None:
        outside = [d for d in ordered_dates if not window.contains(d)]
        if outside:
            raise ValueError(
                f"Expected fixing date {outside[0].isoformat()} falls outside scheduled window"
            )

    obs_tuple = tuple(observations)
    if not all(isinstance(obs, FixingObservation) for obs in obs_tuple):
        raise TypeError("observations must contain FixingObservation instances")

    disrupted_set = {_exact_date(d, "disrupted_dates") for d in disrupted_dates}
    for obs in obs_tuple:
        if obs.benchmark_id == convention.benchmark_id and obs.disrupted:
            if as_of_utc is None or obs.published_at is None or obs.published_at <= as_of_utc:
                disrupted_set.add(obs.fixing_date)

    resolved: list[ResolvedFixing] = []
    missing_list: list[date] = []
    disrupted_list: list[date] = []
    is_complete = True
    is_provisional = False

    for target_date in ordered_dates:
        if target_date in disrupted_set:
            disrupted_list.append(target_date)
            policy = cast(DisruptionPolicy, convention.disruption_policy)
            if policy is DisruptionPolicy.ERROR:
                raise ValueError(
                    f"Fixing date {target_date.isoformat()} for {convention.benchmark_id!r} is disrupted"
                )
            if policy is DisruptionPolicy.OMIT:
                missing_list.append(target_date)
                continue
            if policy is DisruptionPolicy.POSTPONE:
                repl_candidates = [
                    obs
                    for obs in obs_tuple
                    if obs.benchmark_id == convention.benchmark_id
                    and obs.replacement_for_date == target_date
                    and is_observation_eligible_at(
                        obs, as_of=as_of_utc, allow_preliminary=convention.allow_preliminary
                    )
                    and (
                        convention.max_disruption_days is None
                        or (obs.fixing_date - target_date).days <= convention.max_disruption_days
                    )
                ]
                if not repl_candidates:
                    raise ValueError(
                        f"No eligible postponed fixing found for disrupted date {target_date.isoformat()}"
                    )
                chosen = _pick_best(repl_candidates, prefer_corrected=convention.prefer_corrected)
                rf = ResolvedFixing(
                    fixing_date=target_date,
                    price=chosen.price,
                    benchmark_id=chosen.benchmark_id,
                    status=cast(FixingStatus, chosen.status),
                    is_provisional=chosen.status is FixingStatus.PRELIMINARY,
                    is_corrected=chosen.status is FixingStatus.CORRECTED,
                    is_postponed=True,
                    source_fixing_date=chosen.fixing_date,
                    publication_date=chosen.publication_date,
                    published_at=chosen.published_at,
                    revision=chosen.revision,
                )
                resolved.append(rf)
                if rf.is_provisional:
                    is_provisional = True
                continue
            if policy is DisruptionPolicy.FALLBACK_BENCHMARK:
                sub_rf = _resolve_from_substitution(
                    convention, target_date, obs_tuple, as_of=as_of_utc
                )
                if sub_rf is None:
                    raise ValueError(
                        f"No substitute benchmark fixing available for disrupted date "
                        f"{target_date.isoformat()}"
                    )
                resolved.append(sub_rf)
                if sub_rf.is_provisional:
                    is_provisional = True
                continue
            if policy is DisruptionPolicy.PROVISIONAL:
                prov_candidates = [
                    obs
                    for obs in obs_tuple
                    if obs.benchmark_id == convention.benchmark_id
                    and obs.fixing_date == target_date
                    and obs.replacement_for_date is None
                    and is_observation_eligible_at(obs, as_of=as_of_utc, allow_preliminary=True)
                ]
                if not prov_candidates:
                    raise ValueError(
                        f"No provisional fixing available for disrupted date {target_date.isoformat()}"
                    )
                chosen = _pick_best(prov_candidates, prefer_corrected=convention.prefer_corrected)
                resolved.append(
                    ResolvedFixing(
                        fixing_date=target_date,
                        price=chosen.price,
                        benchmark_id=chosen.benchmark_id,
                        status=cast(FixingStatus, chosen.status),
                        is_provisional=True,
                        is_corrected=chosen.status is FixingStatus.CORRECTED,
                        publication_date=chosen.publication_date,
                        published_at=chosen.published_at,
                        revision=chosen.revision,
                    )
                )
                is_provisional = True
                continue

        primary_candidates = [
            obs
            for obs in obs_tuple
            if obs.benchmark_id == convention.benchmark_id
            and obs.fixing_date == target_date
            and obs.replacement_for_date is None
            and is_observation_eligible_at(
                obs, as_of=as_of_utc, allow_preliminary=convention.allow_preliminary
            )
        ]
        if primary_candidates:
            chosen = _pick_best(primary_candidates, prefer_corrected=convention.prefer_corrected)
            rf = ResolvedFixing(
                fixing_date=target_date,
                price=chosen.price,
                benchmark_id=chosen.benchmark_id,
                status=cast(FixingStatus, chosen.status),
                is_provisional=chosen.status is FixingStatus.PRELIMINARY,
                is_corrected=chosen.status is FixingStatus.CORRECTED,
                publication_date=chosen.publication_date,
                published_at=chosen.published_at,
                revision=chosen.revision,
            )
            resolved.append(rf)
            if rf.is_provisional:
                is_provisional = True
            continue

        # Primary observation missing for target_date
        miss_policy = cast(MissingFixingPolicy, convention.missing_policy)
        if miss_policy is MissingFixingPolicy.ERROR:
            raise ValueError(
                f"Missing eligible fixing for {convention.benchmark_id!r} on {target_date.isoformat()}"
            )
        if miss_policy is MissingFixingPolicy.SKIP:
            missing_list.append(target_date)
            continue
        if miss_policy is MissingFixingPolicy.DEFER:
            missing_list.append(target_date)
            is_complete = False
            is_provisional = True
            continue
        if miss_policy is MissingFixingPolicy.CARRY_FORWARD:
            prior_candidates = [
                obs
                for obs in obs_tuple
                if obs.benchmark_id == convention.benchmark_id
                and obs.fixing_date < target_date
                and obs.replacement_for_date is None
                and is_observation_eligible_at(
                    obs, as_of=as_of_utc, allow_preliminary=convention.allow_preliminary
                )
            ]
            if not prior_candidates:
                raise ValueError(
                    f"No prior eligible fixing available to carry forward for {target_date.isoformat()}"
                )
            latest_date = max(obs.fixing_date for obs in prior_candidates)
            chosen = _pick_best(
                [obs for obs in prior_candidates if obs.fixing_date == latest_date],
                prefer_corrected=convention.prefer_corrected,
            )
            rf = ResolvedFixing(
                fixing_date=target_date,
                price=chosen.price,
                benchmark_id=chosen.benchmark_id,
                status=cast(FixingStatus, chosen.status),
                is_provisional=chosen.status is FixingStatus.PRELIMINARY,
                is_corrected=chosen.status is FixingStatus.CORRECTED,
                is_carried_forward=True,
                source_fixing_date=chosen.fixing_date,
                publication_date=chosen.publication_date,
                published_at=chosen.published_at,
                revision=chosen.revision,
            )
            resolved.append(rf)
            if rf.is_provisional:
                is_provisional = True
            continue
        if miss_policy is MissingFixingPolicy.SUBSTITUTE_BENCHMARK:
            sub_rf = _resolve_from_substitution(
                convention, target_date, obs_tuple, as_of=as_of_utc
            )
            if sub_rf is None:
                raise ValueError(
                    f"No substitute benchmark fixing available for missing date {target_date.isoformat()}"
                )
            resolved.append(sub_rf)
            if sub_rf.is_provisional:
                is_provisional = True

    if convention.missing_policy is not MissingFixingPolicy.DEFER:
        if not resolved:
            raise ValueError(
                f"No eligible fixings resolved for benchmark {convention.benchmark_id!r}"
            )
        if (
            convention.min_required_fixings is not None
            and len(resolved) < convention.min_required_fixings
        ):
            raise ValueError(
                f"Resolved {len(resolved)} fixings, fewer than min_required_fixings="
                f"{convention.min_required_fixings}"
            )

    anchor_type = (
        cast(FixingAnchorType, convention.anchor_rule.anchor_type)
        if convention.anchor_rule is not None
        else None
    )

    return FixingResolution(
        benchmark_id=convention.benchmark_id,
        mode=cast(FixingMode, convention.mode),
        expected_dates=ordered_dates,
        resolved_fixings=tuple(resolved),
        missing_dates=tuple(missing_list),
        disrupted_dates=tuple(disrupted_list),
        is_provisional=is_provisional,
        is_complete=is_complete,
        has_corrections=any(item.is_corrected for item in resolved),
        used_substitution=any(item.is_substituted for item in resolved),
        as_of=as_of_utc,
        anchor_type=anchor_type,
        anchor_date=anchor_date,
        window=window,
        metadata={
            "missing_policy": cast(MissingFixingPolicy, convention.missing_policy).value,
            "disruption_policy": cast(DisruptionPolicy, convention.disruption_policy).value,
            "resolved_count": len(resolved),
            "expected_count": len(ordered_dates),
        },
    )
