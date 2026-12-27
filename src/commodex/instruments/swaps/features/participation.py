"""Participation: a leg takes only a share of the price move from a reference price.

With rate ``r`` and reference ``R`` the participating price is
``R + r x (P - R)``. ``side`` limits it to moves ``below`` or ``above`` the
reference (a participating hedge: full protection one way, a share of the
move the other way); ``both`` applies it to every move, which is linear.
With no reference the leg takes ``r x P``, a share of the whole price, and
``side`` must be ``both``.

The reference is the feature's ``reference_price``. When the terms leave it
out and the swap has exactly one fixed price, that price is used, and the
application says so. A one-sided participation is an embedded option; its
value belongs to Options.
"""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal, InvalidOperation

from ..enums import FeatureKind
from ..exceptions import InvalidSwapFeatureError

__all__ = ["SIDES", "Participation", "participation_of"]

SIDES = ("both", "below", "above")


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
    reference: Decimal | None = None
    side: str = "both"

    def __post_init__(self):
        object.__setattr__(self, "rate", _number(self.rate, "participation_rate", self.feature_id))
        object.__setattr__(self, "reference", _number(self.reference, "reference_price", self.feature_id))
        if self.rate is None or self.rate < 0:
            raise InvalidSwapFeatureError(f"{self.feature_id}: the participation rate is a number of at least 0")
        if self.side not in SIDES:
            raise InvalidSwapFeatureError(f"{self.feature_id}: side is one of {', '.join(SIDES)}, not {self.side!r}")
        if self.reference is None and self.side != "both":
            raise InvalidSwapFeatureError(f"{self.feature_id}: a one-sided participation needs a reference price")

    def apply(self, price: Decimal) -> tuple[Decimal, str | None]:
        """The participating price, and ``"participation"`` when the rate applied."""
        if self.reference is None:
            return self.rate * price, "participation"
        move = price - self.reference
        if self.side == "below" and move >= 0 or self.side == "above" and move <= 0:
            return price, None
        return self.reference + self.rate * move, "participation"


def participation_of(feature, *, default_reference=None) -> Participation:
    """The participation a ``participation`` feature states; ``default_reference`` fills a missing reference."""
    if feature.kind is not FeatureKind.PARTICIPATION:
        raise InvalidSwapFeatureError(f"{feature.feature_id} is a {feature.kind.value} feature, not participation")
    terms = feature.terms
    reference = terms.get("reference_price", default_reference)
    return Participation(feature_id=str(feature.feature_id), rate=terms.get("participation_rate"),
                         reference=reference, side=str(terms.get("side", "both")))
