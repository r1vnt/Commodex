"""Effective product-group inheritance over the common append-only rule ledger.

Precedence: exchange -> segment -> ancestor groups -> product -> contract.
Same-level source conflicts are rejected by ReferenceLedger, never by import order.
"""

from dataclasses import dataclass, field
from types import MappingProxyType

from ..exceptions import ConflictingOverrideError, HistoricalDataUnavailableError
from ..reference import ReferenceLedger
from .identifiers import ProductGroupID as ProductGroupId
from .identifiers import validate_identifier

ACTIVITIES = (
    "trading_calendar",
    "settlement_calendar",
    "session_template",
    "expiry_rule",
    "delivery_convention",
    "contract_cycle",
)


def _defaults(values):
    from collections.abc import Mapping

    if not isinstance(values, Mapping):
        raise TypeError("Group defaults require a mapping.")
    for key, value in values.items():
        if key not in ACTIVITIES:
            raise ValueError("Unknown product-group activity.")
        validate_identifier(value)
    return MappingProxyType(dict(values))


@dataclass(frozen=True, slots=True)
class ProductGroup:
    group_id: str
    name: str
    parent_id: str | None
    defaults: object

    def __post_init__(self):
        validate_identifier(self.group_id)
        if type(self.name) is not str or not self.name.strip():
            raise ValueError("Groups require a nonempty name.")
        if self.parent_id is not None:
            validate_identifier(self.parent_id)
        object.__setattr__(self, "defaults", _defaults(self.defaults))


@dataclass(frozen=True, slots=True)
class ProductGroupMembership:
    product_id: str
    group_id: str | None

    def __post_init__(self):
        validate_identifier(self.product_id)
        if self.group_id is not None:
            validate_identifier(self.group_id)


@dataclass(frozen=True, slots=True)
class ProductGroupCalendarDefaults:
    values: object
    source_records: tuple
    as_of: object = None
    recorded_as_of: object = None
    is_projected: bool = False
    warnings: tuple = ()

    def __post_init__(self):
        object.__setattr__(self, "values", _defaults(self.values))
        object.__setattr__(self, "source_records", tuple(self.source_records))
        object.__setattr__(self, "warnings", tuple(self.warnings))
        if type(self.is_projected) is not bool:
            raise TypeError("Projection flags must be Boolean.")
        from .types import stamp

        for attribute in ("as_of", "recorded_as_of"):
            object.__setattr__(self, attribute, stamp(getattr(self, attribute)))


@dataclass(frozen=True, slots=True)
class ProductGroupRegistry:
    ledger: ReferenceLedger = field(default_factory=ReferenceLedger)

    def __post_init__(self):
        if not isinstance(self.ledger, ReferenceLedger):
            raise TypeError("Groups require an immutable ReferenceLedger.")

    def register(self, *records):
        return ProductGroupRegistry(self.ledger.append(*records))

    def _get(self, identifier, on_date, query):
        validate_identifier(identifier)
        return self.ledger.lookup(
            identifier, applicability={"calendar_date": on_date}, **query
        )

    def get_group(self, group_id, on_date, **query):
        value = self._get(group_id, on_date, query).value
        return ProductGroup(
            group_id, value["name"], value.get("parent_id"), value.get("defaults", {})
        )

    def resolve_defaults(
        self,
        product_id,
        on_date,
        *,
        exchange_id=None,
        segment_id=None,
        contract_id=None,
        **query,
    ):
        product = self._get(product_id, on_date, query)
        entities = set(self.ledger.list_entities())
        chain = []
        active = set()

        def group(identifier):
            if identifier in active or len(active) >= 32:
                raise ConflictingOverrideError(
                    "Circular or oversized product-group hierarchy."
                )
            active.add(identifier)
            record = self._get(identifier, on_date, query)
            if record.value.get("parent_id"):
                group(record.value["parent_id"])
            chain.append(record)
            active.remove(identifier)

        for identifier in (exchange_id, segment_id):
            if identifier is not None and identifier in entities:
                chain.append(self._get(identifier, on_date, query))
        if product.value.get("group_id"):
            group(product.value["group_id"])
        chain.append(product)
        if contract_id is not None and contract_id in entities:
            chain.append(self._get(contract_id, on_date, query))
        values = {}
        records = []
        warnings = []
        for result in chain:
            defaults = _defaults(result.value.get("defaults", {}))
            values.update(defaults)
            records.extend(result.records)
            warnings.extend(result.warnings)
        return ProductGroupCalendarDefaults(
            values,
            tuple(records),
            product.as_of,
            product.recorded_as_of,
            any(result.is_projected for result in chain),
            tuple(sorted(set(warnings))),
        )

    def resolve(self, activity, *args, **query):
        if activity not in ACTIVITIES:
            raise ValueError("Unknown product-group activity.")
        result = self.resolve_defaults(*args, **query)
        if activity not in result.values:
            raise HistoricalDataUnavailableError(
                "No explicit inherited convention for " + activity
            )
        return result.values[activity]

    def resolve_trading_calendar(self, *args, **query):
        return self.resolve("trading_calendar", *args, **query)

    def resolve_settlement_calendar(self, *args, **query):
        return self.resolve("settlement_calendar", *args, **query)

    def resolve_session_template(self, *args, **query):
        return self.resolve("session_template", *args, **query)

    def resolve_expiry_rule(self, *args, **query):
        return self.resolve("expiry_rule", *args, **query)

    def resolve_delivery_convention(self, *args, **query):
        return self.resolve("delivery_convention", *args, **query)

    def resolve_contract_cycle(self, *args, **query):
        return self.resolve("contract_cycle", *args, **query)


__all__ = (
    "ProductGroup",
    "ProductGroupCalendarDefaults",
    "ProductGroupId",
    "ProductGroupMembership",
    "ProductGroupRegistry",
)
