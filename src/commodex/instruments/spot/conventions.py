"""Configured prompt rules. No exchange defaults or implicit holiday calendars."""

from dataclasses import dataclass, replace
from datetime import date, datetime, time, timedelta

from ...core.calendar.business_days import add_business_days
from ...core.calendar.periods.types import PricingPeriodProfile
from ...core.calendar.timezones import get_timezone
from ...core.calendar.types import UTCTimestamp
from ...core.conventions.types import EffectivePeriod
from ..cashflows.schedules.payment_dates import PaymentDateRule as PaymentRule
from .context import SpotContext
from .delivery.windows import DeliveryRule
from .enums import DeliveryTiming
from .exceptions import MissingSpotInputError, SpotResolutionError, SpotValidationError
from .references import CalendarReference, ConventionReference


@dataclass(frozen=True, slots=True, kw_only=True)
class SpotConventions:
    delivery_timing: DeliveryTiming = DeliveryTiming.PROMPT
    prompt_days: int | None = None
    calendar_reference: CalendarReference | None = None
    references: tuple[ConventionReference, ...] = ()

    def __post_init__(self):
        object.__setattr__(self, "delivery_timing", DeliveryTiming(self.delivery_timing))
        object.__setattr__(self, "references", tuple(self.references))
        if not all(isinstance(ref, ConventionReference) for ref in self.references):
            raise SpotValidationError("Expected convention references")
        if self.calendar_reference is not None and not isinstance(self.calendar_reference, CalendarReference):
            raise SpotValidationError("Expected a calendar reference")
        if self.prompt_days is not None:
            if type(self.prompt_days) is not int or self.prompt_days < 0:
                raise SpotValidationError("Prompt days must be a non-negative integer")
            if self.delivery_timing != DeliveryTiming.PROMPT:
                raise SpotValidationError("Only prompt timing takes a configurable offset")

    def delivery_date(self, trade_date: date, context: SpotContext) -> date:
        """Next day means calendar day. A prompt calendar selects business-day offsets."""
        if type(trade_date) is not date:
            raise SpotValidationError("Expected a trade date")
        if self.delivery_timing in (DeliveryTiming.IMMEDIATE, DeliveryTiming.SAME_DAY):
            return trade_date
        if self.delivery_timing == DeliveryTiming.NEXT_DAY:
            return trade_date + timedelta(days=1)
        if self.delivery_timing == DeliveryTiming.NEXT_BUSINESS_DAY and self.calendar_reference:
            return replace(self, delivery_timing=DeliveryTiming.PROMPT, prompt_days=1).delivery_date(trade_date, context)
        if self.delivery_timing != DeliveryTiming.PROMPT:
            raise MissingSpotInputError("This timing needs a complete SpotConvention and delivery context")
        if self.prompt_days is None:
            raise MissingSpotInputError("Supply the contractual prompt offset")
        ref = self.calendar_reference
        if ref is None:
            return trade_date + timedelta(days=self.prompt_days)
        if context.calendar_resolver is None:
            raise MissingSpotInputError("A prompt calendar resolver is required")
        try:
            calendar = context.calendar_resolver.resolve(
                ref.calendar_id, version=ref.version, effective_date=trade_date, as_of=context.as_of,
            )
        except (LookupError, ValueError) as exc:
            raise SpotResolutionError("Cannot resolve prompt calendar") from exc
        if calendar is None:
            raise MissingSpotInputError("Prompt calendar unavailable")
        return add_business_days(trade_date, self.prompt_days, calendar=calendar)


@dataclass(frozen=True, slots=True, kw_only=True)
class TradingCutoff:
    """Executions at or after this local time roll to the next trading day."""

    local_time: time

    def __post_init__(self):
        if type(self.local_time) is not time or self.local_time.tzinfo is not None:
            raise SpotValidationError("Expected a local cutoff time")


@dataclass(frozen=True, slots=True, kw_only=True)
class PricingRule:
    period: str
    profile: PricingPeriodProfile

    def __post_init__(self):
        if not isinstance(self.period, str) or not self.period.strip() or not isinstance(self.profile, PricingPeriodProfile):
            raise SpotValidationError("Pricing needs a Calendar period and profile")


@dataclass(frozen=True, slots=True, kw_only=True)
class SpotConvention:
    """An explicit market rule valid on [effective_from, effective_to)."""

    convention_id: str
    delivery_rule: DeliveryRule
    trading_calendar: CalendarReference | None = None
    delivery_calendar: CalendarReference | None = None
    payment_calendar: CalendarReference | None = None
    payment_rule: PaymentRule | None = None
    trade_cutoff: TradingCutoff | None = None
    pricing_rule: PricingRule | None = None
    delivery_profile: PricingPeriodProfile | None = None
    timezone: str | None = None
    effective_from: date | None = None
    effective_to: date | None = None
    version: str = "1"
    published_at: datetime | None = None
    recorded_at: datetime | None = None
    market_id: str | None = None
    region: str | None = None
    contract_id: str | None = None
    is_spot: bool = True

    def __post_init__(self):
        ConventionReference(convention_id=self.convention_id, version=self.version)
        EffectivePeriod(start=self.effective_from, end=self.effective_to)
        for timestamp in (self.published_at, self.recorded_at):
            if timestamp is not None:
                UTCTimestamp(timestamp)
        if self.timezone:
            get_timezone(self.timezone)
        if not isinstance(self.delivery_rule, DeliveryRule) or type(self.is_spot) is not bool:
            raise SpotValidationError("Expected a delivery rule and explicit spot eligibility")
        for name, expected in (
            ("trade_cutoff", TradingCutoff), ("pricing_rule", PricingRule), ("payment_rule", PaymentRule),
            ("delivery_profile", PricingPeriodProfile), ("trading_calendar", CalendarReference),
            ("delivery_calendar", CalendarReference), ("payment_calendar", CalendarReference),
        ):
            if getattr(self, name) is not None and not isinstance(getattr(self, name), expected):
                raise SpotValidationError(f"Invalid {name}")
        for key in (self.region, self.market_id, self.contract_id):
            if key is not None and (not isinstance(key, str) or not key.strip()):
                raise SpotValidationError("Invalid convention scope")

    @property
    def delivery_timing(self):
        return self.delivery_rule.timing

    @property
    def references(self):
        return (ConventionReference(convention_id=self.convention_id, version=self.version),)

    def for_contract(self, contract_id: str, **changes):
        """Return a scoped amendment while preserving the original definition."""
        return replace(self, contract_id=contract_id, **changes)


def select_spot_convention(conventions, trade_date: date, context: SpotContext, *, convention_id=None, version=None):
    """Contract-specific rules precede regional and market rules. Never break ties by input order."""
    eligible = []
    for rule in conventions:
        if not isinstance(rule, SpotConvention):
            raise SpotValidationError("Expected a SpotConvention")
        if convention_id is not None and rule.convention_id != convention_id:
            continue
        if version is not None and rule.version != version:
            continue
        if not EffectivePeriod(start=rule.effective_from, end=rule.effective_to).contains(trade_date):
            continue
        if any(context.as_of is None or UTCTimestamp(timestamp).value > context.as_of.value
               for timestamp in (rule.published_at, rule.recorded_at) if timestamp is not None):
            continue
        scope = ((rule.contract_id, context.contract_id), (rule.region, context.jurisdiction),
                 (rule.market_id, context.market_id))
        if all(key is None or key == supplied for key, supplied in scope):
            eligible.append((tuple(key is not None for key, _ in scope), rule))
    if not eligible:
        raise MissingSpotInputError("No applicable spot convention")
    best = max(rank for rank, _ in eligible)
    matches = [rule for rank, rule in eligible if rank == best]
    # Only compare release times for distinct revisions of the same definition.
    if (len(matches) > 1 and len({r.convention_id for r in matches}) == 1
            and len({r.version for r in matches}) == len(matches) and all(r.published_at for r in matches)):
        def release(r):
            return UTCTimestamp(r.published_at).value, UTCTimestamp(r.recorded_at or r.published_at).value

        latest = max(map(release, matches))
        matches = [r for r in matches if release(r) == latest]
    if len(matches) != 1:
        raise SpotResolutionError("Ambiguous spot conventions")
    return matches[0]
