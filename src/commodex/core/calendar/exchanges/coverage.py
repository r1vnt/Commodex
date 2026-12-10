"""Discovery reference loading and coverage reports; no fabricated market hours."""
from functools import lru_cache
from importlib.resources import files
import json

from .types import MarketDefinition, ReferenceMetadata
from .classifications import MarketType, CoverageState
from .registry import MarketRegistry, snapshot


@lru_cache(maxsize=1)
def discovery_registry():
    from .validation import validate_reference_data
    validate_reference_data()
    registry = MarketRegistry()
    for path in ('exchanges/definitions/discovery.json', 'exchanges/definitions/providers.json'):
        payload = json.loads(files('commodex.core.calendar').joinpath('reference_data', *path.split('/')).read_text(encoding='utf-8'))
        if payload.get('schema_version') != '1.0' or payload.get('verification_status') != 'unverified': raise ValueError('Unexpected discovery catalogue schema/status.')
        records = []
        for row in payload['markets']:
            kind = MarketType.from_wire(row['market_type'])
            exchange_id = 'EXCHANGE.' + row['market_id'].split('.', 1)[1] if kind in (MarketType.FUTURES_EXCHANGE, MarketType.OPTIONS_EXCHANGE, MarketType.HISTORICAL_VENUE) else None
            venue_id = 'VENUE.' + row['market_id'].split('.', 1)[1] if kind in (MarketType.ELECTRONIC_VENUE, MarketType.OPEN_OUTCRY_VENUE) else None
            records.append(MarketDefinition(row['market_id'], row['name'], kind, ReferenceMetadata(payload['source_id']),
                region=row['region'], priority=row['priority'], commodity_families=tuple(row['commodity_families']), aliases=tuple(row.get('aliases', ())),
                roles=tuple(row.get('roles', ())), exchange_id=exchange_id, venue_id=venue_id, coverage=row['coverage']))
        registry.register_many(records)
    return registry.snapshot()


def state_or_discovery(registry=None): return discovery_registry() if registry is None else snapshot(registry)


def get_exchange_coverage(exchange, *, registry=None):
    state = state_or_discovery(registry)
    from .base import resolve_identity
    identity = resolve_identity(state, exchange, 'exchange_id')
    records = tuple(item for item in state.markets if item.exchange_id == identity or item.market_id == exchange)
    return {item.market_id: dict(item.coverage) for item in records}


def get_product_coverage(product, *, registry):
    state = snapshot(registry)
    products = tuple(item for item in state.products if item.product_id == product or item.native_code == product)
    return {'products': tuple(item.product_id for item in products), 'assignments': tuple(item for item in state.assignments if item.target_type == 'product' and item.target_id in {p.product_id for p in products}),
        'discovered_only': not products}


def discovery_family_candidates():
    data = json.loads(files('commodex.core.calendar').joinpath('reference_data', 'commodity_mappings', 'family_candidates.json').read_text(encoding='utf-8'))
    return tuple(data['families'])


__all__ = ('discovery_registry', 'state_or_discovery', 'get_exchange_coverage', 'get_product_coverage', 'discovery_family_candidates')
