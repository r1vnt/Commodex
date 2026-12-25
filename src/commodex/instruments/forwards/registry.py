"""Forward registry (section 26.2).

Registers forward families, commodity product profiles, market conventions,
pricing-term variants, settlement mechanisms, delivery profiles, quantity
and flexibility policies, resolvers, generators and external extensions.

The registry machinery (namespaces, versions, aliases, effective periods,
deprecation, duplicate and override policies, mounting into another
registry) is the shared :class:`~commodex.instruments.base.support.InstrumentRegistry`.
Forwards supplies only its entry kinds, its family record and its errors.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum
from typing import ClassVar

from ..base.support.registry import (
    Deprecation,
    DuplicatePolicy,
    InstrumentRegistry,
    RegistryEntry,
    RegistryLookupError,
)
from ..specifications.identifiers import _text
from .exceptions import (
    DuplicateForwardRegistrationError,
    ForwardValidationError,
    MissingForwardReferenceError,
)


class ForwardEntryKind(StrEnum):
    FAMILY = "family"
    PRODUCT = "product"
    CONVENTION = "convention"
    PRICING = "pricing"
    SETTLEMENT = "settlement"
    DELIVERY = "delivery"
    QUANTITY = "quantity"
    FLEXIBILITY = "flexibility"
    RESOLVER = "resolver"
    GENERATOR = "generator"
    EXTENSION = "extension"


class ForwardRegistryLookupError(MissingForwardReferenceError, RegistryLookupError):
    """No applicable entry, or more than one, matched a lookup."""


@dataclass(frozen=True, slots=True, kw_only=True)
class ForwardFamily:
    """A forward instrument family: classification defaults and the wrapper type it builds."""

    family_id: str
    sector: str
    wrapper: type | None = None
    description: str = ""

    def __post_init__(self):
        object.__setattr__(self, "family_id", _text(self.family_id, "family_id"))
        object.__setattr__(self, "sector", _text(self.sector, "sector"))


ForwardRegistryEntry = RegistryEntry


class ForwardRegistry(InstrumentRegistry):
    """Thread-safe, instance-local registry of forward building blocks."""

    entry_kinds = ForwardEntryKind
    default_namespace = "forwards"
    validation_error = ForwardValidationError
    duplicate_error = DuplicateForwardRegistrationError
    missing_error = ForwardRegistryLookupError
    identity_attributes: ClassVar[dict[str, str]] = {"family": "family_id"}

    def __init__(self, *, namespace: str = "forwards"):
        super().__init__(namespace=namespace)

    def check_value(self, kind, identifier, value, validator):
        if kind is ForwardEntryKind.FAMILY and value is not None and not isinstance(value, ForwardFamily):
            raise ForwardValidationError("A family entry must be a ForwardFamily")
        super().check_value(kind, identifier, value, validator)

    # ------------------------------------------------------------------ typed helpers

    def register_family(self, family: ForwardFamily, **options):
        return self.register(ForwardEntryKind.FAMILY, family.family_id, family, **options)

    def register_product(self, product, **options):
        return self.register(ForwardEntryKind.PRODUCT, product.product_id, product, **options)

    def register_convention(self, identifier: str, convention, **options):
        return self.register(ForwardEntryKind.CONVENTION, identifier, convention, **options)

    def register_resolver(self, identifier: str, resolver, **options):
        return self.register(ForwardEntryKind.RESOLVER, identifier, resolver, **options)

    def register_generator(self, identifier: str, generator, **options):
        return self.register(ForwardEntryKind.GENERATOR, identifier, generator, **options)

    def register_extension(self, identifier: str, extension, **options):
        return self.register(ForwardEntryKind.EXTENSION, identifier, extension, **options)

    def get_conventions(self, instrument, *, context):
        """Registered conventions applicable on the instrument's trade date (a convention provider)."""
        return tuple(entry.value for entry in self.list_entries(ForwardEntryKind.CONVENTION)
                     if entry.applies(instrument.trade_date))


__all__ = ["Deprecation", "DuplicateForwardRegistrationError", "DuplicatePolicy", "ForwardEntryKind",
           "ForwardFamily", "ForwardRegistry", "ForwardRegistryEntry", "ForwardRegistryLookupError"]
