"""Contract factories store allowlisted Payoffs expressions in Base pricing terms."""

from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal

from ....core.calendar.types import UTCTimestamp
from ...cashflows.money import _exact_decimal
from ...observables.enums import RevisionPolicy
from ...observables.requirements import ObservationRequirement
from ...observables.serialisation import from_json, to_json
from ...observables.types import ObservableReference, ObservationKey
from ...payoffs.expressions import (
    Add, Constant, ExpressionNode, Multiply, Sum,
    fingerprint_expression, get_expression_dependencies, serialise_expression_json,
)
from ...specifications.identifiers import _text
from ...specifications.quotation.price_units import PriceUnit
from ..enums import PriceType
from ..exceptions import SpotValidationError
from ..terms import SpotPricingMethod, SpotPricingTerms, quotation_expression


@dataclass(frozen=True, slots=True, kw_only=True)
class PriceFixing:
    """One named occurrence of a benchmark with a contractual revision policy."""

    name: str
    reference: ObservableReference
    key: ObservationKey
    publication: datetime | None = None
    revision_policy: RevisionPolicy = RevisionPolicy.FINAL_ONLY
    pinned_revision: str | None = None
    substitutes: tuple[ObservableReference, ...] = ()

    def __post_init__(self):
        object.__setattr__(self, "name", _text(self.name, "fixing name"))
        object.__setattr__(self, "substitutes", tuple(self.substitutes))
        object.__setattr__(self, "revision_policy", RevisionPolicy(self.revision_policy))
        if not isinstance(self.key, ObservationKey) or not all(
            isinstance(r, ObservableReference) for r in (self.reference, *self.substitutes)
        ):
            raise SpotValidationError("Expected a dated observable reference")
        if self.publication is not None:
            object.__setattr__(self, "publication", UTCTimestamp(self.publication).value)
        if (self.revision_policy == RevisionPolicy.PINNED_REVISION) != bool(self.pinned_revision):
            raise SpotValidationError("Pinned policy requires an explicit revision and vice versa")

    def requirement(self, unit, currency):
        return ObservationRequirement(
            requirement_id=self.name, observable_reference=self.reference, observation_key=self.key,
            required_unit=unit, required_currency=currency, revision_policy=self.revision_policy,
            alternative_references=self.substitutes, missing_data_policy="substitute" if self.substitutes else "error",
        )

    def to_parameters(self):
        return {
            "name": self.name, "reference": to_json(self.reference), "key": to_json(self.key),
            "publication": self.publication.isoformat() if self.publication else None,
            "revision_policy": self.revision_policy.value, "pinned_revision": self.pinned_revision,
            "substitutes": tuple(to_json(r) for r in self.substitutes),
        }


def get_fixings(terms: SpotPricingTerms) -> tuple[PriceFixing, ...]:
    return tuple(PriceFixing(
        name=f["name"], reference=from_json(f["reference"]), key=from_json(f["key"]),
        publication=datetime.fromisoformat(f["publication"]) if f["publication"] else None,
        revision_policy=f["revision_policy"], pinned_revision=f["pinned_revision"],
        substitutes=tuple(from_json(r) for r in f["substitutes"]),
    ) for f in terms.parameters.get("spot_fixings", ()))


@dataclass(frozen=True, slots=True)
class PriceAdjustment:
    """A signed per-unit amount in the quotation currency, applied before bounds."""

    kind: str
    amount: Decimal
    reference: str

    def __post_init__(self):
        if self.kind not in ("quality", "location", "quantity", "commercial"):
            raise SpotValidationError("Unknown spot adjustment")
        object.__setattr__(self, "amount", _exact_decimal(self.amount, "adjustment"))
        object.__setattr__(self, "reference", _text(self.reference, "adjustment reference"))


def formula_price(expression: ExpressionNode, *, currency, quotation_unit, fixings=(), adjustments=(),
                  cap_price=None, floor_price=None, correction_reference=None, dispute_reference=None,
                  method=SpotPricingMethod.FORMULA, formula_reference=None) -> SpotPricingTerms:
    """Build a typed contractual formula. Only Payoffs nodes can supply executable semantics."""
    if not isinstance(expression, ExpressionNode):
        raise SpotValidationError("Expected a Payoffs expression")
    quote = PriceUnit(quotation_expression(quotation_unit, currency), currency)
    fixings, adjustments = tuple(fixings), tuple(adjustments)
    names = {d.name for d in get_expression_dependencies(expression) if d.kind == "observable"}
    if not all(isinstance(f, PriceFixing) for f in fixings) or len(fixings) != len(names) or names != {f.name for f in fixings}:
        raise SpotValidationError("Bind every observable exactly once")
    for adjustment in adjustments:
        if not isinstance(adjustment, PriceAdjustment):
            raise SpotValidationError("Expected price adjustments")
        expression = Add(expression, Constant(adjustment.amount, quote.quotation_unit))
    parameters = {
        "pricing_method": SpotPricingMethod(method).value,
        "spot_expression": serialise_expression_json(expression),
        "spot_fixings": tuple(f.to_parameters() for f in fixings),
        "adjustments": tuple((a.kind, a.amount, a.reference) for a in adjustments),
    }
    for key, value in (("correction_reference", correction_reference), ("dispute_reference", dispute_reference)):
        if value is not None:
            parameters[key] = _text(value, key)
    return SpotPricingTerms(
        price_type=PriceType.FORMULA, quotation_unit=quote.quotation_unit, currency=quote.currency,
        formula_reference=formula_reference or fingerprint_expression(expression),
        floor_price=floor_price, cap_price=cap_price, parameters=parameters,
    )


def component_price(components, **terms):
    """Sum weighted expression components, with signed contractual factors."""
    nodes = tuple(Multiply(Constant(_exact_decimal(weight)), node) for weight, node in components)
    if not nodes:
        raise SpotValidationError("A component price needs at least one component")
    return formula_price(Sum(*nodes), method=SpotPricingMethod.COMPONENT, **terms)


def cost_plus_price(cost, *, margin, **terms):
    """Supplied unit cost with a fractional margin, e.g. 0.10 for ten percent."""
    return formula_price(
        Multiply(Constant(cost, quotation_expression(terms["quotation_unit"], terms["currency"])),
                 Add(Constant(1), Constant(margin))),
        method=SpotPricingMethod.COST_PLUS, **terms,
    )
