"""Market disruption and fallbacks: turning published fixing records into the fixings a period uses.

==============================  =========================================================================
Price not published             apply the agreed fallback sequence, or stay unresolved
Price published late            resolve when received, with publication and receipt times recorded
Price corrected                 use the correction if published inside the agreed correction window
Benchmark method changed        record the change; continue unless the terms say otherwise
Benchmark ended                 apply the agreed replacement and its adjustment spread
Too many disrupted days         refer the period to the calculation agent
==============================  =========================================================================

Every resolved day records which fallback step produced it and who decided
it, so a disputed fixing can be traced. Only records received by the
``as_of`` cutoff are used; nothing is assumed about prices not yet received.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from decimal import Decimal
from enum import StrEnum
from types import MappingProxyType

from ..exceptions import InvalidSwapPriceRuleError

__all__ = [
    "BenchmarkCessation",
    "DisruptionReport",
    "FallbackStep",
    "FallbackTerms",
    "FixingDecision",
    "MethodChange",
    "PublishedFixing",
    "resolve_fixings",
]


def _exact(value, name: str) -> Decimal:
    if isinstance(value, (bool, float)):
        raise InvalidSwapPriceRuleError(f"{name} must be exact (Decimal, int or str), not {type(value).__name__}")
    result = value if isinstance(value, Decimal) else Decimal(str(value))
    if not result.is_finite():
        raise InvalidSwapPriceRuleError(f"{name} must be finite")
    return result


def _aware(value: datetime, name: str) -> datetime:
    if not isinstance(value, datetime) or value.tzinfo is None:
        raise InvalidSwapPriceRuleError(f"{name} is a timezone-aware datetime")
    return value


class FallbackStep(StrEnum):
    """How a fixing was obtained, in the order a fallback sequence may try them."""

    PUBLISHED = "published"
    LATE_PUBLICATION = "late_publication"  # published after its fixing day, used when received
    CORRECTED = "corrected"  # a correction published inside the correction window
    REPLACEMENT_BENCHMARK = "replacement_benchmark"  # the benchmark ceased; its agreed replacement
    POSTPONEMENT = "postponement"  # the next publication within the postponement limit
    ALTERNATE_BENCHMARK = "alternate_benchmark"
    DEALER_POLL = "dealer_poll"
    CALCULATION_AGENT = "calculation_agent"
    UNRESOLVED = "unresolved"


_FALLBACKS = (FallbackStep.POSTPONEMENT, FallbackStep.ALTERNATE_BENCHMARK, FallbackStep.DEALER_POLL,
              FallbackStep.CALCULATION_AGENT)


@dataclass(frozen=True, slots=True, kw_only=True)
class PublishedFixing:
    """One fixing as published: when it was published and when it was received.

    A correction has a higher ``version`` than the record it corrects.
    """

    benchmark_id: str
    day: date
    value: Decimal
    published_at: datetime
    received_at: datetime
    version: int = 1
    source: str = ""

    def __post_init__(self):
        object.__setattr__(self, "value", _exact(self.value, "value"))
        _aware(self.published_at, "published_at")
        _aware(self.received_at, "received_at")
        if self.received_at < self.published_at:
            raise InvalidSwapPriceRuleError("A fixing is received after it is published")
        if isinstance(self.version, bool) or not isinstance(self.version, int) or self.version < 1:
            raise InvalidSwapPriceRuleError("version is an int >= 1")


@dataclass(frozen=True, slots=True, kw_only=True)
class BenchmarkCessation:
    """A benchmark ends on ``effective``; from then on ``replacement`` plus ``spread`` applies."""

    benchmark_id: str
    effective: date
    replacement_id: str | None
    spread: Decimal = Decimal(0)
    source: str = ""

    def __post_init__(self):
        object.__setattr__(self, "spread", _exact(self.spread, "spread"))
        if self.replacement_id == self.benchmark_id:
            raise InvalidSwapPriceRuleError("A benchmark is not its own replacement")


@dataclass(frozen=True, slots=True, kw_only=True)
class MethodChange:
    """A change in a benchmark's methodology. Recorded; pricing continues unless ``continues`` is False."""

    benchmark_id: str
    effective: date
    description: str
    continues: bool = True


@dataclass(frozen=True, slots=True, kw_only=True)
class FallbackTerms:
    """The agreed fallback sequence and limits.

    ``sequence`` is tried in order for a day with no usable publication.
    ``correction_window_days`` counts calendar days after the original
    publication. ``max_disrupted_days`` refers the period to the calculation
    agent when more days than this needed a fallback.
    """

    sequence: tuple[FallbackStep, ...] = ()
    correction_window_days: int | None = None
    postponement_days: int = 0
    alternates: Mapping[str, tuple[str, Decimal]] = field(default_factory=dict)  # benchmark -> (alternate, spread)
    dealers_required: int = 3
    max_disrupted_days: int | None = None
    calculation_agent: str = "calculation_agent"

    def __post_init__(self):
        object.__setattr__(self, "sequence", tuple(FallbackStep(s) for s in self.sequence))
        if any(s not in _FALLBACKS for s in self.sequence):
            raise InvalidSwapPriceRuleError(f"A fallback sequence uses {[s.value for s in _FALLBACKS]}")
        if len(set(self.sequence)) != len(self.sequence):
            raise InvalidSwapPriceRuleError("A fallback step appears twice")
        for name, minimum in (("correction_window_days", 0), ("postponement_days", 0), ("dealers_required", 1),
                              ("max_disrupted_days", 0)):
            value = getattr(self, name)
            if value is not None and (isinstance(value, bool) or not isinstance(value, int) or value < minimum):
                raise InvalidSwapPriceRuleError(f"{name} must be an int >= {minimum}")
        alternates = {str(k): (str(v[0]), _exact(v[1], "alternate spread")) for k, v in self.alternates.items()}
        object.__setattr__(self, "alternates", MappingProxyType(alternates))
        if FallbackStep.POSTPONEMENT in self.sequence and not self.postponement_days:
            raise InvalidSwapPriceRuleError("Postponement states how many days it may wait (postponement_days)")


@dataclass(frozen=True, slots=True, kw_only=True)
class FixingDecision:
    """How one fixing day was resolved, and on whose authority."""

    benchmark_id: str
    day: date
    value: Decimal | None
    step: FallbackStep
    decided_by: str
    published_at: datetime | None = None
    received_at: datetime | None = None
    version: int | None = None
    notes: tuple[str, ...] = ()

    @property
    def disrupted(self) -> bool:
        """True when the day needed more than the scheduled publication (a late publication is not disrupted)."""
        return self.step not in (FallbackStep.PUBLISHED, FallbackStep.LATE_PUBLICATION, FallbackStep.CORRECTED)


@dataclass(frozen=True, slots=True, kw_only=True)
class DisruptionReport:
    """Every fixing day's decision, the fixings to use, and whether the period needs the calculation agent."""

    benchmark_id: str
    decisions: tuple[FixingDecision, ...]
    method_changes: tuple[MethodChange, ...] = ()
    referred_to_agent: bool = False

    @property
    def fixings(self) -> Mapping[date, Decimal]:
        """The resolved fixings, for ``LegInputs.fixings[benchmark_id]``."""
        return MappingProxyType({d.day: d.value for d in self.decisions if d.value is not None})

    @property
    def unresolved(self) -> tuple[date, ...]:
        return tuple(d.day for d in self.decisions if d.value is None)

    @property
    def disrupted_days(self) -> tuple[date, ...]:
        return tuple(d.day for d in self.decisions if d.disrupted)

    @property
    def final(self) -> bool:
        """True when every day is resolved and nothing waits for the calculation agent."""
        return not self.unresolved and not self.referred_to_agent


def _received(records: Iterable[PublishedFixing], as_of: datetime) -> dict[tuple[str, date], list[PublishedFixing]]:
    out: dict[tuple[str, date], list[PublishedFixing]] = {}
    for r in records:
        if not isinstance(r, PublishedFixing):
            raise InvalidSwapPriceRuleError("Pass PublishedFixing records")
        if r.received_at <= as_of:
            out.setdefault((r.benchmark_id, r.day), []).append(r)
    for versions in out.values():
        versions.sort(key=lambda r: (r.version, r.published_at))
        if len({r.version for r in versions}) != len(versions):
            raise InvalidSwapPriceRuleError(f"Two records of {versions[0].benchmark_id} on {versions[0].day} share "
                                            "one version")
    return out


def _published(benchmark_id: str, day: date, received, terms: FallbackTerms, publisher: str,
               ) -> FixingDecision | None:
    versions = received.get((benchmark_id, day))
    if not versions:
        return None
    original, notes = versions[0], []
    chosen = original
    window = terms.correction_window_days
    for correction in versions[1:]:
        if window is not None and correction.published_at > original.published_at + timedelta(days=window):
            notes.append(f"version {correction.version} published {correction.published_at.isoformat()} is outside "
                         f"the {window}-day correction window; ignored")
            continue
        if window is None:
            notes.append(f"version {correction.version} ignored: the terms allow no corrections")
            continue
        chosen = correction
    if chosen is not original:
        step = FallbackStep.CORRECTED
    elif original.published_at.date() > day:
        step = FallbackStep.LATE_PUBLICATION
        notes.append(f"published {original.published_at.isoformat()}, received {original.received_at.isoformat()}")
    else:
        step = FallbackStep.PUBLISHED
    return FixingDecision(benchmark_id=benchmark_id, day=day, value=chosen.value, step=step,
                          decided_by=chosen.source or publisher, published_at=chosen.published_at,
                          received_at=chosen.received_at, version=chosen.version, notes=tuple(notes))


def resolve_fixings(benchmark_id: str, days: Sequence[date], records: Iterable[PublishedFixing],
                    terms: FallbackTerms, *, as_of: datetime, publisher: str = "publisher",
                    cessations: Iterable[BenchmarkCessation] = (), method_changes: Iterable[MethodChange] = (),
                    dealer_quotes: Mapping[date, Sequence[Decimal]] | None = None,
                    agent_determinations: Mapping[date, Decimal] | None = None) -> DisruptionReport:
    """Resolve each fixing day of ``benchmark_id`` from the records received by ``as_of``.

    ``dealer_quotes`` and ``agent_determinations`` are supplied outcomes
    (quotes gathered, values determined); this function never invents them.
    A dealer poll uses the mean of the quotes when at least
    ``terms.dealers_required`` were obtained.
    """
    _aware(as_of, "as_of")
    days = tuple(days)
    if list(days) != sorted(set(days)):
        raise InvalidSwapPriceRuleError("Fixing days are ordered without repeats")
    records = tuple(records)
    received = _received(records, as_of)
    cessation = next((c for c in cessations if c.benchmark_id == benchmark_id), None)
    changes = tuple(sorted((m for m in method_changes if m.benchmark_id == benchmark_id), key=lambda m: m.effective))
    stopped = next((m for m in changes if not m.continues), None)
    quotes = dealer_quotes or {}
    agent = agent_determinations or {}
    by_benchmark: dict[str, list[date]] = {}
    for b, d in received:
        by_benchmark.setdefault(b, []).append(d)
    decisions = []
    for day in days:
        notes: list[str] = []
        if cessation is not None and day >= cessation.effective:
            if cessation.replacement_id is None:
                notes.append(f"{benchmark_id} ceased on {cessation.effective} with no agreed replacement")
            else:
                found = _published(cessation.replacement_id, day, received, terms, publisher)
                if found is not None:
                    decisions.append(FixingDecision(
                        benchmark_id=benchmark_id, day=day, value=found.value + cessation.spread,
                        step=FallbackStep.REPLACEMENT_BENCHMARK, decided_by=found.decided_by,
                        published_at=found.published_at, received_at=found.received_at, version=found.version,
                        notes=((f"{benchmark_id} ceased on {cessation.effective}; {cessation.replacement_id} "
                                f"+ {cessation.spread} ({cessation.source or 'agreed replacement'})"),)))
                    continue
                notes.append(f"replacement {cessation.replacement_id} not published for {day}")
        elif stopped is not None and day >= stopped.effective:
            notes.append(f"method change on {stopped.effective} stops the benchmark: {stopped.description}")
        else:
            found = _published(benchmark_id, day, received, terms, publisher)
            if found is not None:
                decisions.append(found)
                continue
            notes.append(f"no {benchmark_id} fixing for {day} received by {as_of.isoformat()}")
        decision = None
        for step in terms.sequence:
            if step is FallbackStep.POSTPONEMENT:
                later = sorted(d for d in by_benchmark.get(benchmark_id, ())
                               if day < d <= day + timedelta(days=terms.postponement_days))
                if later:
                    found = _published(benchmark_id, later[0], received, terms, publisher)
                    decision = FixingDecision(benchmark_id=benchmark_id, day=day, value=found.value, step=step,
                                              decided_by=found.decided_by, published_at=found.published_at,
                                              received_at=found.received_at, version=found.version,
                                              notes=(*notes, f"postponed to the {later[0]} publication"))
            elif step is FallbackStep.ALTERNATE_BENCHMARK and benchmark_id in terms.alternates:
                alternate, spread = terms.alternates[benchmark_id]
                found = _published(alternate, day, received, terms, publisher)
                if found is not None:
                    decision = FixingDecision(benchmark_id=benchmark_id, day=day, value=found.value + spread, step=step,
                                              decided_by=found.decided_by, published_at=found.published_at,
                                              received_at=found.received_at, version=found.version,
                                              notes=(*notes, f"alternate {alternate} + {spread}"))
            elif step is FallbackStep.DEALER_POLL:
                polled = [_exact(q, "dealer quote") for q in quotes.get(day, ())]
                if len(polled) >= terms.dealers_required:
                    decision = FixingDecision(benchmark_id=benchmark_id, day=day,
                                              value=sum(polled, Decimal(0)) / len(polled), step=step,
                                              decided_by=f"dealer poll ({len(polled)} quotes)",
                                              notes=(*notes, f"quotes {', '.join(str(q) for q in polled)}"))
                elif polled:
                    notes.append(f"dealer poll obtained {len(polled)} of {terms.dealers_required} quotes")
            elif step is FallbackStep.CALCULATION_AGENT and day in agent:
                decision = FixingDecision(benchmark_id=benchmark_id, day=day, value=_exact(agent[day], "determination"),
                                          step=step, decided_by=terms.calculation_agent, notes=tuple(notes))
            if decision is not None:
                break
        decisions.append(decision or FixingDecision(benchmark_id=benchmark_id, day=day, value=None,
                                                    step=FallbackStep.UNRESOLVED, decided_by="", notes=tuple(notes)))
    disrupted = sum(1 for d in decisions if d.disrupted)
    referred = terms.max_disrupted_days is not None and disrupted > terms.max_disrupted_days
    return DisruptionReport(benchmark_id=benchmark_id, decisions=tuple(decisions), method_changes=changes,
                            referred_to_agent=referred)
