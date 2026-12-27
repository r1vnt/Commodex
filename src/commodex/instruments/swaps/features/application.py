"""Apply a swap's features and its accepted elections to the terms that are resolved.

``apply_features`` takes the accepted elections (see
:func:`.elections.review_elections`; invalid, late and conflicting ones must
already be excluded) and returns:

* ``instrument``: the swap with its termination date moved by an accepted
  extension or cancellation (the original object when nothing moved);
* ``price_features``: per leg, the participation and bounds applied to each
  period price, participation first, then bounds;
* ``quantity_overrides``: per (leg, period), the volume an accepted volume
  election gives it;
* ``applied`` and ``refused``: what was applied, and what could not be with
  the reason, for the audit trail.

A feature that cannot be applied is refused, never guessed: its periods then
stay unresolved in resolution. The contract itself is never changed.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from decimal import Decimal
from types import MappingProxyType

from ..enums import FeatureKind, LegKind, QuantityKind
from ..exceptions import InvalidSwapFeatureError, InvalidSwapTermsError
from .bounds import bounds_of
from .cancellation import cancelled_termination
from .extension import extended_termination, move_termination
from .participation import participation_of
from .volume_rights import elected_quantities

__all__ = ["AppliedFeature", "FeatureApplication", "apply_features", "check_features"]

#: Leg kinds a price feature can apply to.
PRICED_LEGS = (LegKind.FLOATING, LegKind.FORMULA)


@dataclass(frozen=True, slots=True, kw_only=True)
class AppliedFeature:
    feature_id: str
    kind: FeatureKind
    effect: str  # what it did, in words


@dataclass(frozen=True, slots=True, kw_only=True)
class FeatureApplication:
    instrument: object
    price_features: Mapping[str, tuple] = field(default_factory=dict)
    quantity_overrides: Mapping[tuple[str, str], Decimal] = field(default_factory=dict)
    applied: tuple[AppliedFeature, ...] = ()
    refused: tuple[tuple[str, str], ...] = ()  # (feature id, reason)

    def __post_init__(self):
        object.__setattr__(self, "price_features", MappingProxyType(dict(self.price_features)))
        object.__setattr__(self, "quantity_overrides", MappingProxyType(dict(self.quantity_overrides)))

    @property
    def changed_terms(self) -> bool:
        return bool(self.price_features or self.quantity_overrides or self.applied and any(
            a.kind in (FeatureKind.EXTENDIBLE, FeatureKind.CANCELLABLE) for a in self.applied))


def _single_fixed_price(instrument) -> Decimal | None:
    prices = {leg.price_rule.fixed_price for leg in instrument.legs
              if leg.price_rule.kind is LegKind.FIXED and leg.price_rule.fixed_schedule is None}
    return next(iter(prices)) if len(prices) == 1 and None not in prices else None


def _priced_legs(instrument, feature) -> list:
    named = {str(i) for i in feature.leg_ids}
    if unknown := named - {str(leg.leg_id) for leg in instrument.legs}:
        raise InvalidSwapFeatureError(f"{feature.feature_id} names legs the swap does not have: {sorted(unknown)}")
    legs = [leg for leg in instrument.legs if (str(leg.leg_id) in named if named else
                                               leg.price_rule.kind in PRICED_LEGS)]
    if wrong := [str(leg.leg_id) for leg in legs if leg.price_rule.kind not in PRICED_LEGS]:
        raise InvalidSwapFeatureError(f"{feature.feature_id} ({feature.kind.value}) applies to a floating or "
                                      f"formula price; legs {wrong} are not")
    if not legs:
        raise InvalidSwapFeatureError(f"{feature.feature_id} ({feature.kind.value}) has no floating or formula "
                                      "leg to apply to")
    return legs


def check_features(instrument) -> None:
    """Refuse features the swap cannot apply, when the swap is built rather than when it is resolved.

    A bound or participation must reach a floating or formula leg; a
    one-sided participation needs a reference price, stated or the swap's
    single fixed price; a volume right cannot cover a production-linked or
    money-notional leg it names.
    """
    reference = _single_fixed_price(instrument)
    for feature in instrument.features:
        if feature.kind in (FeatureKind.BOUNDED, FeatureKind.PARTICIPATION):
            _priced_legs(instrument, feature)
        if feature.kind is FeatureKind.PARTICIPATION:
            participation_of(feature, default_reference=reference)
        if feature.kind is FeatureKind.VOLUME_RIGHTS:
            for leg in (leg for leg in instrument.legs if str(leg.leg_id) in {str(i) for i in feature.leg_ids}):
                if leg.quantity_rule.monetary or leg.quantity_rule.kind is QuantityKind.PRODUCTION_LINKED:
                    raise InvalidSwapFeatureError(f"{feature.feature_id}: leg {leg.leg_id} has no volume a party "
                                                  "can elect")


def apply_features(instrument, elections: Iterable = (), *, calendar=None) -> FeatureApplication:
    """The swap's features and accepted ``elections`` applied, as described in the module docstring."""
    elections = {str(e.feature_id): e for e in elections}
    applied: list[AppliedFeature] = []
    refused: list[tuple[str, str]] = []
    features = instrument.features

    effective = instrument
    for kind, decision in ((FeatureKind.EXTENDIBLE, "extend"), (FeatureKind.CANCELLABLE, "cancel")):
        for feature in (f for f in features if f.kind is kind):
            election = elections.get(str(feature.feature_id))
            if election is None or election.decision != decision:
                continue
            terms = feature.terms
            try:
                if kind is FeatureKind.EXTENDIBLE:
                    new = extended_termination(feature, effective.termination_date)
                    effect = f"extended the termination from {effective.termination_date} to {new}"
                else:
                    new = cancelled_termination(effective, feature, election, calendar=calendar)
                    effect = (f"cancelled every period from {election.details.get('exercise_date')}; the swap now "
                              f"ends {new}")
                moved, notes = move_termination(effective, new, extension_price=terms.get("extension_price"),
                                                extension_quantity=terms.get("extension_quantity"))
            except (InvalidSwapFeatureError, InvalidSwapTermsError) as exc:
                refused.append((str(feature.feature_id), str(exc)))
                continue
            effective = moved
            applied.append(AppliedFeature(feature_id=str(feature.feature_id), kind=kind,
                                          effect="; ".join((effect, *notes))))

    overrides: dict[tuple[str, str], Decimal] = {}
    for feature in (f for f in features if f.kind is FeatureKind.VOLUME_RIGHTS):
        election = elections.get(str(feature.feature_id))
        if election is None or election.decision != "quantity":
            continue
        try:
            found = elected_quantities(effective, feature, election, calendar=calendar)
        except InvalidSwapFeatureError as exc:
            refused.append((str(feature.feature_id), str(exc)))
            continue
        overrides.update(found)
        applied.append(AppliedFeature(feature_id=str(feature.feature_id), kind=feature.kind,
                                      effect=f"set {len(found)} period volumes to {election.details['quantity']}"))

    price_features: dict[str, list] = {}
    reference = _single_fixed_price(effective)
    for kind in (FeatureKind.PARTICIPATION, FeatureKind.BOUNDED):  # participation first, then the bound
        for feature in (f for f in features if f.kind is kind):
            try:
                rule = (participation_of(feature, default_reference=reference) if kind is FeatureKind.PARTICIPATION
                        else bounds_of(feature))
                legs = _priced_legs(effective, feature)
            except InvalidSwapFeatureError as exc:
                refused.append((str(feature.feature_id), str(exc)))
                continue
            for leg in legs:
                price_features.setdefault(str(leg.leg_id), []).append(rule)
            assumed = (kind is FeatureKind.PARTICIPATION and "reference_price" not in feature.terms
                       and rule.reference is not None)
            applied.append(AppliedFeature(
                feature_id=str(feature.feature_id), kind=kind,
                effect=f"applies to legs {[str(leg.leg_id) for leg in legs]}"
                       + (f", from the swap's fixed price {rule.reference} as reference" if assumed else "")))
    return FeatureApplication(instrument=effective, price_features={k: tuple(v) for k, v in price_features.items()},
                              quantity_overrides=overrides, applied=tuple(applied), refused=tuple(refused))
