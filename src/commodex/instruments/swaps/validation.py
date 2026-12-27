"""Swap validation that tells four kinds of problem apart.

=================== ======================================================
``invalid_terms``   the swap, amendment or record itself is wrong
``missing_data``    something already due has not been supplied
``unresolved``      a future event has not happened yet (a fixing still to
                    be published is normal and never an error)
``conflicting``     two supplied records disagree
=================== ======================================================

Each finding names its section 21.1 category (structure, dates, units,
currency, references, averaging, amendments, netting) and the specific
section 21.2 exception that fits it. ``ValidationReport.raise_for_errors``
raises that exception for the first invalid or conflicting finding. Nothing
here corrects a record.

* :func:`validate_swap` checks the terms: legs in both directions, period
  order, units, currency rules, benchmark availability and common pricing.
  Construction already refuses some of these; checking them again here means
  the report is complete for records built by other means, and gives every
  problem at once instead of the first.
* :func:`validate_amendment` checks that a new version leaves determined and
  paid periods unchanged.
* :func:`validate_netting` checks that every payable group has all its legs
  determined.
* :func:`validate_resolution` sorts what a resolved swap still lacks into
  missing data (due and not supplied) and unresolved (not yet due).
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from datetime import date
from enum import StrEnum
from itertools import pairwise

from .base import SwapInstrument
from .enums import AmountStatus, FeeKind, LegKind, PaymentTiming
from .exceptions import (
    BenchmarkUnavailableError,
    IncompatibleLegUnitsError,
    InvalidElectionError,
    InvalidSwapAmendmentError,
    InvalidSwapContractError,
    InvalidSwapScheduleError,
    MissingCommonPricingRuleError,
    MissingCurrencyRuleError,
    MissingFixingError,
    MissingProductionVolumeError,
    SwapValidationError,
    UnresolvedNettingGroupError,
)

__all__ = [
    "Finding",
    "FindingKind",
    "ValidationCategory",
    "ValidationReport",
    "validate_amendment",
    "validate_elections",
    "validate_netting",
    "validate_resolution",
    "validate_swap",
]


class FindingKind(StrEnum):
    INVALID_TERMS = "invalid_terms"
    MISSING_DATA = "missing_data"
    UNRESOLVED = "unresolved"
    CONFLICTING = "conflicting"
    INFORMATION = "information"  # for the record (a lapsed right, an assumed time zone); never a problem


class ValidationCategory(StrEnum):
    STRUCTURE = "structure"
    DATES = "dates"
    UNITS = "units"
    CURRENCY = "currency"
    REFERENCES = "references"
    AVERAGING = "averaging"
    AMENDMENTS = "amendments"
    NETTING = "netting"
    FIXINGS = "fixings"
    ELECTIONS = "elections"
    QUANTITY = "quantity"


_ERRORS: Mapping[ValidationCategory, type[Exception]] = {
    ValidationCategory.STRUCTURE: InvalidSwapContractError,
    ValidationCategory.DATES: InvalidSwapScheduleError,
    ValidationCategory.UNITS: IncompatibleLegUnitsError,
    ValidationCategory.CURRENCY: MissingCurrencyRuleError,
    ValidationCategory.REFERENCES: BenchmarkUnavailableError,
    ValidationCategory.AVERAGING: MissingCommonPricingRuleError,
    ValidationCategory.AMENDMENTS: InvalidSwapAmendmentError,
    ValidationCategory.NETTING: UnresolvedNettingGroupError,
    ValidationCategory.FIXINGS: MissingFixingError,
    ValidationCategory.ELECTIONS: InvalidElectionError,
    ValidationCategory.QUANTITY: MissingProductionVolumeError,
}


@dataclass(frozen=True, slots=True, kw_only=True)
class Finding:
    category: ValidationCategory
    kind: FindingKind
    subject: str
    message: str
    error: type[Exception] | None = None  # the specific exception for this finding

    @property
    def exception(self) -> type[Exception]:
        return self.error or _ERRORS[self.category]


@dataclass(frozen=True, slots=True)
class ValidationReport:
    findings: tuple[Finding, ...] = ()

    def __add__(self, other: ValidationReport) -> ValidationReport:
        return ValidationReport((*self.findings, *other.findings))

    def of(self, kind: FindingKind | str) -> tuple[Finding, ...]:
        kind = FindingKind(kind)
        return tuple(f for f in self.findings if f.kind is kind)

    def in_category(self, category: ValidationCategory | str) -> tuple[Finding, ...]:
        category = ValidationCategory(category)
        return tuple(f for f in self.findings if f.category is category)

    @property
    def valid(self) -> bool:
        """No invalid terms and no conflicting records; missing data and pending events are allowed."""
        return not self.of(FindingKind.INVALID_TERMS) and not self.of(FindingKind.CONFLICTING)

    @property
    def complete(self) -> bool:
        """Valid, with nothing missing and nothing still to happen; information findings do not count."""
        return not self.problems

    @property
    def problems(self) -> tuple[Finding, ...]:
        """Every finding except the information notes."""
        return tuple(f for f in self.findings if f.kind is not FindingKind.INFORMATION)

    @property
    def notes(self) -> tuple[Finding, ...]:
        """The information findings: what was assumed or what lapsed, kept for the audit trail."""
        return self.of(FindingKind.INFORMATION)

    def raise_for_errors(self) -> None:
        for finding in self.findings:
            if finding.kind in (FindingKind.INVALID_TERMS, FindingKind.CONFLICTING):
                raise finding.exception(f"{finding.subject}: {finding.message}")

    def raise_for_missing(self) -> None:
        """Also raise for data that is due and missing (for a FAIL missing-data policy)."""
        self.raise_for_errors()
        for finding in self.of(FindingKind.MISSING_DATA):
            raise finding.exception(f"{finding.subject}: {finding.message}")


def _f(category, kind, subject, message, error=None) -> Finding:
    return Finding(category=ValidationCategory(category), kind=FindingKind(kind), subject=str(subject),
                   message=message, error=error)


# ------------------------------------------------------------------------------------------------ swap terms


def _structure(swap: SwapInstrument) -> list[Finding]:
    roles = sorted(swap.roles)
    if len(roles) != 2:
        return [_f("structure", "invalid_terms", swap.instrument_id,
                   f"A swap is between two roles; its legs name {len(roles)}")]
    paying = {leg.payer for leg in swap.legs}
    explained = {fee.payer for fee in swap.fees if getattr(fee, "kind", None) is FeeKind.UPFRONT}
    explained |= {x.payer for x in swap.settlement_terms.principal_exchanges}
    findings = []
    for role in roles:
        if role in paying:
            continue
        if role in explained:
            continue  # an upfront payment or principal exchange is that side's consideration
        if swap.settlement_terms.linked_physical:
            continue  # the linked physical delivery is that side's consideration
        findings.append(_f("structure", "invalid_terms", swap.instrument_id,
                           f"No leg is paid by {role}: a swap exchanges payments in both directions unless an "
                           "upfront payment, principal exchange or linked delivery explains the absence"))
    return findings


def _dates(swap: SwapInstrument) -> list[Finding]:
    from ..cashflows.schedules.frequencies import ScheduleFrequency
    from .schedules.periods import SeasonCycle

    in_arrears = swap.settlement_terms.payment_timing is PaymentTiming.IN_ARREARS
    findings = []
    for leg in swap.legs:
        periods = swap.periods(leg.leg_id)
        subject = f"{swap.instrument_id}/{leg.leg_id}"
        if not periods:
            findings.append(_f("dates", "invalid_terms", subject, "The leg has no periods"))
            continue
        frequency = getattr(leg.schedule, "frequency", None)
        explicit = getattr(frequency, "frequency", frequency) == ScheduleFrequency.IRREGULAR
        seasonal = isinstance(frequency, SeasonCycle) or explicit  # gaps on purpose: seasons or listed periods
        for p in periods:
            if p.accrual_end < p.accrual_start:
                findings.append(_f("dates", "invalid_terms", f"{subject}/{p.period_id}", "Ends before it starts"))
            if in_arrears and p.payment_date < p.accrual_start:
                findings.append(_f("dates", "invalid_terms", f"{subject}/{p.period_id}",
                                   "Pays in arrears before its calculation period starts"))
        if periods[0].accrual_start < swap.effective_date or periods[-1].accrual_end > swap.termination_date:
            findings.append(_f("dates", "invalid_terms", subject,
                               "Periods run outside the swap's effective and termination dates"))
        for before, after in pairwise(periods):
            gap = (after.accrual_start - before.accrual_end).days
            if after.accrual_start < before.accrual_start:
                findings.append(_f("dates", "invalid_terms", f"{subject}/{after.period_id}",
                                   f"Out of order: starts before {before.period_id}"))
            elif gap <= 0:
                findings.append(_f("dates", "invalid_terms", f"{subject}/{after.period_id}",
                                   f"Overlaps {before.period_id} by {1 - gap} day(s)"))
            elif gap > 1 and not seasonal:
                findings.append(_f("dates", "invalid_terms", f"{subject}/{after.period_id}",
                                   f"Leaves {gap - 1} day(s) uncovered after {before.period_id}; only a seasonal "
                                   "or explicitly listed schedule leaves gaps on purpose"))
    return findings


def _units(swap: SwapInstrument) -> list[Finding]:
    from .pricing.conversion import price_unit_factor

    findings = []
    for leg in swap.legs:
        try:
            price_unit_factor(leg)
        except SwapValidationError as error:
            findings.append(_f("units", "invalid_terms", f"{swap.instrument_id}/{leg.leg_id}",
                               f"Price unit {leg.price_rule.price_unit} and quantity unit "
                               f"{leg.quantity_rule.unit} do not reconcile: {error}"))
    return findings


def _currency(swap: SwapInstrument) -> list[Finding]:
    settlement = swap.settlement_terms
    findings = []
    for leg in swap.legs:
        if leg.converted and settlement.fx_for(leg.price_rule.price_currency, leg.payment_currency) is None:
            findings.append(_f("currency", "invalid_terms", f"{swap.instrument_id}/{leg.leg_id}",
                               f"Priced in {leg.price_rule.price_currency} and paid in {leg.payment_currency} "
                               "with no conversion rule"))
        target = settlement.settlement_currency
        if target is not None and target != leg.payment_currency \
                and settlement.fx_for(leg.payment_currency, target) is None:
            findings.append(_f("currency", "invalid_terms", f"{swap.instrument_id}/{leg.leg_id}",
                               f"Pays {leg.payment_currency} but the swap settles in {target} with no conversion "
                               "rule"))
    return findings


def _references(swap: SwapInstrument, cessations: Mapping[str, date], fallback_terms: Mapping) -> list[Finding]:
    findings = []
    for leg in swap.legs:
        if leg.kind is LegKind.FIXED:
            continue
        for benchmark in leg.price_rule.benchmarks:
            name = str(benchmark.benchmark_id)
            if name in fallback_terms:
                continue
            ceased = cessations.get(name)
            starts = benchmark.effective_date
            for p in swap.periods(leg.leg_id):
                first = p.fixing_start or p.accrual_start
                last = p.fixing_end or p.accrual_end
                if starts is not None and first < starts:
                    findings.append(_f("references", "invalid_terms", f"{swap.instrument_id}/{leg.leg_id}/"
                                       f"{p.period_id}", f"{name} is effective only from {starts}, after pricing "
                                       f"starts on {first}, and no fallback is stated"))
                    break
                if ceased is not None and last > ceased:
                    findings.append(_f("references", "invalid_terms", f"{swap.instrument_id}/{leg.leg_id}/"
                                       f"{p.period_id}", f"{name} ceases after {ceased}, before pricing ends on "
                                       f"{last}, and no fallback is stated"))
                    break
    return findings


def _averaging(swap: SwapInstrument) -> list[Finding]:
    from .pricing.common_pricing import averaged_benchmarks

    averaged = averaged_benchmarks(swap)
    if len(averaged) > 1 and swap.conventions.common_pricing is None:
        return [_f("averaging", "invalid_terms", swap.instrument_id,
                   f"Averages {', '.join(averaged)} without saying whether common pricing applies")]
    return []


def validate_swap(swap: SwapInstrument, *, cessations: Mapping[str, date] | None = None,
                  fallback_terms: Mapping | None = None, registry=None) -> ValidationReport:
    """Check a swap's terms; every problem is reported, not only the first.

    ``cessations`` maps a benchmark id to its last publication date, as
    supplied by a benchmark administrator feed. ``fallback_terms`` (by
    benchmark id), or fallback terms registered in ``registry``, state what
    replaces a benchmark that is not available.
    """
    if not isinstance(swap, SwapInstrument):
        raise SwapValidationError("validate_swap checks a SwapInstrument")
    fallbacks = dict(fallback_terms or {})
    if registry is not None:
        from .registry import SwapEntryKind

        for entry in registry.list_entries(SwapEntryKind.FALLBACK_TERMS):
            fallbacks.setdefault(str(entry.identifier), entry.value)
    findings = (*_structure(swap), *_dates(swap), *_units(swap), *_currency(swap),
                *_references(swap, dict(cessations or {}), fallbacks), *_averaging(swap))
    return ValidationReport(tuple(findings))


# ------------------------------------------------------------------------------------------------ amendments


def validate_amendment(old: SwapInstrument, new: SwapInstrument, statuses: Iterable) -> ValidationReport:
    """Every determined, paid or corrected period of ``old`` must reappear unchanged in ``new``.

    ``statuses`` are the period statuses at the amendment's effective time
    (from :mod:`.settlement.determination`). A fixed leg's period is protected
    once paid, as in :func:`.lifecycle.amendments.is_protected`.
    """
    from .lifecycle.amendments import PeriodKey, _check_unchanged, is_protected

    findings = []
    if str(old.instrument_id) != str(new.instrument_id):
        findings.append(_f("amendments", "conflicting", new.instrument_id,
                           f"Amends {old.instrument_id} but carries another instrument id"))
    if int(new.version) <= int(old.version):
        findings.append(_f("amendments", "invalid_terms", new.instrument_id,
                           f"Version {new.version} does not follow {old.version}"))
    for status in statuses:
        if not is_protected(status):
            continue
        key = PeriodKey(status.leg_id, status.period_id)
        try:
            _check_unchanged(old, new, (key,))
        except (InvalidSwapAmendmentError, KeyError) as error:
            findings.append(_f("amendments", "invalid_terms", f"{new.instrument_id}/{key}", str(error).strip("'")))
    return ValidationReport(tuple(findings))


# ------------------------------------------------------------------------------------------------ elections


def validate_elections(swap: SwapInstrument, elections: Iterable, *, known_at) -> ValidationReport:
    """Elections under the swap's features: invalid or late (invalid), disagreeing (conflicting), awaited (unresolved).

    A right whose deadline passed with no election has lapsed and its default
    applies: an information finding records the lapse, the deadline and the
    default. A deadline read in UTC because the terms state no time zone is
    also recorded as information. A notice time zone or time the terms state
    but that cannot be read is invalid.
    """
    from .exceptions import InvalidSwapFeatureError
    from .features.elections import (
        DECISIONS,
        DEFAULTS,
        notice_deadline,
        review_elections,
    )

    findings: list[Finding] = []
    for feature in swap.features:
        if not feature.needs_election or feature.kind not in DECISIONS:
            continue
        try:
            deadline = notice_deadline(feature)
        except InvalidSwapFeatureError as exc:
            findings.append(_f("elections", "invalid_terms", f"{swap.instrument_id}/{feature.feature_id}", str(exc)))
            continue
        if deadline is not None and not deadline.zone_stated:
            findings.append(_f("elections", "information", f"{swap.instrument_id}/{feature.feature_id}",
                               f"The notice deadline {deadline.describe()} is read in UTC: the terms state no "
                               "notice_timezone"))
    if any(f.kind is FindingKind.INVALID_TERMS for f in findings):
        return ValidationReport(tuple(findings))
    review = review_elections(swap.features, elections, known_at=known_at)
    findings += [_f("elections", "information", f"{swap.instrument_id}/{f.feature_id}",
                    f"{f.holder.value} made no election by {notice_deadline(f).describe()}; the right lapsed and "
                    f"its default applies: {DEFAULTS[f.kind]}") for f in review.lapsed]
    findings += [_f("elections", "invalid_terms", f"{swap.instrument_id}/{e.feature_id}", f"The election {reason}")
                 for e, reason in review.refused]
    findings += [_f("elections", "conflicting", f"{swap.instrument_id}/{feature_id}",
                    f"{len(found)} valid elections disagree: " + ", ".join(e.decision for e in found))
                 for feature_id, found in review.conflicting]
    findings += [_f("elections", "unresolved", f"{swap.instrument_id}/{f.feature_id}",
                    f"Awaiting {f.holder.value}'s election") for f in review.outstanding]
    # Problems first, then the notes kept for the record.
    findings.sort(key=lambda f: f.kind is FindingKind.INFORMATION)
    return ValidationReport(tuple(findings))


# ------------------------------------------------------------------------------------------------ netting


def validate_netting(groups: Iterable) -> ValidationReport:
    """A payable group has every leg determined; an unresolved group makes no payment."""
    findings = []
    for group in groups:
        subject = f"{group.key.payment_date}/{group.key.currency}/{'-'.join(group.key.parties)}"
        open_lines = [f"{line.leg_id}/{line.period_id}" for line in group.lines
                      if line.status is not AmountStatus.RESOLVED or line.amount is None]
        if group.payable and open_lines:
            findings.append(_f("netting", "conflicting", subject,
                               f"Payable while {', '.join(open_lines)} are not determined"))
        elif group.payments and open_lines:
            findings.append(_f("netting", "conflicting", subject,
                               f"Makes a payment while {', '.join(open_lines)} are not determined"))
        if group.payable:
            listed = {line for payment in group.payments for line in payment.lines}
            unlisted = [f"{line.leg_id}/{line.period_id}" for line in group.lines
                        if (line.leg_id, line.period_id) not in listed]
            if group.netted and unlisted:
                findings.append(_f("netting", "conflicting", subject,
                                   f"The net payment does not list {', '.join(unlisted)}"))
    return ValidationReport(tuple(findings))


# ------------------------------------------------------------------------------------------------ resolution


def validate_resolution(resolved) -> ValidationReport:
    """What a resolved swap still lacks: missing data if it is due, unresolved if it is not.

    A fixing dated on or before the cutoff day and not supplied is missing
    data. A fixing still to come is unresolved, which is normal. A
    production-linked period whose output is not reported is missing data once
    the period has ended, and unresolved before that.
    """
    from .exposure.volume import QuantityBasis

    findings = []
    day = resolved.as_of.date()
    for p in resolved.periods:
        subject = f"{resolved.instrument_id}/{p.leg_id}/{p.period_id}"
        for benchmark, dates in p.missing_fixings.items():
            due = [d for d in dates if d <= day]
            later = len(dates) - len(due)
            if due:
                findings.append(_f("fixings", "missing_data", subject,
                                   f"{benchmark}: {len(due)} fixing(s) due by {day} not supplied, first {due[0]}"))
            if later:
                findings.append(_f("fixings", "unresolved", subject,
                                   f"{benchmark}: {later} fixing(s) still to be published"))
        if p.quantity is None and p.quantity_basis in (QuantityBasis.UNKNOWN, QuantityBasis.EXPECTED):
            kind = "missing_data" if p.accrual_end < day else "unresolved"
            findings.append(_f("quantity", kind, subject,
                               "Production for the period has not been reported" if kind == "missing_data"
                               else "Production for the period is not yet known"))
    return ValidationReport(tuple(findings))
