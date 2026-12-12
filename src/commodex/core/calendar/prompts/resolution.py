"""Point-in-time resolution of relative tenors and ambiguous prompt codes."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, timedelta
from typing import Any

from .. import business_days as bd
from .. import trading_days as td
from ..enums import TenorType
from ..exceptions import (
    MissingResolutionContextError,
    UnknownCycleError,
    UnresolvedRelativeTenorError,
)
from ..tenors import (
    CalendarYear,
    CustomTenor,
    DailyTenor,
    RelativeTenor,
    WeekendTenor,
    YearHalf,
    YearMonth,
)
from ..types import UTCTimestamp
from .enums import AnchorType, TenorClassification
from .parsing import parse_prompt_code
from .profiles import PromptNotationProfile, get_notation_profile
from .year_codes import YearResolutionContext


@dataclass(frozen=True, slots=True)
class PromptResolutionContext:
    """Explicit temporal, calendar, and product context for resolving relative prompts."""

    reference_timestamp: datetime | UTCTimestamp | None = None
    calendar_id: str | None = None
    product_id: str | None = None
    exchange_id: str | None = None
    notation_profile: str = "UNIVERSAL"
    year_resolution: YearResolutionContext | None = None
    listing_policy: str = "eligible"
    anchor_type: AnchorType = AnchorType.CALENDAR_DATE
    as_of: datetime | UTCTimestamp | None = None
    allow_projected: bool = False
    strict: bool = True
    reference_date: date | None = None

    def __post_init__(self) -> None:
        if self.reference_timestamp is not None:
            ts = (
                self.reference_timestamp
                if isinstance(self.reference_timestamp, UTCTimestamp)
                else UTCTimestamp(self.reference_timestamp)
            )
            object.__setattr__(self, "reference_timestamp", ts)
            if self.reference_date is None:
                object.__setattr__(self, "reference_date", ts.value.date())
        if self.reference_date is not None and type(self.reference_date) is not date:
            raise MissingResolutionContextError(
                "PromptResolutionContext.reference_date must be exact date or None."
            )
        if self.as_of is not None and not isinstance(self.as_of, UTCTimestamp):
            object.__setattr__(self, "as_of", UTCTimestamp(self.as_of))
        object.__setattr__(self, "anchor_type", AnchorType.from_wire(self.anchor_type))
        if type(self.allow_projected) is not bool or type(self.strict) is not bool:
            raise MissingResolutionContextError(
                "allow_projected and strict must be bools."
            )


def resolve_prompt_code(
    prompt: str | Any,
    *,
    profile: str | PromptNotationProfile | None = None,
    context: PromptResolutionContext | YearResolutionContext | None = None,
    reference_date: date | None = None,
    as_of: datetime | UTCTimestamp | None = None,
    product_id: str | None = None,
    calendar: Any = None,
    cycle: Any = None,
    registry: Any = None,
    anchor_type: AnchorType | str | None = None,
) -> Any:
    """Resolve an absolute or relative prompt code into a concrete tenor or prompt date."""
    res_ctx: PromptResolutionContext | None = (
        context if isinstance(context, PromptResolutionContext) else None
    )
    year_ctx: YearResolutionContext | None = (
        context
        if isinstance(context, YearResolutionContext)
        else (res_ctx.year_resolution if res_ctx is not None else None)
    )
    eff_profile = profile or (res_ctx.notation_profile if res_ctx is not None else None)
    prof = get_notation_profile(eff_profile)
    eff_ref = (
        reference_date
        if reference_date is not None
        else (
            res_ctx.reference_date
            if res_ctx is not None
            else (year_ctx.reference_date if year_ctx is not None else None)
        )
    )
    eff_as_of = as_of or (
        res_ctx.as_of
        if res_ctx is not None
        else (year_ctx.as_of if year_ctx is not None else None)
    )
    eff_prod = product_id or (
        res_ctx.product_id if res_ctx is not None else prof.product_id
    )

    tenor = (
        parse_prompt_code(
            prompt,
            profile=prof,
            context=year_ctx,
            reference_date=eff_ref,
            as_of=eff_as_of,
        )
        if isinstance(prompt, str)
        else prompt
    )

    if not getattr(tenor, "is_relative", False):
        return tenor

    assert isinstance(tenor, RelativeTenor)
    if eff_ref is None:
        raise MissingResolutionContextError(
            f"Resolving relative prompt {tenor.symbol or tenor!r} requires an explicit reference_date."
        )

    eff_anchor = (
        AnchorType.from_wire(anchor_type)
        if anchor_type is not None
        else (
            res_ctx.anchor_type
            if (
                res_ctx is not None
                and anchor_type is None
                and res_ctx.anchor_type != AnchorType.CALENDAR_DATE
            )
            else tenor.anchor_type
        )
    )
    sym = (tenor.symbol or "").upper()
    kind = tenor.tenor_type

    # 1. LME & Rolling Prompt Resolution (CASH, TOM, 3M, 15M, nW, PROMPT)
    if (
        prof.profile_id == "LME_PROMPTS"
        or sym in {"CASH", "3M"}
        or kind == TenorClassification.IRREGULAR_PROMPT
        or eff_anchor == AnchorType.PROMPT_DATE
    ):
        from ..cycles.irregular import (
            resolve_cash_prompt,
            resolve_rolling_prompt,
            resolve_three_month_prompt,
            resolve_tom_prompt,
        )

        cal_arg = calendar or (res_ctx.calendar_id if res_ctx is not None else None)
        if sym == "CASH":
            return resolve_cash_prompt(
                eff_ref,
                calendar=cal_arg,
                registry=registry,
                as_of=eff_as_of,
                product_id=eff_prod,
            )
        if sym == "TOM":
            return resolve_tom_prompt(
                eff_ref,
                calendar=cal_arg,
                registry=registry,
                as_of=eff_as_of,
                product_id=eff_prod,
            )
        if sym == "3M":
            return resolve_three_month_prompt(
                eff_ref,
                calendar=cal_arg,
                registry=registry,
                as_of=eff_as_of,
                product_id=eff_prod,
            )
        if sym.endswith("W") and sym[:-1].isdigit():
            target_d = eff_ref + timedelta(days=7 * int(sym[:-1]))
            return resolve_rolling_prompt(
                eff_ref,
                months=0,
                calendar=cal_arg,
                registry=registry,
                as_of=eff_as_of,
                product_id=eff_prod,
                target_date=target_d,
                rolling_code=sym,
            )
        return resolve_rolling_prompt(
            eff_ref,
            months=tenor.offset,
            calendar=cal_arg,
            registry=registry,
            as_of=eff_as_of,
            product_id=eff_prod,
            rolling_code=sym or f"{tenor.offset}M",
        )

    # 2. Eligible / Listed / Active Contract Chain Lookup
    if eff_anchor in {
        AnchorType.ELIGIBLE_CONTRACT,
        AnchorType.LISTED_CONTRACT,
        AnchorType.ACTIVE_CONTRACT,
    } or sym in {"FRONT", "NEXT"}:
        eff_cycle = cycle
        if eff_cycle is None and eff_prod is not None:
            from ..cycles.base import get_contract_cycle

            try:
                eff_cycle = get_contract_cycle(product=eff_prod, as_of=eff_as_of)
            except UnknownCycleError:
                eff_cycle = None
        if eff_cycle is not None:
            from ..cycles.generation import get_nth_contract

            ordinal = max(1, tenor.offset) if tenor.offset >= 0 else 1
            return get_nth_contract(
                eff_cycle,
                ordinal=ordinal,
                reference_date=eff_ref,
                as_of=eff_as_of,
                policy="active"
                if eff_anchor == AnchorType.ACTIVE_CONTRACT
                else "listed"
                if eff_anchor == AnchorType.LISTED_CONTRACT
                else "eligible",
            )
        # Without product cycle and when only eligible calendar contract offset applies:
        if sym in {"FRONT", "NEXT"} or eff_anchor != AnchorType.ELIGIBLE_CONTRACT:
            raise MissingResolutionContextError(
                f"Resolving {sym or tenor!r} under {eff_anchor.value} requires an explicit product_id or ContractCycle."
            )

    # 3. Calendar / Business / Trading Relative Dates (D+n, DA, TOD, TOM, WE, BOM, M+n, Q+n, CAL+n)
    if sym == "WE" or kind == TenorClassification.WEEKEND:
        sat_offset = (5 - eff_ref.weekday()) % 7
        return WeekendTenor(eff_ref + timedelta(days=sat_offset + 7 * tenor.offset))

    if sym == "BOM" or (
        kind == TenorClassification.CUSTOM_PERIOD
        and eff_anchor == AnchorType.CALENDAR_MONTH
    ):
        ym = YearMonth.from_date(eff_ref)
        end_exc = ym.end_date_exclusive
        return CustomTenor(eff_ref, end_exc, label="BOM")

    if kind in {TenorType.DAILY, TenorClassification.DAILY}:
        if eff_anchor == AnchorType.CALENDAR_DATE:
            return DailyTenor(eff_ref + timedelta(days=tenor.offset))
        if eff_anchor == AnchorType.TRADE_DATE and calendar is not None:
            return DailyTenor(
                td.add_trading_days(eff_ref, tenor.offset, calendar, as_of=eff_as_of)
            )
        cal_obj = calendar
        return DailyTenor(
            bd.add_business_days(eff_ref, tenor.offset, cal_obj, as_of=eff_as_of)
            if (cal_obj is not None or registry is not None)
            else bd.add_business_days(eff_ref, tenor.offset)
        )

    if kind in {TenorType.WEEKLY, TenorClassification.WEEKLY}:
        from ..tenors import ISOWeek

        return ISOWeek.from_date(eff_ref).offset(tenor.offset)

    if kind in {TenorType.MONTHLY, TenorClassification.MONTHLY}:
        return YearMonth.from_date(eff_ref).offset(tenor.offset)

    if kind in {TenorType.QUARTERLY, TenorClassification.QUARTERLY}:
        base_q = YearMonth.from_date(eff_ref).quarter
        # Q+1 or Q1 relative from reference_date
        return base_q.offset(tenor.offset)

    if kind == TenorClassification.HALF_YEARLY:
        h = YearHalf(eff_ref.year, 1 if eff_ref.month <= 6 else 2)
        return h.offset(tenor.offset - (1 if not sym.startswith(("H+", "H-")) else 0))

    if kind in {TenorType.ANNUAL, TenorClassification.CALENDAR_YEAR}:
        return CalendarYear(eff_ref.year).offset(tenor.offset)

    raise UnresolvedRelativeTenorError(
        f"Cannot resolve relative tenor {tenor!r} with anchor {eff_anchor.value}."
    )


__all__ = (
    "PromptResolutionContext",
    "resolve_prompt_code",
)
