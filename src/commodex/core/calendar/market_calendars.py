"""Commodity-wide facade: exchanges, physical markets, benchmarks and registries."""

from .benchmark_calendars.assessment_schedules import (
    get_assessment_calendar,
    get_assessment_schedule,
)
from .exchange_calendars import _assigned_calendar
from .exchanges.classifications import CoverageState, MarketRelationship, MarketType
from .exchanges.coverage import state_or_discovery
from .exchanges.gate_closures import get_gate_closure_schedule
from .exchanges.product_mappings import get_markets_for_commodity as _commodity_markets
from .exchanges.product_mappings import (
    get_required_calendars,
    get_unverified_mappings,
    verify_commodity_coverage,
)
from .exchanges.product_mappings import get_unmapped_commodities as _unmapped
from .exchanges.product_mappings import (
    list_commodity_markets as _list_commodity_markets,
)
from .exchanges.registry import (
    MarketRegistry,
    MarketRegistrySnapshot,
    MissingMarketCalendarError,
    snapshot,
)


def list_markets(*, registry=None, market_type=None, region=None):
    rows = state_or_discovery(registry).markets
    if market_type is not None:
        rows = tuple(
            item
            for item in rows
            if item.market_type == MarketType.from_wire(market_type)
        )
    if region is not None:
        rows = tuple(item for item in rows if item.region == region)
    return rows


def list_commodity_markets(*, registry=None):
    return _list_commodity_markets(registry=state_or_discovery(registry))


def get_markets_for_commodity(commodity_id, *, registry=None, **options):
    return _commodity_markets(
        commodity_id, registry=state_or_discovery(registry), **options
    )


def get_market_calendar(
    market, *, registry, on_date, as_of=None, activity="trading", strict=True
):
    state = snapshot(registry)
    records = [
        item
        for item in state.markets
        if market in (item.market_id, item.name, *item.aliases)
    ]
    if len(records) != 1:
        raise MissingMarketCalendarError(
            "A unique canonical market identity is required."
        )
    return _assigned_calendar(
        "market",
        records[0].market_id,
        registry=state,
        on_date=on_date,
        as_of=as_of,
        activity=activity,
        strict=strict,
    )


def get_physical_market_calendar(market, **options):
    state = snapshot(options["registry"])
    rows = [item for item in state.markets if item.market_id == market]
    if not rows or any(
        item.market_type
        not in {
            MarketType.PHYSICAL_SPOT,
            MarketType.PHYSICAL_AUCTION,
            MarketType.PHYSICAL_OTC,
            MarketType.PROCUREMENT_MARKET,
        }
        for item in rows
    ):
        raise MissingMarketCalendarError(
            "This identity is not registered as a physical market."
        )
    return get_market_calendar(market, **options)


def get_auction_calendar(market, **options):
    return get_market_calendar(market, activity="auction", **options)


def get_procurement_calendar(market, **options):
    return get_market_calendar(market, activity="procurement", **options)


def get_tender_calendar(market, **options):
    return get_market_calendar(market, activity="tender", **options)


def get_environmental_calendar(market, **options):
    return get_market_calendar(market, **options)


def get_registry_calendar(market, **options):
    return get_market_calendar(market, activity="registry_operating", **options)


def get_benchmark_calendar(provider, benchmark, **options):
    return get_assessment_calendar(provider=provider, benchmark=benchmark, **options)


def get_required_commodity_calendars(commodity_id, *, registry=None, **options):
    return get_required_calendars(
        commodity_id, registry=state_or_discovery(registry), **options
    )


def get_unmapped_commodities(commodity_ids=None, *, registry=None):
    return _unmapped(commodity_ids, registry=state_or_discovery(registry))


def get_unverified_markets(*, registry=None):
    from .enums import VerificationStatus

    return tuple(
        item
        for item in list_markets(registry=registry)
        if item.metadata.verification_status
        in {VerificationStatus.UNVERIFIED, VerificationStatus.SYNTHETIC}
    )


def get_commodity_calendar_coverage(commodity_ids=None, *, registry=None):
    state = state_or_discovery(registry)
    expected = (
        tuple(commodity_ids)
        if commodity_ids is not None
        else tuple(state.unit_classifications)
    )
    result = verify_commodity_coverage(expected, registry=state)
    required = tuple(
        sorted(
            {
                identifier
                for commodity in expected
                for identifier in get_required_calendars(commodity, registry=state)
            }
        )
    )
    known = set(state.calendars.list_calendars())
    result.update(
        required_calendar_ids=required,
        missing_required_calendars=tuple(
            identifier for identifier in required if identifier not in known
        ),
        schedule_verification="not_established_by_mapping_coverage",
    )
    return result


__all__ = (
    "CoverageState",
    "MarketRegistry",
    "MarketRegistrySnapshot",
    "MarketRelationship",
    "get_assessment_calendar",
    "get_assessment_schedule",
    "get_auction_calendar",
    "get_benchmark_calendar",
    "get_commodity_calendar_coverage",
    "get_environmental_calendar",
    "get_gate_closure_schedule",
    "get_market_calendar",
    "get_markets_for_commodity",
    "get_physical_market_calendar",
    "get_procurement_calendar",
    "get_registry_calendar",
    "get_required_commodity_calendars",
    "get_tender_calendar",
    "get_unmapped_commodities",
    "get_unverified_mappings",
    "get_unverified_markets",
    "list_commodity_markets",
    "list_markets",
)
