"""Commodity identity links reference units/assay identifiers, never assay copies."""

from ..enums import VerificationStatus
from .classifications import MarketRelationship, MarketType
from .registry import MissingMarketCalendarError, select_record, snapshot


def list_supported_commodities(*, registry):
    state = snapshot(registry)
    return tuple(
        sorted(
            {item.commodity_id for item in state.mappings}
            | {
                key
                for key, kind in state.unit_classifications.items()
                if kind in {"commodity", "environmental_instrument"}
            }
        )
    )


def list_commodity_markets(*, registry):
    return snapshot(registry).mappings


def get_commodity_market_mapping(
    mapping_id, *, registry, on_date=None, as_of=None, strict=True
):
    if as_of is not None and on_date is None:
        raise ValueError("Historical mapping queries require an effective date.")
    rows = tuple(
        item for item in snapshot(registry).mappings if item.mapping_id == mapping_id
    )
    if on_date is None:
        if len(rows) != 1:
            raise MissingMarketCalendarError(
                "A unique mapping or an explicit effective date is required."
            )
        return rows[0]
    return select_record(rows, on_date, as_of, strict=strict)


def get_markets_for_commodity(
    commodity_id,
    *,
    registry,
    on_date=None,
    as_of=None,
    relationship=None,
    include_unverified=True,
):
    if as_of is not None and on_date is None:
        raise ValueError("Historical commodity queries require an effective date.")
    state = snapshot(registry)
    rows = tuple(item for item in state.mappings if item.commodity_id == commodity_id)
    if on_date is not None:
        selected = []
        for identity in sorted({item.mapping_id for item in rows}):
            try:
                selected.append(
                    select_record(
                        tuple(item for item in rows if item.mapping_id == identity),
                        on_date,
                        as_of,
                        strict=not include_unverified,
                    )
                )
            except MissingMarketCalendarError:
                continue
        rows = tuple(selected)
    if relationship is not None:
        rows = tuple(
            item
            for item in rows
            if item.relationship == MarketRelationship.from_wire(relationship)
        )
    if not include_unverified:
        rows = tuple(
            item
            for item in rows
            if item.verification_status
            in {
                VerificationStatus.INDEPENDENTLY_VERIFIED,
                VerificationStatus.OFFICIAL_REFERENCE_VERIFIED,
            }
        )
    return rows


def get_direct_listings(commodity_id, **options):
    return tuple(
        item
        for item in get_markets_for_commodity(commodity_id, **options)
        if item.relationship
        in {MarketRelationship.DIRECT_UNDERLYING, MarketRelationship.GRADE_SPECIFIC}
    )


def get_benchmark_linked_products(commodity_id, **options):
    return get_markets_for_commodity(
        commodity_id, relationship="benchmark_linked", **options
    )


def get_proxy_hedges(commodity_id, **options):
    return get_markets_for_commodity(
        commodity_id, relationship="proxy_hedge", **options
    )


def get_physical_markets(commodity_id, **options):
    return tuple(
        item
        for item in get_markets_for_commodity(commodity_id, **options)
        if item.market_type
        in {
            MarketType.PHYSICAL_OTC,
            MarketType.PHYSICAL_SPOT,
            MarketType.PHYSICAL_AUCTION,
        }
    )


def get_environmental_markets(commodity_id, **options):
    return tuple(
        item
        for item in get_markets_for_commodity(commodity_id, **options)
        if item.market_type == MarketType.ENVIRONMENTAL_MARKET
    )


def get_procurement_markets(commodity_id, **options):
    return tuple(
        item
        for item in get_markets_for_commodity(commodity_id, **options)
        if item.relationship
        in {MarketRelationship.PROCUREMENT, MarketRelationship.TENDER}
    )


def get_required_calendars(commodity_id, **options):
    return tuple(
        sorted(
            {
                identifier
                for item in get_markets_for_commodity(commodity_id, **options)
                for identifier in (
                    item.trading_calendar_id,
                    item.pricing_calendar_id,
                    item.clearing_calendar_id,
                    item.delivery_calendar_id,
                )
                if identifier is not None
            }
        )
    )


def get_unverified_mappings(*, registry):
    return tuple(
        item
        for item in snapshot(registry).mappings
        if item.verification_status
        in {VerificationStatus.UNVERIFIED, VerificationStatus.SYNTHETIC}
    )


def get_unmapped_commodities(commodity_ids=None, *, registry):
    state = snapshot(registry)
    expected = (
        set(commodity_ids)
        if commodity_ids is not None
        else {
            key
            for key, kind in state.unit_classifications.items()
            if kind in {"commodity", "environmental_instrument"}
        }
    )
    mapped = {
        identifier
        for item in state.mappings
        for identifier in (item.commodity_id, *item.assay_references)
    }
    return tuple(sorted(expected - mapped))


def verify_commodity_coverage(commodity_ids, *, registry):
    state = snapshot(registry)
    expected = set(commodity_ids)
    nontradable = {
        key
        for key, kind in state.unit_classifications.items()
        if kind in {"measurement_unit", "analytical_property"}
    }
    incorrect = tuple(
        item.mapping_id
        for item in state.mappings
        if item.commodity_id in nontradable
        and item.relationship != MarketRelationship.NOT_INDEPENDENTLY_TRADABLE
    )
    return {
        "unmapped": get_unmapped_commodities(expected - nontradable, registry=state),
        "scope": "commodity_market_mapping_records",
        "unclassified": tuple(
            sorted(
                expected
                - state.unit_classifications.keys()
                - {item.commodity_id for item in state.mappings}
            )
        ),
        "nontradable": tuple(sorted(expected & nontradable)),
        "incorrect_tradable_mappings": incorrect,
        "unverified_mappings": tuple(
            item.mapping_id for item in get_unverified_mappings(registry=state)
        ),
        "complete_and_verified": bool(expected - nontradable)
        and not incorrect
        and not get_unmapped_commodities(expected - nontradable, registry=state)
        and not get_unverified_mappings(registry=state),
    }


__all__ = (
    "get_benchmark_linked_products",
    "get_commodity_market_mapping",
    "get_direct_listings",
    "get_environmental_markets",
    "get_markets_for_commodity",
    "get_physical_markets",
    "get_procurement_markets",
    "get_proxy_hedges",
    "get_required_calendars",
    "get_unmapped_commodities",
    "get_unverified_mappings",
    "list_commodity_markets",
    "list_supported_commodities",
    "verify_commodity_coverage",
)
