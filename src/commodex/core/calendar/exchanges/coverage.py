"""Discovery reference loading and coverage reports; no fabricated market hours."""

from __future__ import annotations

import json
from functools import lru_cache
from importlib.resources import files

from .classifications import MarketType
from .registry import MarketRegistry, snapshot
from .types import MarketDefinition, ReferenceMetadata

_EXCHANGE_MARKET_TYPES = frozenset(
    {
        MarketType.FUTURES_EXCHANGE,
        MarketType.OPTIONS_EXCHANGE,
        MarketType.HISTORICAL_VENUE,
    }
)
_VENUE_MARKET_TYPES = frozenset(
    {MarketType.ELECTRONIC_VENUE, MarketType.OPEN_OUTCRY_VENUE}
)
_VERIFIED_STATUSES = frozenset(
    {
        "independently_verified",
        "official_reference_verified",
        "officially_verified",
    }
)
_REPORT_ACTIVITIES = (
    ("sessions", ("sessions",)),
    ("holidays", ("holidays",)),
    ("expiry", ("expiry_dates",)),
    ("delivery", ("delivery",)),
    ("settlement", ("settlement",)),
)


@lru_cache(maxsize=1)
def discovery_registry():
    from .validation import validate_reference_data

    validate_reference_data()
    registry = MarketRegistry()
    root = files("commodex.core.calendar").joinpath("reference_data")

    for path in ("exchanges/definitions/discovery.json", "exchanges/definitions/providers.json",):
        payload = json.loads(
            root.joinpath(*path.split("/")).read_text(encoding="utf-8")
        )
        if (
            payload.get("schema_version") != "1.0"
            or payload.get("verification_status") != "unverified"
        ):
            raise ValueError("Unexpected discovery catalogue schema/status.")

        # Reuse the immutable ReferenceMetadata instance across all rows in this file.
        metadata = ReferenceMetadata(payload["source_id"])
        records = []
        append = records.append

        for row in payload["markets"]:
            kind = MarketType.from_wire(row["market_type"])
            market_id = row["market_id"]
            exchange_id = (
                "EXCHANGE." + market_id.split(".", 1)[1]
                if kind in _EXCHANGE_MARKET_TYPES
                else None
            )
            venue_id = (
                "VENUE." + market_id.split(".", 1)[1]
                if kind in _VENUE_MARKET_TYPES
                else None
            )
            append(
                MarketDefinition(
                    market_id,
                    row["name"],
                    kind,
                    metadata,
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
    # Build the result dict directly without an intermediate records tuple.
    return {
        item.market_id: dict(item.coverage)
        for item in state.markets
        if item.exchange_id == identity or item.market_id == exchange
    }


def get_product_coverage(product, *, registry):
    state = snapshot(registry)
    product_ids = tuple(
        item.product_id
        for item in state.products
        if item.product_id == product or item.native_code == product
    )
    # Fast path: skip scanning state.assignments if no matching products exist.
    if not product_ids:
        return {
            "products": (),
            "assignments": (),
            "discovered_only": True,
        }

    # Build the lookup set once instead of rebuilding it per assignment.
    id_set = frozenset(product_ids)
    return {
        "products": product_ids,
        "assignments": tuple(
            item
            for item in state.assignments
            if item.target_type == "product" and item.target_id in id_set
        ),
        "discovered_only": False,
    }


@lru_cache(maxsize=1)
def discovery_family_candidates():
    """Return bundled commodity family candidates, cached after first disk read."""
    data = json.loads(
        files("commodex.core.calendar")
        .joinpath("reference_data", "commodity_mappings", "family_candidates.json")
        .read_text(encoding="utf-8")
    )
    return tuple(data["families"])


@lru_cache(maxsize=1)
def _bundled_coverage_snapshot():
    """Parse and index static bundled coverage manifests once per process."""
    from .validation import validate_reference_data

    validate_reference_data()
    root = files("commodex.core.calendar").joinpath("reference_data")

    def read(path):
        return json.loads(root.joinpath(*path.split("/")).read_text(encoding="utf-8"))

    discovery = read("exchanges/definitions/discovery.json")["markets"]
    providers = read("exchanges/definitions/providers.json")["markets"]
    support = read("manifests/coverage.json")["support_table"]
    candidates = read("manifests/product_coverage_candidates.json")["products"]
    fixture = read("verification_cases/ice_brent_expiry.json")

    # Pre-index support rows by convention_id and pre-convert activities to frozensets.
    support_by_id: dict[str, list[tuple[dict, frozenset[str]]]] = {}
    evidence_activities: list[frozenset[str]] = []
    venues_verified: set[str] = set()
    products_verified: set[str] = set()
    unresolved_conflicts = 0

    for row in support:
        act_set = frozenset(row["activities"])
        cid = row["convention_id"]
        bucket = support_by_id.get(cid)
        if bucket is None:
            support_by_id[cid] = [(row, act_set)]
        else:
            bucket.append((row, act_set))

        status = row["verification_status"]
        if status in _VERIFIED_STATUSES:
            evidence_activities.append(act_set)
            vid = row.get("venue_id")
            if vid:
                venues_verified.add(vid)
            pid = row.get("product_id")
            if pid:
                products_verified.add(pid)
        elif status == "conflicting":
            unresolved_conflicts += 1

    def activity_count(*activities):
        return sum(not act_set.isdisjoint(activities) for act_set in evidence_activities)

    product_rows = []
    for product in candidates:
        # O(K) lookup via convention_id index instead of O(S * K) full scan.
        scopes = []
        for sid in product["support_ids"]:
            matched = support_by_id.get(sid)
            if matched:
                scopes.extend(matched)

        # Source-checked literal cases are deliberately labelled partial.
        activities = {}
        for activity, names in _REPORT_ACTIVITIES:
            rows = [row for row, act_set in scopes if not act_set.isdisjoint(names)]
            activities[activity] = (
                "verified"
                if any(row["verification_status"] in _VERIFIED_STATUSES for row in rows)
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
                "sources": tuple(row["source"] for row, _ in scopes),
                "limitations": tuple(row["limitations"] for row, _ in scopes),
            }
        )

    static_counts = {
        "venues_discovered": len(discovery),
        "providers_discovered": len(providers),
        "venues_verified": len(venues_verified),
        "products_discovered": len(candidates),
        "products_verified": len(products_verified),
        "session_schedules_verified": activity_count("sessions"),
        "holiday_calendars_verified": activity_count("holidays"),
        "expiry_rules_verified": activity_count("expiry_dates", "expiry"),
        "delivery_rules_verified": activity_count("delivery"),
        "settlement_rules_verified": activity_count("settlement"),
        "benchmark_schedules_verified": activity_count(
            "publication_schedule", "fixing"
        ),
        "historical_schedules_verified": activity_count("historical_amendments"),
        "unresolved_conflicts": unresolved_conflicts,
        "source_checked_expiry_cases": len(fixture["cases"])
        if fixture["verification_status"] == "source_checked"
        else 0,
    }
    return static_counts, tuple(product_rows)


def reference_coverage_report(*, registry=None):
    """Count published data, rather than treating engine support as verification.

    A source-checked expiry case is not a verified trading calendar. Supplied
    registry definitions are counted separately from bundled release evidence.
    """
    static_counts, product_support = _bundled_coverage_snapshot()
    state = state_or_discovery(registry)

    # Single pass over state.products to count both implemented venues and products.
    venues_impl = set()
    products_impl = set()
    for p in state.products:
        venues_impl.add(p.market_id)
        products_impl.add(p.product_id)

    mic_verified = {
        row["mic"]
        for row in state.mics
        if row.metadata.verification_status.value in _VERIFIED_STATUSES
    }

    # Build a fresh counters dict preserving the exact original key order.
    counters = {
        "venues_discovered": static_counts["venues_discovered"],
        "providers_discovered": static_counts["providers_discovered"],
        "venues_implemented": len(venues_impl),
        "venues_verified": static_counts["venues_verified"],
        "products_discovered": static_counts["products_discovered"],
        "products_implemented": len(products_impl),
        "products_verified": static_counts["products_verified"],
        "mic_assignments_verified": len(mic_verified),
        "session_schedules_verified": static_counts["session_schedules_verified"],
        "holiday_calendars_verified": static_counts["holiday_calendars_verified"],
        "expiry_rules_verified": static_counts["expiry_rules_verified"],
        "delivery_rules_verified": static_counts["delivery_rules_verified"],
        "settlement_rules_verified": static_counts["settlement_rules_verified"],
        "benchmark_schedules_verified": static_counts["benchmark_schedules_verified"],
        "historical_schedules_verified": static_counts["historical_schedules_verified"],
        "unresolved_conflicts": static_counts["unresolved_conflicts"],
        "source_checked_expiry_cases": static_counts["source_checked_expiry_cases"],
    }
    return {
        "schema_version": "1.0",
        "counts": counters,
        "product_support": product_support,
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