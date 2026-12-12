"""Opt-in research templates. These are NOT verified exchange schedules.

Each caller supplies the exact product identity and its own source calendar.
No template is registered automatically or inherited by commodity name.
Publication/recorded timestamps default to unknown rather than invented dates.
"""

from dataclasses import dataclass
from datetime import date, time

from ..date_rules import (
    AdjustmentRule,
    BusinessDayOffsetRule,
    CustomDateRule,
    FixedDayOfMonthRule,
    MonthOffsetRule,
    NthBusinessDayRule,
    NthWeekdayRule,
    RuleContext,
    RuleRegistry,
    SequenceRule,
)
from ..lifecycle.enums import *
from ..lifecycle.types import (
    ContractAnchor,
    ContractDateRule,
    CutoffRule,
    EventReference,
    LifecycleDefinition,
    LifecycleError,
)
from ..types import CalendarProvenance

SOURCES = {
    "nymex_wti": "https://www.cmegroup.com/rulebook/NYMEX/2/200.pdf",
    "ice_wti": "https://www.ice.com/products/213/WTI-Crude-Futures/",
    "ice_brent": "https://www.ice.com/products/219/Brent-Crude-Future",
    "henry_hub": "https://www.cmegroup.com/rulebook/NYMEX/2/220.pdf",
    "corn": "https://www.cmegroup.com/rulebook/CBOT/II/10/10.pdf",
    "gold": "https://www.cmegroup.com/rulebook/COMEX/1a/113.pdf",
    "coffee_c_options": "https://www.ice.com/products/14/specs",
    "nbp": "https://www.ice.com/products/910",
}


@dataclass(frozen=True, slots=True)
class ExpiryRuleTemplate:
    family_id: str
    definition: LifecycleDefinition
    rules: tuple[ContractDateRule, ...]
    required_extensions: tuple[str, ...] = ()
    verification_status: str = "unverified"


def _brent_guard(anchor, context, parameters):
    from ..business_days import previous_business_day

    # Compare against the BUSINESS day before the annual holiday, not simply Dec 24/31.
    candidates = [date(anchor.year, 12, 25)]
    if anchor.year < 9999:
        candidates.append(date(anchor.year + 1, 1, 1))
    previous = {
        previous_business_day(
            day, context.calendar, max_search_days=context.max_search_days
        )
        for day in candidates
    }
    return (
        previous_business_day(
            anchor, context.calendar, max_search_days=context.max_search_days
        )
        if anchor in previous
        else anchor
    )


def _coffee_guard(anchor, context, parameters):
    from ..trading_days import count_trading_days, previous_trading_day

    notice = context.event_values["underlying_first_notice"]
    if type(notice) is not date:
        raise LifecycleError("Coffee first-notice dependency must be a date.")
    # Four intervening trade dates: neither the option LTD nor the future FND is included.
    candidate = anchor
    for _ in range(context.max_search_days):
        if (
            candidate < notice
            and count_trading_days(
                candidate,
                notice,
                calendar=context.calendar,
                include_start=False,
                include_end=False,
                as_of=context.as_of,
                policy=context.trading_policy,
            )
            >= 4
        ):
            return candidate
        candidate = previous_trading_day(
            candidate,
            context.calendar,
            as_of=context.as_of,
            policy=context.trading_policy,
            max_search_days=context.max_search_days,
        )
    raise LifecycleError("Coffee notice-gap search exceeded its explicit bound.")


def product_rule_context(*, calendar=None, **kwargs):
    """Trusted extension bindings, explicitly opted into by the application."""
    extensions = RuleRegistry()
    extensions.register("commodex.expiry.brent_annual_guard", _brent_guard)
    extensions.register("commodex.expiry.coffee_notice_guard", _coffee_guard)
    return RuleContext(calendar=calendar, extensions=extensions, **kwargs)


def build_product_rule_template(
    family_id, *, product_id, calendar_id, published_at=None, recorded_at=None
):
    """Build a source-linked candidate requiring independent validation before strict use."""
    if family_id not in SOURCES:
        raise LifecycleError("Unknown explicit product rule family.")
    reference = CalendarProvenance(
        source_url=SOURCES[family_id],
        source_name=family_id,
        notes=(
            "Research template; no independently reviewed expected-date fixture is bundled.",
        ),
    )
    base = {
        "product_id": product_id,
        "calendar_id": calendar_id,
        "published_at": published_at,
        "recorded_at": recorded_at,
        "provenance": (reference,),
        "tenor_types": ("YearMonth",),
    }
    policy, extensions, named = AmendmentPolicy.RECALCULATE, (), ()
    if family_id in ("nymex_wti", "ice_wti"):
        count = -3 if family_id == "nymex_wti" else -4
        calculation = SequenceRule(
            (
                MonthOffsetRule(-1),
                FixedDayOfMonthRule(25),
                AdjustmentRule("preceding"),
                BusinessDayOffsetRule(count),
            )
        )
    elif family_id == "ice_brent":
        calculation = SequenceRule(
            (
                MonthOffsetRule(-2),
                NthBusinessDayRule(-1),
                CustomDateRule("commodex.expiry.brent_annual_guard"),
            )
        )
        extensions = ("commodex.expiry.brent_annual_guard",)
    elif family_id == "henry_hub":
        calculation = BusinessDayOffsetRule(-3)
        policy = AmendmentPolicy.FREEZE_UNLESS_INVALID
    elif family_id == "corn":
        calculation = SequenceRule(
            (FixedDayOfMonthRule(15), AdjustmentRule("strict_preceding"))
        )
    elif family_id == "gold":
        calculation = NthBusinessDayRule(-3)
    elif family_id == "nbp":
        calculation = BusinessDayOffsetRule(-2)
    else:
        calculation = SequenceRule(
            (
                MonthOffsetRule(-1),
                NthWeekdayRule(4, 2),
                AdjustmentRule("preceding", eligibility="trading"),
                CustomDateRule(
                    "commodex.expiry.coffee_notice_guard",
                    event_dependencies=("underlying_first_notice",),
                ),
            )
        )
        extensions = ("commodex.expiry.coffee_notice_guard",)
        named = (
            (
                "underlying_first_notice",
                EventReference(
                    ContractEventType.FND, relationship=EventRelationship.UNDERLYING
                ),
            ),
        )
    rule_id = f"{product_id}.{family_id}.LTD"
    first = ContractDateRule(
        rule_id,
        event_type=ContractEventType.LTD,
        calculation=calculation,
        amendment_policy=policy,
        named_dependencies=named,
        **base,
    )
    rules = [first]
    if family_id in ("ice_brent", "ice_wti", "nbp", "coffee_c_options"):
        if family_id in ("ice_brent", "ice_wti"):
            cutoff = CutoffRule(
                CutoffType.SETTLEMENT_WINDOW_END,
                timezone="Europe/London",
                source_key=f"{product_id}:final_settlement_window_end",
            )
        else:
            cutoff = CutoffRule(
                CutoffType.FIXED_LOCAL_TIME,
                local_time=time(17),
                timezone="Europe/London" if family_id == "nbp" else "America/New_York",
            )
        rules.append(
            ContractDateRule(
                f"{product_id}.{family_id}.LTT",
                event_type=ContractEventType.LTT,
                anchor=ContractAnchor(
                    AnchorType.CONTRACT_EVENT,
                    event=EventReference(ContractEventType.LTD),
                ),
                cutoff=cutoff,
                **base,
            )
        )
        if family_id == "coffee_c_options":
            rules.append(
                ContractDateRule(
                    f"{product_id}.{family_id}.EXP",
                    event_type=ContractEventType.EXP,
                    anchor=ContractAnchor(
                        AnchorType.CONTRACT_EVENT,
                        event=EventReference(ContractEventType.LTD),
                    ),
                    cutoff=cutoff,
                    **base,
                )
            )
    method = (
        SettlementMethod.CASH if family_id == "ice_wti" else SettlementMethod.UNKNOWN
    )
    definition = LifecycleDefinition(
        product_id,
        tuple(r.rule_id for r in rules),
        settlement_method=method,
        published_at=published_at,
        recorded_at=recorded_at,
        provenance=(reference,),
    )
    return ExpiryRuleTemplate(family_id, definition, tuple(rules), extensions)


def list_product_rule_templates():
    return tuple(SOURCES)
