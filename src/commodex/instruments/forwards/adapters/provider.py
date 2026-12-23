"""A point-in-time provider over caller-supplied forward records.

``ForwardRecordProvider`` implements the section 23 provider protocols
(trades, confirmed terms, clearing records, deliveries, nominations,
elections, forwards and curve identifiers) from adapted records. A record
is visible only once it is available at the context's knowledge time, so
resolving "as of" a past date never sees later records.
"""

from __future__ import annotations

from collections import defaultdict
from types import MappingProxyType

from ..exceptions import (
    ConflictingForwardRecordError,
    MissingForwardInputError,
    MissingForwardReferenceError,
)
from .nomination_records import nomination_states
from .records import ForwardRecord, adapt_record

__all__ = ["ForwardRecordProvider"]

_FORWARDS = ("forward_contract", "etrm_record", "otc_confirmation")


def _iid(record: ForwardRecord):
    return str(record.instrument_id) if record.instrument_id is not None else None


class ForwardRecordProvider:
    """Immutable, point-in-time views over adapted records (or raw record mappings)."""

    def __init__(self, records):
        groups = defaultdict(list)
        for item in records:
            record = item if isinstance(item, ForwardRecord) else adapt_record(item)
            kind = record.record_type
            if kind in ("forward_trade", "broker_record"):
                key = str(record.value.trade_id)
            elif kind == "clearing_record":
                for instrument_id in sorted(record.value.instrument_ids):
                    groups["clearing_record", instrument_id].append(record)
                continue
            else:
                key = _iid(record)
            groups[kind, key].append(record)
        self._index = MappingProxyType({key: tuple(sorted(items, key=lambda r: r.available_at))
                                        for key, items in groups.items()})

    # -- helpers ---------------------------------------------------------------------------------------------------
    @staticmethod
    def _cutoff(context):
        as_of = getattr(context, "as_of", None)
        if as_of is None:
            raise MissingForwardInputError("Supply a knowledge time (context.as_of) to read forward records")
        return getattr(as_of, "value", as_of)

    def _visible(self, kind, key, context) -> tuple[ForwardRecord, ...]:
        cutoff = self._cutoff(context)
        return tuple(r for r in self._index.get((kind, str(key) if key is not None else None), ())
                     if r.available_at <= cutoff)

    def _latest(self, kinds, key, context):
        found = [r for kind in kinds for r in self._visible(kind, key, context)]
        return max(found, key=lambda r: r.available_at).value if found else None

    # -- section 23 provider protocols ------------------------------------------------------------------------------
    def get_trade(self, trade_id, *, context):
        found = self._visible("forward_trade", trade_id, context) + self._visible("broker_record", trade_id, context)
        if not found:
            raise MissingForwardReferenceError(f"Trade {trade_id} is not available at the knowledge time")
        terms = [_trade_terms(r.value) for r in found]
        differing = sorted({name for other in terms[1:] for name in other if other[name] != terms[0][name]})
        if differing:
            sources = ", ".join(f"{r.record_type}:{r.source_id}" for r in found)
            raise ConflictingForwardRecordError(
                f"Trade {trade_id} is reported with different {', '.join(differing)} by {sources}")
        return found[-1].value

    def trade_records(self, trade_id, *, context) -> tuple[ForwardRecord, ...]:
        """Every record of a trade known at the knowledge time (bookings and broker records), oldest first."""
        return tuple(sorted(self._visible("forward_trade", trade_id, context)
                            + self._visible("broker_record", trade_id, context), key=lambda r: r.available_at))

    def get_forward(self, instrument_id, *, context):
        contract = self._latest(_FORWARDS[:2], instrument_id, context)
        if contract is None:
            raise MissingForwardReferenceError(f"Forward {instrument_id} is not available at the knowledge time")
        return contract.instrument

    def get_confirmed_terms(self, instrument_id, *, context):
        confirmed = self._latest(("otc_confirmation",), instrument_id, context)
        return confirmed.instrument if confirmed is not None else None

    def get_clearing_record(self, instrument_id, *, context):
        return self._latest(("clearing_record",), instrument_id, context)

    def get_delivery_records(self, instrument, *, context):
        return tuple(r.value for r in self._visible("delivery_record", instrument.instrument_id, context))

    def get_nominations(self, instrument, *, context):
        return nomination_states(r.value for r in self._visible("nomination_record", instrument.instrument_id,
                                                                context))

    def get_elections(self, instrument, *, context):
        found = self._visible("forward_election", instrument.instrument_id, context)
        return max(found, key=lambda r: r.value[1]).value[2] if found else None

    def get_delivery_schedule(self, instrument_id, *, context):
        found = self._latest(("delivery_schedule",), instrument_id, context)
        return found[1] if found is not None else None

    def get_curve_assignment(self, instrument_id, *, context):
        """The latest curve identifiers for an instrument (values are never supplied here)."""
        found = self._latest(("curve_assignment",), instrument_id, context)
        return found[2] if found is not None else None

    def get_amendments(self, instrument_id, *, context):
        return tuple(r.value for r in self._visible("forward_amendment", instrument_id, context))


def _trade_terms(trade) -> dict:
    """What a trade commits each side to. Booking metadata and how it was executed
    (an internal booking versus the broker's record of the same trade) are left out."""
    from ..fingerprinting import economic_identity

    return {"party": trade.party, "counterparty": trade.counterparty, "direction": trade.direction,
            "quantity": trade.quantity, "execution_price": trade.execution_price, "executed_at": trade.executed_at,
            "instrument": economic_identity(trade.instrument)}

