"""Delivery location substitution and optional delivery specifications."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal

from ....core.conventions.contract import DeliveryOptionalityRule, NoticeRule, OptionHolder
from ..identifiers import _text

__all__ = [
    "DeliveryLocationOption",
    "LocationOptionalitySpecification",
]


def _opt_text(value: object, name: str) -> str | None:
    if value is None:
        return None
    return _text(value, name)


@dataclass(frozen=True, slots=True)
class DeliveryLocationOption:
    """Single permitted alternative delivery location and its commercial differential."""

    location_id: str
    location_differential: Decimal | None = None
    differential_currency: str | None = None
    differential_convention_id: str | None = None
    requires_counterparty_consent: bool = False

    def __post_init__(self) -> None:
        object.__setattr__(self, "location_id", _text(self.location_id, "location_id"))
        if self.location_differential is not None:
            if isinstance(self.location_differential, bool) or not isinstance(
                self.location_differential, (Decimal, int)
            ):
                raise TypeError("location_differential must be an exact Decimal or int")
            dec = Decimal(self.location_differential)
            if not dec.is_finite():
                raise ValueError("location_differential must be finite")
            object.__setattr__(self, "location_differential", dec)
        ccy = _opt_text(self.differential_currency, "differential_currency")
        object.__setattr__(self, "differential_currency", ccy.upper() if ccy is not None else None)
        object.__setattr__(
            self,
            "differential_convention_id",
            _opt_text(self.differential_convention_id, "differential_convention_id"),
        )
        if type(self.requires_counterparty_consent) is not bool:
            raise TypeError("requires_counterparty_consent must be bool")


@dataclass(frozen=True, slots=True)
class LocationOptionalitySpecification:
    """Declarative delivery substitution rights (alternative permitted locations)."""

    primary_location_id: str
    alternative_locations: tuple[DeliveryLocationOption, ...]
    holder: OptionHolder | str = OptionHolder.SELLER
    optional_delivery_periods: tuple[str, ...] = ()
    core_rule: DeliveryOptionalityRule | None = None
    notice_rule: NoticeRule | None = None
    convention_id: str | None = None

    def __post_init__(self) -> None:
        primary = _text(self.primary_location_id, "primary_location_id")
        object.__setattr__(self, "primary_location_id", primary)
        opts = tuple(self.alternative_locations)
        if not opts:
            raise ValueError("LocationOptionalitySpecification requires at least one alternative location")
        if any(not isinstance(o, DeliveryLocationOption) for o in opts):
            raise TypeError("alternative_locations must contain DeliveryLocationOption instances")
        ids = [o.location_id for o in opts]
        if len(set(ids)) != len(ids):
            raise ValueError("alternative_locations cannot contain duplicate location_id values")
        if primary in ids:
            raise ValueError("primary_location_id should not be repeated in alternative_locations")
        object.__setattr__(self, "alternative_locations", opts)
        object.__setattr__(self, "holder", OptionHolder(self.holder))
        object.__setattr__(
            self,
            "optional_delivery_periods",
            tuple(dict.fromkeys(_text(p, "optional_delivery_periods[]") for p in self.optional_delivery_periods)),
        )
        if self.core_rule is not None and not isinstance(self.core_rule, DeliveryOptionalityRule):
            raise TypeError("core_rule must be a DeliveryOptionalityRule")
        if self.notice_rule is not None and not isinstance(self.notice_rule, NoticeRule):
            raise TypeError("notice_rule must be a NoticeRule")
        object.__setattr__(self, "convention_id", _opt_text(self.convention_id, "convention_id"))
