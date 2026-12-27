"""Price bounds: a cap, a floor, or both (a collar) on a floating leg's period price.

A bounded swap pays on the bounded price: ``min(max(P, floor), cap)``. The
bound applies to the period price after the leg's multiplier and
differential, and before the price is multiplied by the quantity. Each
period records whether a bound was hit, so the gross amount stays
explainable. A bound is applied automatically and takes no election; its
value is an embedded option, which belongs to Options.
"""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal, InvalidOperation

from ..enums import FeatureKind
from ..exceptions import InvalidSwapFeatureError

__all__ = ["PriceBounds", "bounds_of"]


def _price(value, name: str, feature_id) -> Decimal | None:
    if value is None:
        return None
    try:
        price = Decimal(str(value))
    except (InvalidOperation, ValueError) as exc:
        raise InvalidSwapFeatureError(f"{feature_id}: {name} {value!r} is not a number") from exc
    if not price.is_finite():
        raise InvalidSwapFeatureError(f"{feature_id}: {name} is finite")
    return price


@dataclass(frozen=True, slots=True, kw_only=True)
class PriceBounds:
    """A cap, a floor or both. Negative bounds are allowed: some prices go negative."""

    feature_id: str
    cap: Decimal | None = None
    floor: Decimal | None = None

    def __post_init__(self):
        object.__setattr__(self, "cap", _price(self.cap, "cap", self.feature_id))
        object.__setattr__(self, "floor", _price(self.floor, "floor", self.feature_id))
        if self.cap is None and self.floor is None:
            raise InvalidSwapFeatureError(f"{self.feature_id}: a bound states a cap or a floor")
        if self.cap is not None and self.floor is not None and self.cap < self.floor:
            raise InvalidSwapFeatureError(f"{self.feature_id}: the cap {self.cap} is below the floor {self.floor}")

    def apply(self, price: Decimal) -> tuple[Decimal, str | None]:
        """The bounded price, and ``"cap"`` or ``"floor"`` when a bound was hit."""
        if self.cap is not None and price > self.cap:
            return self.cap, "cap"
        if self.floor is not None and price < self.floor:
            return self.floor, "floor"
        return price, None


def bounds_of(feature) -> PriceBounds:
    """The bounds a ``bounded`` feature states."""
    if feature.kind is not FeatureKind.BOUNDED:
        raise InvalidSwapFeatureError(f"{feature.feature_id} is a {feature.kind.value} feature, not a bound")
    return PriceBounds(feature_id=str(feature.feature_id), cap=feature.terms.get("cap"),
                       floor=feature.terms.get("floor"))
