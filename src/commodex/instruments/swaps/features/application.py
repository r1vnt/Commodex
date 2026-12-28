"""Apply a swap's features and its accepted elections to the terms that are resolved.

Two kinds of feature are applied at two points in resolution:

* **Elections** (:func:`apply_elections`): rights a party exercises. An
  accepted extension or cancellation moves the termination date, so it is
  applied before the schedules are built; an accepted volume election gives
  later periods a new volume.
* **Automatic features** (:func:`automatic_features`): bounds and
  participation, applied to each period price, participation first, then
  bounds.

:func:`apply_features` does both, for callers outside the engine. Every
result lists what was applied and what was refused with the reason. A
feature that cannot be applied is refused, never guessed: its periods then
stay unresolved. The contract itself is never changed.

:func:`check_features` runs when a swap is built, so terms that could not be
applied are refused then, not first at exercise.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field, replace
from decimal import Decimal
from types import MappingProxyType

from ..enums import FeatureKind, LegKind, QuantityKind
from ..exceptions import InvalidSwapFeatureError, InvalidSwapTermsError
from .bounds import bounds_of
from .cancellation import (
    cancelled_termination,
    check_exercise_dates,
    exercise_date,
    stub_schedules,
)
from .extension import extended_termination, move_termination, needs_extension_terms
from .participation import FIXED_PRICE, participation_of
from .volume_rights import elected_quantities

__all__ = ["AppliedFeature", "ElectionApplication", "FeatureApplication", "PriceFeatures", "apply_elections",
           "apply_features", "automatic_features", "check_features"]

#: Leg kinds a price feature can apply to.
PRICED_LEGS = (LegKind.FLOATING, LegKind.FORMULA)


@dataclass(frozen=True, slots=True, kw_only=True)
class AppliedFeature:
    feature_id: str
    kind: FeatureKind
    effect: str  # what it did, in words


@dataclass(frozen=True, slots=True, kw_only=True)
class ElectionApplication:
    """What accepted elections changed: the terms (termination date) and the elected volumes."""

    instrument: object
    quantity_overrides: Mapping[tuple[str, str], Decimal] = field(default_factory=dict)
    applied: tuple[AppliedFeature, ...] = ()
    refused: tuple[tuple[str, str], ...] = ()  # (feature id, reason)

    def __post_init__(self):
        object.__setattr__(self, "quantity_overrides", MappingProxyType(dict(self.quantity_overrides)))

    @property
    def moved_termination(self) -> bool:
        return any(a.kind in (FeatureKind.EXTENDIBLE, FeatureKind.CANCELLABLE) for a in self.applied)


@dataclass(frozen=True, slots=True, kw_only=True)
class PriceFeatures:
    """Per leg, the automatic price features in the order they apply."""

    price_features: Mapping[str, tuple] = field(default_factory=dict)
    applied: tuple[AppliedFeature, ...] = ()
    refused: tuple[tuple[str, str], ...] = ()

    def __post_init__(self):
        object.__setattr__(self, "price_features", MappingProxyType(
            {k: tuple(v) for k, v in dict(self.price_features).items()}))


@dataclass(frozen=True, slots=True, kw_only=True)
class FeatureApplication:
    """Elections and automatic features together (:func:`apply_features`)."""

    instrument: object
    price_features: Mapping[str, tuple] = field(default_factory=dict)
    quantity_overrides: Mapping[tuple[str, str], Decimal] = field(default_factory=dict)
    applied: tuple[AppliedFeature, ...] = ()
    refused: tuple[tuple[str, str], ...] = ()

    def __post_init__(self):
        object.__setattr__(self, "price_features", MappingProxyType(dict(self.price_features)))
        object.__setattr__(self, "quantity_overrides", MappingProxyType(dict(self.quantity_overrides)))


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


def _needs_zone(feature) -> bool:
    """True when a deadline is stated as a date (or counted in days), so it must be read in some time zone."""
    if not feature.needs_election or "notice_timezone" in feature.terms:
        return False
    stated = feature.terms.get("notice_deadline")
    if stated is not None:
        return "T" not in str(stated)  # a timestamp carries its own offset
    return feature.terms.get("notice_days") is not None


def check_features(instrument) -> tuple:
    """The swap's features, checked against the swap; raises for a feature that could not be applied.

    * a bound or participation reaches a floating or formula leg, and a
      participation's ``"fixed_price"`` reference has one fixed price to use;
    * a volume right covers no production-linked or money-notional leg;
    * an extension over a leg with a price or volume per period states the
      added periods' terms;
    * a cancellation exercise date inside a period states ``running_period``;
    * a deadline stated as a date is read in a stated time zone: the
      feature's ``notice_timezone``, else the swap conventions'
      ``notice_timezone``, which is then written onto the feature so every
      reader of the deadline sees the same moment.
    """
    fixed = _single_fixed_price(instrument)
    zone = instrument.conventions.notice_timezone
    out = []
    for feature in instrument.features:
        if feature.kind in (FeatureKind.BOUNDED, FeatureKind.PARTICIPATION):
            _priced_legs(instrument, feature)
        if feature.kind is FeatureKind.PARTICIPATION:
            participation_of(feature, fixed_price=fixed)
        if feature.kind is FeatureKind.VOLUME_RIGHTS:
            for leg in (leg for leg in instrument.legs if str(leg.leg_id) in {str(i) for i in feature.leg_ids}):
                if leg.quantity_rule.monetary or leg.quantity_rule.kind is QuantityKind.PRODUCTION_LINKED:
                    raise InvalidSwapFeatureError(f"{feature.feature_id}: leg {leg.leg_id} has no volume a party "
                                                  "can elect")
        if feature.kind is FeatureKind.EXTENDIBLE:
            terms = feature.terms
            stated = any(terms.get(n) is not None for n in ("extension_price", "extension_quantity",
                                                            "extension_basis"))
            if (legs := needs_extension_terms(instrument)) and not stated:
                raise InvalidSwapFeatureError(
                    f"{feature.feature_id}: legs {legs} have a price or volume for each period; state "
                    "extension_price or extension_quantity, or extension_basis 'same_terms'")
        if feature.kind is FeatureKind.CANCELLABLE:
            check_exercise_dates(instrument, feature)
        if _needs_zone(feature):
            if zone is None:
                raise InvalidSwapFeatureError(
                    f"{feature.feature_id}: its notice deadline is a date, so it needs a time zone; state "
                    "notice_timezone on the feature or on the swap's conventions")
            feature = replace(feature, terms={**feature.terms, "notice_timezone": zone})
        out.append(feature)
    return tuple(out)


def apply_elections(instrument, elections: Iterable = (), *, calendar=None) -> ElectionApplication:
    """Accepted ``elections`` applied: termination moved by extension or cancellation, then elected volumes."""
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
                    if terms.get("running_period") == "stub":
                        effective = stub_schedules(effective, exercise_date(election), calendar=calendar)
                        effect += " (the period running across the exercise date is cut short)"
                moved, notes = move_termination(effective, new, extension_price=terms.get("extension_price"),
                                                extension_quantity=terms.get("extension_quantity"),
                                                extension_basis=terms.get("extension_basis"))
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
    return ElectionApplication(instrument=effective, quantity_overrides=overrides, applied=tuple(applied),
                               refused=tuple(refused))


def automatic_features(instrument) -> PriceFeatures:
    """The bounds and participation that apply to each leg's period price, participation first."""
    applied: list[AppliedFeature] = []
    refused: list[tuple[str, str]] = []
    price_features: dict[str, list] = {}
    fixed = _single_fixed_price(instrument)
    for kind in (FeatureKind.PARTICIPATION, FeatureKind.BOUNDED):
        for feature in (f for f in instrument.features if f.kind is kind):
            try:
                rule = (participation_of(feature, fixed_price=fixed) if kind is FeatureKind.PARTICIPATION
                        else bounds_of(feature))
                legs = _priced_legs(instrument, feature)
            except InvalidSwapFeatureError as exc:
                refused.append((str(feature.feature_id), str(exc)))
                continue
            for leg in legs:
                price_features.setdefault(str(leg.leg_id), []).append(rule)
            reference = ""
            if kind is FeatureKind.PARTICIPATION:
                source = "the swap's fixed price " if feature.terms.get("reference_price") == FIXED_PRICE else ""
                reference = f", around {source}{rule.reference}"
            applied.append(AppliedFeature(feature_id=str(feature.feature_id), kind=kind,
                                          effect=f"applies to legs {[str(leg.leg_id) for leg in legs]}{reference}"))
    return PriceFeatures(price_features=price_features, applied=tuple(applied), refused=tuple(refused))


def apply_features(instrument, elections: Iterable = (), *, calendar=None) -> FeatureApplication:
    """Accepted ``elections`` and the automatic features together, as resolution applies them."""
    elected = apply_elections(instrument, elections, calendar=calendar)
    automatic = automatic_features(elected.instrument)
    return FeatureApplication(instrument=elected.instrument, price_features=automatic.price_features,
                              quantity_overrides=elected.quantity_overrides,
                              applied=elected.applied + automatic.applied, refused=elected.refused + automatic.refused)
