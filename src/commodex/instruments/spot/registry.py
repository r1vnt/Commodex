"""Instance-local spot definitions and trusted implementations.

Keys are (namespace, kind, identifier, version). Version labels are opaque.
An unpinned lookup must identify a unique applicable entry.
"""

from dataclasses import dataclass
from datetime import date, datetime
from enum import StrEnum

from ...core.calendar.types import UTCTimestamp
from ..base.support.registry import DuplicatePolicy, InstrumentRegistry, RegistryEntry  # noqa: F401 - re-exported
from ..base.terms import PricingTerms, QuantityTerms
from ..specifications.identifiers import _text
from .conventions import SpotConvention
from .enums import (
    CommoditySector,
    DeliveryMechanism,
    SettlementMethod,
    SpotContractType,
    SpotSector,
)
from .exceptions import (
    DuplicateSpotRegistrationError,
    MissingSpotInputError,
    SpotResolutionError,
    SpotValidationError,
)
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
class SpotRegistryEntry(RegistryEntry):
    """A registry entry; conventions also need to have been published by the knowledge cutoff."""

    def applies(self, day: date | None, as_of: datetime | UTCTimestamp | None = None) -> bool:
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


class SpotRegistry(InstrumentRegistry):
    """Thread-safe registry. Use a separate default namespace per convention provider.

    The registry machinery is the shared
    :class:`~commodex.instruments.base.support.InstrumentRegistry`; Spot
    supplies its entry kinds, value checks and the knowledge-cutoff rule for
    conventions.
    """

    entry_kinds = SpotEntryKind
    default_namespace = "spot"
    entry_class = SpotRegistryEntry
    validation_error = SpotValidationError
    duplicate_error = DuplicateSpotEntryError
    missing_error = MissingSpotInputError
    ambiguous_error = SpotResolutionError
    replace_needs_override = False

    def __init__(self, *, namespace="spot"):
        super().__init__(namespace=namespace)

    def check_value(self, kind, identifier, value, validator):
        _validate(kind, identifier, value)
        if validator is not None:
            validator(value)

    def prepare(self, kind, identifier, value, version, effective_from, effective_to):
        if kind == SpotEntryKind.CONVENTION:
            if (version not in (None, value.version) or effective_from not in (None, value.effective_from)
                    or effective_to not in (None, value.effective_to)):
                raise SpotValidationError("Registry metadata conflicts with the convention")
            return value.version, value.effective_from, value.effective_to
        return version, effective_from, effective_to

    def applies(self, entry, effective_date, *, as_of=None, **selection):
        if selection:
            raise TypeError(f"Unknown selection {', '.join(sorted(selection))}")
        return entry.applies(effective_date, as_of)

    def register_product(self, product: SpotProductProtocol, **options):
        return self.register(SpotEntryKind.PRODUCT, product.product_id, product, **options)

    def register_family(self, family: SpotFamily, **options):
        return self.register(SpotEntryKind.FAMILY, family.family_id, family, **options)

    def register_convention(self, convention: SpotConvention, **options):
        return self.register(SpotEntryKind.CONVENTION, convention.convention_id, convention, **options)

    def get_conventions(self, instrument, *, context) -> tuple[SpotConvention, ...]:
        """Supply candidates to Spot's existing market and contract precedence rules."""
        return tuple(entry.value for entry in self.list_entries(SpotEntryKind.CONVENTION)
                     if entry.applies(instrument.trade_date, context.as_of))
