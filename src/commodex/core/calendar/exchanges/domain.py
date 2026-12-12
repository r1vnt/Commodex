"""Exchange family facades reuse the existing identity and product resolvers."""

import json
from dataclasses import dataclass, replace
from functools import lru_cache
from importlib.resources import files

from .coverage import state_or_discovery
from .registry import MissingMarketCalendarError


@lru_cache(maxsize=1)
def _groups():
    from .validation import validate_reference_data

    validate_reference_data()
    data = json.loads(
        files("commodex.core.calendar")
        .joinpath("reference_data", "exchanges", "definitions", "domain_facades.json")
        .read_text(encoding="utf-8")
    )
    if data["schema_version"] != "1.0":
        raise ValueError("Unknown domain-facade schema.")
    return {key: tuple(values) for key, values in data["groups"].items()}


def list_regional_exchanges(region, *, registry=None):
    from ..exchange_calendars import list_exchanges

    return tuple(
        row for row in list_exchanges(registry=registry) if row.region == region
    )


@dataclass(frozen=True, slots=True)
class ExchangeDomain:
    domain_id: str

    def list_exchanges(self, *, registry=None):
        ids = _groups()[self.domain_id]
        return tuple(
            row for row in state_or_discovery(registry).markets if row.market_id in ids
        )

    def list_products(self, *, registry):
        markets = {row.market_id for row in self.list_exchanges(registry=registry)}
        return tuple(
            row
            for row in state_or_discovery(registry).products
            if row.market_id in markets
        )

    def get_product_calendar(self, product, *, registry, **query):
        from ..exchange_calendars import get_product_calendar

        rows = [
            row
            for row in self.list_products(registry=registry)
            if product in (row.product_id, row.native_code)
        ]
        if len({row.product_id for row in rows}) != 1:
            raise MissingMarketCalendarError(
                "An explicit product mapping within this exchange family is required."
            )
        return replace(
            get_product_calendar(product, registry=registry, **query),
            allowed_market_ids=_groups()[self.domain_id],
        )

    def get_session(self, product, trade_date, *, registry, as_of, **query):
        return self.get_product_calendar(
            product, registry=registry, as_of=as_of, **query
        ).session_for_date(trade_date)

    def get_activity_calendar(
        self, product, on_date, *, activity, registry, as_of, strict=True
    ):
        from ..exchange_calendars import _assigned_calendar
        from .registry import select_record

        state = state_or_discovery(registry)
        rows = []
        identities = {
            row.product_id
            for row in state.products
            if product in (row.product_id, row.native_code)
        }
        for identity in identities:
            try:
                row = select_record(
                    tuple(p for p in state.products if p.product_id == identity),
                    on_date,
                    as_of,
                    strict=strict,
                )
            except MissingMarketCalendarError:
                continue
            if row.market_id in _groups()[self.domain_id] and product in (
                row.product_id,
                row.native_code,
            ):
                rows.append(row)
        if len(rows) != 1:
            raise MissingMarketCalendarError(
                "Activity requires a uniquely mapped effective product within this family."
            )
        return _assigned_calendar(
            "product",
            rows[0].product_id,
            registry=registry,
            on_date=on_date,
            activity=activity,
            as_of=as_of,
            strict=strict,
        )
