"""Cargo anchors and external elections never collapse into delivery-month assumptions."""

from dataclasses import dataclass, replace
from datetime import date

from ..lifecycle.types import EventReference, ExternalEventRecord, instant
from ..tenors import CalendarYear, offset_tenor
from ..types import UTCTimestamp, YearMonth, YearQuarter
from .enums import PeriodPurpose, PeriodType, WeightingMethod
from .exceptions import *
from .registry import visible
from .resolution import _profile, resolve_pricing_period
from .types import provenance, record_metadata, text


@dataclass(frozen=True, slots=True)
class QuotationalPeriodSpec:
    specification_id: str
    commodity_id: str
    benchmark_id: str
    anchor_event: EventReference
    period_offset: int = 0
    period_frequency: PeriodType = PeriodType.MONTHLY
    pricing_calendar_id: str | None = None
    weighting_method: WeightingMethod = WeightingMethod.FIXING_COUNT
    election_policy: str | None = None
    provisional_period_id: str | None = None
    alternative_offsets: tuple[int, ...] = ()
    version: str = "1"
    effective_from: date = date.min
    effective_to: date | None = None
    published_at: UTCTimestamp | None = None
    recorded_at: UTCTimestamp | None = None
    provenance: tuple[object, ...] = ()

    def __post_init__(self):
        for name in ("specification_id", "commodity_id", "benchmark_id"):
            text(getattr(self, name))
        record_metadata(self)
        if not isinstance(self.anchor_event, EventReference):
            raise TypeError(
                "Quotational anchors use the existing lifecycle EventReference."
            )
        object.__setattr__(
            self, "period_frequency", PeriodType.from_wire(self.period_frequency)
        )
        object.__setattr__(
            self, "weighting_method", WeightingMethod.from_wire(self.weighting_method)
        )
        object.__setattr__(self, "alternative_offsets", tuple(self.alternative_offsets))
        if type(self.period_offset) is not int or any(
            type(n) is not int for n in self.alternative_offsets
        ):
            raise InvalidQuotationalPeriodError("Quotational offsets must be integral.")


@dataclass(frozen=True, slots=True)
class PeriodElection:
    election_id: str
    specification_id: str
    selected_period_id: str
    published_at: UTCTimestamp
    recorded_at: UTCTimestamp
    provenance: tuple[object, ...] = ()

    def __post_init__(self):
        for name in ("election_id", "specification_id", "selected_period_id"):
            text(getattr(self, name))
        for name in ("published_at", "recorded_at"):
            object.__setattr__(self, name, instant(getattr(self, name)))
        object.__setattr__(self, "provenance", provenance(self.provenance))


def get_quotational_period_candidates(
    specification, *, context, profile=None, registry=None
):
    if not visible(specification, context.as_of):
        raise HistoricalPeriodCoverageError(
            "Quotational specification was unavailable at this decision."
        )
    if context.commodity_id not in (
        None,
        specification.commodity_id,
    ) or context.benchmark_id not in (None, specification.benchmark_id):
        raise IncompatiblePeriodError(
            "Quotational commodity/benchmark identity conflicts with its context."
        )
    reference = specification.anchor_event
    key = (
        reference.external_key
        or f"{reference.contract_id or 'current'}:{reference.event_type.value}:{reference.occurrence_index}"
    )
    record = context.events.get(key)
    if not isinstance(record, ExternalEventRecord) or not visible(
        record, context.as_of
    ):
        raise MissingQuotationalAnchorError(
            "Required cargo/contract anchor is not available at the decision."
        )
    if context.strict:
        from ..lifecycle.event_graphs import _verified_sources

        if not _verified_sources(
            specification.provenance, context.as_of
        ) or not _verified_sources(record.provenance, context.as_of):
            raise HistoricalPeriodCoverageError(
                "Strict quotational resolution requires verified contractual terms and anchor provenance."
            )
    if record.status.value not in (
        "confirmed",
        "calculated",
        "overridden",
        "projected",
        "provisional",
    ):
        raise MissingQuotationalAnchorError("Cargo anchor is unavailable or withdrawn.")
    projected = record.status.value in ("projected", "provisional")
    if projected and not context.allow_projected:
        raise HistoricalPeriodCoverageError(
            "Projected cargo anchors require explicit permission."
        )
    selected = _profile(
        profile,
        context,
        registry,
        record.value if type(record.value) is date else record.value.value.date(),
    )
    label = (
        record.value
        if type(record.value) is date
        else record.value.to_local(selected.timezone).naive.date()
    )
    if (
        label < specification.effective_from
        or specification.effective_to is not None
        and label >= specification.effective_to
    ):
        raise InvalidQuotationalPeriodError(
            "Quotational specification is outside its effective period."
        )
    if specification.period_frequency == PeriodType.MONTHLY:
        anchor = YearMonth(label.year, label.month)
    elif specification.period_frequency == PeriodType.QUARTERLY:
        anchor = YearQuarter(label.year, (label.month - 1) // 3 + 1)
    elif specification.period_frequency == PeriodType.ANNUAL:
        anchor = CalendarYear(label.year)
    else:
        raise InvalidQuotationalPeriodError(
            "Use explicit period candidates for irregular quotational windows."
        )
    bound = replace(
        context,
        commodity_id=specification.commodity_id,
        benchmark_id=specification.benchmark_id,
        pricing_calendar_id=specification.pricing_calendar_id
        or context.pricing_calendar_id,
    )
    offsets = specification.alternative_offsets or (specification.period_offset,)
    candidates = []
    for offset in offsets:
        period = resolve_pricing_period(
            offset_tenor(anchor, offset),
            context=bound,
            profile=selected,
            purpose=PeriodPurpose.QUOTATIONAL,
            registry=registry,
        )
        candidates.append(
            replace(
                period,
                is_projected=period.is_projected or projected,
                provenance=period.provenance
                + specification.provenance
                + record.provenance,
                trace=period.trace
                + (
                    (
                        "quotational_anchor",
                        specification.specification_id,
                        key,
                        record.value,
                        offset,
                    ),
                ),
            )
        )
    return tuple(candidates)


def apply_quotational_period_election(
    candidates, election, *, as_of, specification_id=None
):
    if not isinstance(election, PeriodElection):
        raise UnresolvedPeriodElectionError(
            "Optional pricing windows require an explicit external election record."
        )
    cutoff = instant(as_of)
    if max(election.published_at, election.recorded_at) > cutoff:
        raise UnresolvedPeriodElectionError(
            "Election was not available at the decision."
        )
    if specification_id is not None and election.specification_id != specification_id:
        raise UnresolvedPeriodElectionError(
            "Election belongs to another contractual specification."
        )
    matching = [p for p in candidates if p.period_id == election.selected_period_id]
    if len(matching) != 1:
        raise UnresolvedPeriodElectionError(
            "Elected pricing period is not a unique authorised candidate."
        )
    period = matching[0]
    return replace(
        period,
        provenance=period.provenance + election.provenance,
        trace=period.trace
        + (
            (
                "external_period_election",
                election.election_id,
                election.published_at,
                election.recorded_at,
            ),
        ),
    )


def resolve_quotational_period(specification, *, context, election=None, **options):
    candidates = get_quotational_period_candidates(
        specification, context=context, **options
    )
    if len(candidates) == 1 and not specification.alternative_offsets:
        return candidates[0]
    return apply_quotational_period_election(
        candidates,
        election,
        as_of=context.as_of,
        specification_id=specification.specification_id,
    )


def validate_quotational_period(period):
    if period.purpose != PeriodPurpose.QUOTATIONAL:
        raise InvalidQuotationalPeriodError("Expected a quotational-purpose period.")
    return True
