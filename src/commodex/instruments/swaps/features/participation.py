"""Participation: a leg takes only a share of the price move from a reference price.

With rate ``r`` and reference ``R`` the participating price is
``R + r x (P - R)``. ``side`` limits it to moves ``below`` or ``above`` the
reference (a participating hedge: full protection one way, a share of the
move the other way); ``both`` applies it to every move, which is linear. A
share of the whole price is a reference of ``0``.

The reference is always stated: ``reference_price`` is a number, or
``"fixed_price"`` for the swap's single fixed price. It is never inferred,
because a reference the parties did not agree changes every payment. A
one-sided participation is an embedded option; its value belongs to Options.
"""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal, InvalidOperation

from ..enums import FeatureKind
from ..exceptions import InvalidSwapFeatureError

__all__ = ["FIXED_PRICE", "SIDES", "Participation", "participation_of"]

SIDES = ("both", "below", "above")
FIXED_PRICE = "fixed_price"  # reference_price: the swap's single fixed price


def _number(value, name: str, feature_id) -> Decimal | None:
    if value is None:
        return None
    try:
        number = Decimal(str(value))
    except (InvalidOperation, ValueError) as exc:
        raise InvalidSwapFeatureError(f"{feature_id}: {name} {value!r} is not a number") from exc
    if not number.is_finite():
        raise InvalidSwapFeatureError(f"{feature_id}: {name} is finite")
    return number


@dataclass(frozen=True, slots=True, kw_only=True)
class Participation:
    feature_id: str
    rate: Decimal
    reference: Decimal
    side: str = "both"

    def __post_init__(self):
        object.__setattr__(self, "rate", _number(self.rate, "participation_rate", self.feature_id))
        object.__setattr__(self, "reference", _number(self.reference, "reference_price", self.feature_id))
        if self.rate is None or self.rate < 0:
            raise InvalidSwapFeatureError(f"{self.feature_id}: the participation rate is a number of at least 0")
        if self.side not in SIDES:
            raise InvalidSwapFeatureError(f"{self.feature_id}: side is one of {', '.join(SIDES)}, not {self.side!r}")
        if self.reference is None:
            raise InvalidSwapFeatureError(f"{self.feature_id}: a participation states its reference_price (a number, "
                                          f"or {FIXED_PRICE!r} for the swap's fixed price)")

    def apply(self, price: Decimal) -> tuple[Decimal, str | None]:
        """The participating price, and ``"participation"`` when the rate applied."""
        move = price - self.reference
        if self.side == "below" and move >= 0 or self.side == "above" and move <= 0:
            return price, None
        return self.reference + self.rate * move, "participation"


def participation_of(feature, *, fixed_price=None) -> Participation:
    """The participation a ``participation`` feature states; ``fixed_price`` resolves ``"fixed_price"``."""
    if feature.kind is not FeatureKind.PARTICIPATION:
        raise InvalidSwapFeatureError(f"{feature.feature_id} is a {feature.kind.value} feature, not participation")
    terms = feature.terms
    reference = terms.get("reference_price")
    if reference == FIXED_PRICE:
        if fixed_price is None:
            raise InvalidSwapFeatureError(f"{feature.feature_id}: reference_price {FIXED_PRICE!r} needs a swap with "
                                          "exactly one fixed price")
        reference = fixed_price
    return Participation(feature_id=str(feature.feature_id), rate=terms.get("participation_rate"),
                         reference=reference, side=str(terms.get("side", "both")))
