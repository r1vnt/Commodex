"""Discovery reference loading and coverage reports; no fabricated market hours."""

import json
from functools import lru_cache
from importlib.resources import files

from .classifications import MarketType
from .registry import MarketRegistry, snapshot
from .types import MarketDefinition, ReferenceMetadata


@lru_cache(maxsize=1)
def discovery_registry():
    from .validation import validate_reference_data

    validate_reference_data()
    registry = MarketRegistry()
    for path in (
        "exchanges/definitions/discovery.json",
        "exchanges/definitions/providers.json",
    ):
        payload = json.loads(
            files("commodex.core.calendar")
            .joinpath("reference_data", *path.split("/"))
            .read_text(encoding="utf-8")
        )
        if (
            payload.get("schema_version") != "1.0"
            or payload.get("verification_status") != "unverified"
        ):
            raise ValueError("Unexpected discovery catalogue schema/status.")
        records = []
        for row in payload["markets"]:
            kind = MarketType.from_wire(row["market_type"])
            exchange_id = (
                "EXCHANGE." + row["market_id"].split(".", 1)[1]
                if kind
                in (
                    MarketType.FUTURES_EXCHANGE,
                    MarketType.OPTIONS_EXCHANGE,
                    MarketType.HISTORICAL_VENUE,
                )
                else None
            )
            venue_id = (
                "VENUE." + row["market_id"].split(".", 1)[1]
                if kind in (MarketType.ELECTRONIC_VENUE, MarketType.OPEN_OUTCRY_VENUE)
                else None
            )
            records.append(
                MarketDefinition(
                    row["market_id"],
                    row["name"],
                    kind,
                    ReferenceMetadata(payload["source_id"]),
                    region=row["region"],
                    priority=row["priority"],
                    commodity_families=tuple(row["commodity_families"]),
                    aliases=tuple(row.get("aliases", ())),
                    roles=tuple(row.get("roles", ())),
                    exchange_id=exchange_id,
                    venue_id=venue_id,
                    coverage=row["coverage"],
                )
            )
        registry.register_many(records)
    return registry.snapshot()


def state_or_discovery(registry=None):
    return discovery_registry() if registry is None else snapshot(registry)


def get_exchange_coverage(exchange, *, registry=None):
    state = state_or_discovery(registry)
    from .base import resolve_identity

    identity = resolve_identity(state, exchange, "exchange_id")
    records = tuple(
        item
        for item in state.markets
        if item.exchange_id == identity or item.market_id == exchange
    )
    return {item.market_id: dict(item.coverage) for item in records}


def get_product_coverage(product, *, registry):
    state = snapshot(registry)
    products = tuple(
        item
        for item in state.products
        if item.product_id == product or item.native_code == product
    )
    return {
        "products": tuple(item.product_id for item in products),
        "assignments": tuple(
            item
            for item in state.assignments
            if item.target_type == "product"
            and item.target_id in {p.product_id for p in products}
        ),
        "discovered_only": not products,
    }


def discovery_family_candidates():
    data = json.loads(
        files("commodex.core.calendar")
        .joinpath("reference_data", "commodity_mappings", "family_candidates.json")
        .read_text(encoding="utf-8")
    )
    return tuple(data["families"])


def reference_coverage_report(*, registry=None):
    """Count published data, rather than treating engine support as verification.

    A source-checked expiry case is not a verified trading calendar. Supplied
    registry definitions are counted separately from bundled release evidence.
    """
    from .validation import validate_reference_data

    validate_reference_data()
    root = files("commodex.core.calendar").joinpath("reference_data")

    def read(path):
        return json.loads(root.joinpath(*path.split("/")).read_text(encoding="utf-8"))

    discovery = read("exchanges/definitions/discovery.json")["markets"]
    providers = read("exchanges/definitions/providers.json")["markets"]
    support = read("manifests/coverage.json")["support_table"]
    candidates = read("manifests/product_coverage_candidates.json")["products"]
    state = state_or_discovery(registry)
    verified = {
        "independently_verified",
        "official_reference_verified",
        "officially_verified",
    }
    evidence = [row for row in support if row["verification_status"] in verified]

    def activity_count(*activities):
        return sum(
            bool(set(row["activities"]).intersection(activities)) for row in evidence
        )

    product_rows = []
    for product in candidates:
        scopes = [
            row for row in support if row["convention_id"] in product["support_ids"]
        ]
        # Source-checked literal cases are deliberately labelled partial.
        activities = {}
        for activity in ("sessions", "holidays", "expiry", "delivery", "settlement"):
            names = {"expiry": ("expiry_dates",)}.get(activity, (activity,))
            rows = [row for row in scopes if set(names).intersection(row["activities"])]
            activities[activity] = (
                "verified"
                if any(row["verification_status"] in verified for row in rows)
                else "partial_source_checked"
                if any(row["verification_status"] == "source_checked" for row in rows)
                else "research"
                if rows
                else "pending"
            )
        product_rows.append(
            {
                "product_id": product["product_id"],
                "tier": product.get("tier"),
                "sector": product.get("sector"),
                "mic": "pending",
                "activities": activities,
                "sources": tuple(row["source"] for row in scopes),
                "limitations": tuple(row["limitations"] for row in scopes),
            }
        )
    fixture = read("verification_cases/ice_brent_expiry.json")
    counters = {
        "venues_discovered": len(discovery),
        "providers_discovered": len(providers),
        "venues_implemented": len({p.market_id for p in state.products}),
        "venues_verified": len(
            {row["venue_id"] for row in evidence if row.get("venue_id")}
        ),
        "products_discovered": len(candidates),
        "products_implemented": len({p.product_id for p in state.products}),
        "products_verified": len(
            {row["product_id"] for row in evidence if row.get("product_id")}
        ),
        "mic_assignments_verified": len(
            {
                row["mic"]
                for row in state.mics
                if row.metadata.verification_status.value in verified
            }
        ),
        "session_schedules_verified": activity_count("sessions"),
        "holiday_calendars_verified": activity_count("holidays"),
        "expiry_rules_verified": activity_count("expiry_dates", "expiry"),
        "delivery_rules_verified": activity_count("delivery"),
        "settlement_rules_verified": activity_count("settlement"),
        "benchmark_schedules_verified": activity_count(
            "publication_schedule", "fixing"
        ),
        "historical_schedules_verified": activity_count("historical_amendments"),
        "unresolved_conflicts": sum(
            row["verification_status"] == "conflicting" for row in support
        ),
        "source_checked_expiry_cases": len(fixture["cases"])
        if fixture["verification_status"] == "source_checked"
        else 0,
    }
    return {
        "schema_version": "1.0",
        "counts": counters,
        "product_support": tuple(product_rows),
        "scope": "Bundled reference evidence; supplied registry definitions counted separately. Product candidates are not verified listings.",
    }


__all__ = (
    "discovery_family_candidates",
    "discovery_registry",
    "get_exchange_coverage",
    "get_product_coverage",
    "reference_coverage_report",
    "state_or_discovery",
)
