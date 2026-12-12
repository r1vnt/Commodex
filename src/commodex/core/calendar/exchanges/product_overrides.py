"""Audit effective product/contract/holiday amendments through the same resolver."""

from .base import resolve_product_calendar


def resolve_product_overrides(product, day, **options):
    resolved = resolve_product_calendar(product, day, **options)
    return {
        "overrides": tuple(
            item for item in resolved.calendar.overrides if item.trade_date == day
        ),
        "trace": tuple(
            item for item in resolved.trace if item.get("stage") == "override"
        ),
    }


def resolve_contract_overrides(product, day, *, contract_id, **options):
    return resolve_product_overrides(product, day, contract_id=contract_id, **options)


def resolve_holiday_overrides(product, day, **options):
    resolved = resolve_product_calendar(product, day, **options)
    calendar = resolved.calendar.business_calendar
    if resolved.as_of is not None and callable(getattr(calendar, "_at", None)):
        calendar = calendar._at(resolved.as_of)
    source = getattr(calendar, "definition", calendar)
    from ..holidays import HolidayCalendar, get_holidays_for_date

    if isinstance(source, HolidayCalendar):
        return get_holidays_for_date(calendar, day, as_of=resolved.as_of)
    return ()


__all__ = (
    "resolve_contract_overrides",
    "resolve_holiday_overrides",
    "resolve_product_overrides",
)
