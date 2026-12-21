"""Instance-local spot definitions and trusted implementations.

Keys are (namespace, kind, identifier, version). Version labels are opaque.
An unpinned lookup must identify a unique applicable entry.
"""

from dataclasses import dataclass
from datetime import date, datetime
from enum import StrEnum
from threading import RLock

from ...core.calendar.types import UTCTimestamp
from ...core.conventions.types import EffectivePeriod
from ..base.terms import PricingTerms, QuantityTerms
from ..specifications.identifiers import _text
from .conventions import SpotConvention
from .enums import CommoditySector, DeliveryMechanism, SettlementMethod, SpotContractType, SpotSector
from .exceptions import DuplicateSpotRegistrationError, MissingSpotInputError, SpotResolutionError, SpotValidationError
from .protocols import SpotProductProtocol, SpotResolver
from .terms import SpotDeliveryTerms, SpotSettlementTerms


class SpotEntryKind(StrEnum):
    FAMILY = "family"
    PRODUCT = "product"
    CONVENTION = "convention"
    DELIVERY = "delivery"
    PRICING = "pricing"
    QUANTITY = "quantity"
    SETTLEMENT = "settlement"
    RESOLVER = "resolver"
    GENERATOR = "generator"
    EXTENSION = "extension"


class DuplicatePolicy(StrEnum):
    ERROR = "error"
    KEEP = "keep"
    REPLACE = "replace"


DuplicateSpotEntryError = DuplicateSpotRegistrationError


@dataclass(frozen=True, slots=True, kw_only=True)
class SpotFamily:
    """Classification defaults shared across individual grades and products."""

    family_id: str
    sector: SpotSector
    contract_type: SpotContractType = SpotContractType.PHYSICAL

    def __post_init__(self):
        object.__setattr__(self, "family_id", _text(self.family_id, "family_id"))
        if self.sector != "industrial":
            object.__setattr__(self, "sector", CommoditySector(self.sector))
        object.__setattr__(self, "contract_type", SpotContractType(self.contract_type))


@dataclass(frozen=True, slots=True, kw_only=True)
class SpotRegistryEntry:
    namespace: str
    kind: SpotEntryKind
    identifier: str
    version: str
    value: object
    period: EffectivePeriod

    @property
    def key(self):
        return self.namespace, self.kind, self.identifier, self.version

    def applies(self, day: date | None, as_of: datetime | UTCTimestamp | None) -> bool:
        if day is not None and not self.period.contains(day):
            return False
        if self.kind == SpotEntryKind.CONVENTION:
            cutoff = as_of.value if isinstance(as_of, UTCTimestamp) else as_of
            if cutoff is not None:
                cutoff = UTCTimestamp(cutoff).value
            for stamp in (self.value.published_at, self.value.recorded_at):
                if stamp is not None and (cutoff is None or UTCTimestamp(stamp).value > cutoff):
                    return False
        return True


_TYPES = {
    SpotEntryKind.FAMILY: SpotFamily,
    SpotEntryKind.PRODUCT: SpotProductProtocol,
    SpotEntryKind.CONVENTION: SpotConvention,
    SpotEntryKind.DELIVERY: (DeliveryMechanism, SpotDeliveryTerms),
    SpotEntryKind.PRICING: PricingTerms,
    SpotEntryKind.QUANTITY: QuantityTerms,
    SpotEntryKind.SETTLEMENT: (SettlementMethod, SpotSettlementTerms),
    SpotEntryKind.RESOLVER: SpotResolver,
}


def _validate(kind, identifier, value):
    if value is None:
        raise SpotValidationError("A registry entry requires a value")
    if kind == SpotEntryKind.GENERATOR:
        if not callable(value):
            raise SpotValidationError("A generator must be callable")
    elif kind in _TYPES:
        if kind in (SpotEntryKind.PRICING, SpotEntryKind.QUANTITY, SpotEntryKind.DELIVERY,
                    SpotEntryKind.SETTLEMENT) and callable(value):
            return  # Trusted term builders are retrieved without being executed.
        if isinstance(value, type) or not isinstance(value, _TYPES[kind]):
            raise SpotValidationError(f"Invalid {kind} entry")
    identity = {SpotEntryKind.FAMILY: "family_id", SpotEntryKind.PRODUCT: "product_id",
                SpotEntryKind.CONVENTION: "convention_id"}.get(kind)
    if identity and getattr(value, identity) != identifier:
        raise SpotValidationError(f"Registry identifier must match {identity}")


class SpotRegistry:
    """Thread-safe registry. Use a separate default namespace per convention provider."""

    def __init__(self, *, namespace="spot"):
        self._namespace = _text(namespace, "namespace")
        self._entries: dict[tuple[str, SpotEntryKind, str], dict[str, SpotRegistryEntry]] = {}
        self._lock = RLock()

    def _scope(self, namespace):
        return self._namespace if namespace is None else _text(namespace, "namespace")

    def register(self, kind, identifier, value, *, namespace=None, version=None,
                 effective_from=None, effective_to=None, on_duplicate=DuplicatePolicy.ERROR):
        kind = SpotEntryKind(kind)
        identifier = _text(identifier, "identifier")
        policy = DuplicatePolicy(on_duplicate)
        _validate(kind, identifier, value)
        if kind == SpotEntryKind.CONVENTION:
            if (version not in (None, value.version) or effective_from not in (None, value.effective_from)
                    or effective_to not in (None, value.effective_to)):
                raise SpotValidationError("Registry metadata conflicts with the convention")
            version, effective_from, effective_to = value.version, value.effective_from, value.effective_to
        entry = SpotRegistryEntry(
            namespace=self._scope(namespace), kind=kind, identifier=identifier, value=value,
            version="1" if version is None else _text(version, "version"),
            period=EffectivePeriod(start=effective_from, end=effective_to),
        )
        with self._lock:
            versions = self._entries.setdefault(entry.key[:3], {})
            previous = versions.get(entry.version)
            if previous is not None:
                if policy == DuplicatePolicy.ERROR:
                    raise DuplicateSpotEntryError(f"Duplicate spot registration {entry.key}")
                if policy == DuplicatePolicy.KEEP:
                    return previous
            versions[entry.version] = entry
        return entry

    def register_product(self, product: SpotProductProtocol, **options):
        return self.register(SpotEntryKind.PRODUCT, product.product_id, product, **options)

    def register_family(self, family: SpotFamily, **options):
        return self.register(SpotEntryKind.FAMILY, family.family_id, family, **options)

    def register_convention(self, convention: SpotConvention, **options):
        return self.register(SpotEntryKind.CONVENTION, convention.convention_id, convention, **options)

    def list_entries(self, kind=None, *, namespace=None):
        scope = self._scope(namespace)
        kind = SpotEntryKind(kind) if kind is not None else None
        with self._lock:
            return tuple(versions[version] for key, versions in sorted(self._entries.items())
                         if key[0] == scope and (kind is None or key[1] == kind)
                         for version in sorted(versions))

    def resolve_entry(self, kind, identifier, *, namespace=None, version=None, effective_date=None, as_of=None):
        kind, identifier = SpotEntryKind(kind), _text(identifier, "identifier")
        scope = self._scope(namespace)
        with self._lock:
            versions = self._entries.get((scope, kind, identifier), {})
            if version is None:
                candidates = tuple(versions.values())
            else:
                entry = versions.get(_text(version, "version"))
                candidates = (entry,) if entry else ()
        matches = [entry for entry in candidates if entry.applies(effective_date, as_of)]
        if not matches:
            raise MissingSpotInputError(f"No eligible {kind} for {scope}:{identifier}")
        if len(matches) > 1:
            raise SpotResolutionError(f"Ambiguous {kind} for {scope}:{identifier}, specify a version")
        return matches[0]

    def get(self, kind, identifier, **selection):
        return self.resolve_entry(kind, identifier, **selection).value

    def unregister(self, kind, identifier, *, version, namespace=None):
        key = self._scope(namespace), SpotEntryKind(kind), _text(identifier, "identifier"), _text(version, "version")
        with self._lock:
            try:
                versions = self._entries[key[:3]]
                removed = versions.pop(key[3])
                if not versions:
                    del self._entries[key[:3]]
                return removed
            except KeyError as exc:
                raise MissingSpotInputError(f"Unknown spot registration {key}") from exc

    def get_conventions(self, instrument, *, context) -> tuple[SpotConvention, ...]:
        """Supply candidates to Spot's existing market and contract precedence rules."""
        return tuple(entry.value for entry in self.list_entries(SpotEntryKind.CONVENTION)
                     if entry.applies(instrument.trade_date, context.as_of))
