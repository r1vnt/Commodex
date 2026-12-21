"""Versioned spot result interchange using Core's bounded Calendar document format.

Only frozen records and enums declared by the listed model modules are eligible.
Payloads cannot choose modules to import. Derived views are rebuilt without providers.
"""

from collections.abc import Mapping
from dataclasses import fields, is_dataclass
from enum import Enum
from functools import wraps
from types import MappingProxyType

from ...core.calendar import serialisation as calendar
from ...core.conventions import types as convention_types
from ...core.conventions.delivery import enums as delivery_enums
from ...core.conventions.settlement import physical
from ...core.units.registry import Quantity, quantity_from_dict, quantity_to_dict
from ...core.units.types import PhysicalQuantity
from ..base import context, contract, enums as base_enums, references as base_refs, terms as base_terms, types
from ..cashflows import money, serialisation as flows
from ..cashflows.base import CashFlow
from ..cashflows.schedules import base as schedules, payment_dates
from ..cashflows.settlement import allocation, events, reconciliation
from ..lifecycle import types as lifecycle_types, enums as lifecycle_enums
from ..lifecycle.delivery import base as progress, inspection, types as delivery_types
from ..observables import enums as observation_enums, resolution, types as observations
from ..observables.quantities import types as measurements
from ..specifications import _common, enums as specification_enums
from ..specifications.quantity import minimum_delivery
from . import base, contracts, conventions, delivery, dependencies, enums, references, requirements, settlement, terms
from .quantities import measurement
from .resolution import quantities, trade_date
from .results import diagnostics, pricing_result, resolved_spot
from . import versioning
from .delivery import failures
from .exceptions import SpotSerialisationError
from ..payoffs.results import monetary

_ROOTS = (
    resolved_spot.ResolvedSpotInstrument, base.SpotInstrument, base.SpotTrade, base.SpotProduct,
    contracts.SpotContract, versioning.SpotContractHistory, types.InstrumentTerms,
    terms.SpotPricingTerms, terms.QuantityTerms, terms.SpotDeliveryTerms, terms.SpotPaymentTerms,
    terms.SpotSettlementTerms, conventions.SpotConvention, conventions.SpotConventions,
)
_MODELS = (
    base, contracts, conventions, delivery, dependencies, enums, references, requirements, settlement, terms,
    measurement, quantities, trade_date, diagnostics, pricing_result, resolved_spot, context, contract,
    base_enums, base_refs, base_terms, types, money, schedules, payment_dates, allocation, events,
    reconciliation, lifecycle_types, lifecycle_enums, progress, inspection, delivery_types,
    observation_enums, resolution, observations, measurements, _common, specification_enums,
    minimum_delivery, convention_types, delivery_enums, physical, versioning, failures, monetary,
)
_RECORDS = {
    cls.__module__ + "." + cls.__qualname__: cls
    for module in _MODELS for cls in vars(module).values()
    if isinstance(cls, type) and cls.__module__.startswith("commodex.")
    and not cls.__module__.startswith("commodex.core.calendar.")
    and not cls.__name__.endswith("Context")
    and (issubclass(cls, Enum) or (is_dataclass(cls) and cls.__dataclass_params__.frozen))
}


def _pack(value):
    if isinstance(value, CashFlow):
        return ("cashflow", flows.cashflow_to_json(value))
    if isinstance(value, Quantity):
        return ("measurement", quantity_to_dict(value))
    if isinstance(value, PhysicalQuantity):
        return ("quantity", quantity_to_dict(value.quantity), value.location, value.commodity_id)
    cls = type(value)
    tag = cls.__module__ + "." + cls.__qualname__
    if tag in _RECORDS:
        if isinstance(value, Enum):
            return ("enum", tag, value.value)
        return ("record", tag, {f.name: _pack(getattr(value, f.name)) for f in fields(value) if f.init})
    if isinstance(value, str) and not isinstance(value, Enum):
        return str(value)
    if isinstance(value, Mapping):
        if not all(isinstance(k, str) for k in value):
            raise TypeError("Expected text keys in spot result")
        return {str(k): _pack(v) for k, v in value.items()}
    if isinstance(value, (tuple, list)):
        return ("sequence", tuple(_pack(v) for v in value))
    if isinstance(value, frozenset):
        return ("set", frozenset(_pack(v) for v in value))
    return value


def _unpack(value):
    if isinstance(value, Mapping):
        return MappingProxyType({k: _unpack(v) for k, v in value.items()})
    if not isinstance(value, tuple):
        return value
    match value:
        case ("cashflow", data):
            return flows.cashflow_from_json(data)
        case ("measurement", data):
            return quantity_from_dict(dict(data))
        case ("quantity", data, location, commodity):
            return PhysicalQuantity(quantity_from_dict(dict(data)), location=location, commodity_id=commodity)
        case ("sequence", items):
            return tuple(map(_unpack, items))
        case ("set", items):
            return frozenset(map(_unpack, items))
        case ("enum", tag, raw) if tag in _RECORDS and issubclass(_RECORDS[tag], Enum):
            return _RECORDS[tag](raw)
        case ("record", tag, data) if tag in _RECORDS and is_dataclass(_RECORDS[tag]):
            cls = _RECORDS[tag]
            if set(data) != {f.name for f in fields(cls) if f.init}:
                raise ValueError(f"Incorrect fields for {tag}")
            return cls(**_unpack(data))
    raise ValueError("Unknown spot result record")


def _document(result):
    if type(result) not in _ROOTS:
        raise TypeError("Unsupported spot document type")
    return versioning.SCHEMA_VERSION, _pack(result), _pack(getattr(result, "diagnostics", ()))


def _restore(document):
    document = versioning.migrate_document(document)
    result = _unpack(document[1])
    if type(result) not in _ROOTS:
        raise ValueError("Unsupported spot document type")
    if getattr(result, "diagnostics", ()) != _unpack(document[2]):
        raise ValueError("Diagnostics do not match the supplied determinations")
    return result


def _boundary(fn):
    @wraps(fn)
    def checked(*args, **kwargs):
        try:
            return fn(*args, **kwargs)
        except SpotSerialisationError:
            raise
        except Exception as exc:
            raise SpotSerialisationError(f"{fn.__name__} failed ({exc})") from exc
    return checked


@_boundary
def to_dict(result):
    return calendar.to_dict(_document(result))


@_boundary
def from_dict(payload):
    return _restore(calendar.from_dict(payload))


@_boundary
def to_json(result):
    return calendar.dumps(_document(result))


@_boundary
def from_json(text):
    return _restore(calendar.loads(text))


@_boundary
def migrate_payload(payload):
    return to_dict(from_dict(payload))
