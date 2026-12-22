"""Immutable, point-in-time views over caller-supplied records."""

from collections import defaultdict
from types import MappingProxyType

from ..exceptions import MissingSpotInputError, SpotValidationError
from .records import SpotRecord, adapt_record


class SpotRecordProvider:
    """A local provider for evidence, executions, awards and scoped conventions."""

    def __init__(self, records):
        groups = defaultdict(list)
        for item in records:
            record = item if isinstance(item, SpotRecord) else adapt_record(item)
            value = record.value
            kind = record.record_type
            if kind == "spot_trade":
                key = value.trade_id
            elif kind == "auction_result":
                key = value.auction_id
            elif kind == "spot_convention":
                key = value.contract_id
            elif kind in ("delivery_record", "inspection_record", "measurement_record", "registry_transfer"):
                key = record.instrument_id
            else:
                raise SpotValidationError(f"{kind} is a definition, not a provider record")
            groups[kind, key].append(record)
        self._index = MappingProxyType({key: tuple(sorted(items, key=lambda r: r.available_at))
                                        for key, items in groups.items()})

    def _eligible(self, kind, key, context):
        if context.as_of is None:
            raise MissingSpotInputError("Supply a knowledge cutoff for spot records")
        cutoff = context.as_of.value
        if kind in ("measurement_record", "registry_transfer"):
            for view in (context.observation_context, context.observation_snapshot):
                if view is not None and view.as_of is not None:
                    cutoff = min(cutoff, view.as_of)
        return tuple(r.value for r in self._index.get((kind, key), ()) if r.available_at <= cutoff)

    def _one(self, kind, key, context):
        values = self._eligible(kind, key, context)
        if len(values) > 1:
            raise SpotValidationError(f"Ambiguous {kind} identifier")
        return values[0] if values else None

    def get_trade(self, trade_id, *, context):
        value = self._one("spot_trade", trade_id, context)
        if value is None:
            raise MissingSpotInputError("Trade unavailable at cutoff")
        return value

    def get_auction_result(self, auction_id, *, context):
        return self._one("auction_result", auction_id, context)

    def get_conventions(self, instrument, *, context):
        return self._eligible("spot_convention", instrument.contract_id, context)

    def get_measurements(self, instrument, *, context):
        return self._eligible("measurement_record", instrument.instrument_id, context)

    def get_inspections(self, instrument, *, context):
        return self._eligible("inspection_record", instrument.instrument_id, context)

    def get_delivery_records(self, instrument, *, context):
        return self._eligible("delivery_record", instrument.instrument_id, context)

    def get_registry_transfers(self, instrument, *, context):
        return self._eligible("registry_transfer", instrument.instrument_id, context)
