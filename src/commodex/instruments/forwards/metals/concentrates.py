"""Metal concentrate forwards: payable metal, assays, charges, penalties and tranches.

Settlement follows the configurable form

    C = sum_j Q_payable,j x P_j - TC - RC - D

computed by the core multi-metal concentrate engine, so every term carries
units and an inconsistent price or charge is rejected rather than coerced:

* **payable metal**: each priced component (main metal or by-product) has
  its own payable fraction, minimum deduction and threshold
  (:class:`PayableComponent`, reused from Spot);
* **moisture**: the assay's moisture fraction turns wet tonnes into dry;
* **TC**: a treatment charge per dry tonne; **RC**: a refining charge per
  payable tonne of each component; **D**: impurity penalties above
  thresholds (core :class:`ImpurityPenalty`);
* **assays**: provisional and final assays are separate records, and a
  final settlement must use a final assay;
* **quotation periods**: the quotation month is elected under a
  :class:`ChoiceRight` (for example M-1, M or M+1 relative to the arrival
  month), with any default the contract gives;
* **tranches**: a component's price may be the share-weighted average of
  several separately priced tranches.

Provisional invoices pay an agreed fraction of the provisional value; the
final invoice settles only the balance.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal

from ....core.units import Q_
from ....core.units.assays.base import ImpurityPenalty
from ....core.units.assays.metals.concentrates import MultiMetalConcentrateAssay
from ....core.units.composition import ElementComposition
from ...cashflows.money import Money, _exact_decimal
from ...specifications.identifiers import _text
from ...spot.metals.concentrates import (
    AssayStage,
    ConcentrateAssay,
    DeductionRule,
    PayableComponent,
)
from ..commodity import fraction, positive
from ..exceptions import ForwardValidationError, MissingForwardInputError
from ..flexibility.rights import ChoiceElection, ChoiceRight, resolve_choice
from .common import MetalDeliveryTerms, MetalForward

__all__ = [
    "AssayStage",
    "ConcentrateAssay",
    "ConcentrateForward",
    "ConcentrateInvoice",
    "ConcentrateSettlementRecord",
    "DeductionRule",
    "ElementComposition",
    "ImpurityPenalty",
    "PayableComponent",
    "PricingTranche",
    "quotation_month",
]


def quotation_month(year: int, month: int, option: str) -> tuple[int, int]:
    """The month an option such as "M-1", "M" or "M+2" names, relative to ``(year, month)``."""
    text = option.strip().upper()
    if not text.startswith("M"):
        raise ForwardValidationError(f"Unrecognised quotation period {option!r}")
    offset = int(text[1:] or 0)
    index = year * 12 + month - 1 + offset
    return index // 12, index % 12 + 1


@dataclass(frozen=True, slots=True, kw_only=True)
class PricingTranche:
    """A share of one component priced separately, for example over its own quotation period."""

    tranche_id: str
    component: str
    share: Decimal
    quotation_period: str | None = None

    def __post_init__(self):
        object.__setattr__(self, "tranche_id", _text(self.tranche_id, "tranche"))
        object.__setattr__(self, "component", _text(self.component, "component"))
        share = fraction(self.share, "tranche share")
        if share == 0:
            raise ForwardValidationError("A tranche share must be positive")
        object.__setattr__(self, "share", share)


@dataclass(frozen=True, slots=True, kw_only=True)
class ConcentrateSettlementRecord:
    stage: AssayStage
    assay_id: str
    lot_id: str
    wet_tonnes: Decimal
    dry_tonnes: Decimal
    payable_kg: Mapping[str, Decimal]
    component_values: Mapping[str, Decimal]
    gross_value: Money
    deductions: Money
    net_value: Money


@dataclass(frozen=True, slots=True, kw_only=True)
class ConcentrateInvoice:
    settlement: ConcentrateSettlementRecord
    amount: Money
    amount_due: Money
    supersedes: ConcentrateInvoice | None = None


def _money(quantity, currency: str) -> Money:
    return Money(amount=_exact_decimal(quantity.to(currency).magnitude, "amount"), currency=currency)


@dataclass(frozen=True, slots=True, kw_only=True)
class ConcentrateForward(MetalForward):
    components: tuple[PayableComponent, ...]
    treatment_charge_per_dry_tonne: Decimal = Decimal(0)
    impurity_penalties: tuple[ImpurityPenalty, ...] = ()
    by_products: frozenset[str] = frozenset()
    quotation_period: ChoiceRight | None = None
    tranches: tuple[PricingTranche, ...] = ()
    provisional_fraction: Decimal = Decimal(1)
    delivery: MetalDeliveryTerms | None = None

    def __post_init__(self):
        MetalForward.__post_init__(self)
        self.require_physical("Concentrate delivery")
        components = tuple(self.components)
        if not components or any(not isinstance(c, PayableComponent) for c in components):
            raise ForwardValidationError("Supply the payable components")
        names = [c.component for c in components]
        if len(set(names)) != len(names):
            raise ForwardValidationError("Duplicate payable component")
        object.__setattr__(self, "components", components)
        penalties = tuple(self.impurity_penalties)
        if any(not isinstance(p, ImpurityPenalty) for p in penalties):
            raise ForwardValidationError("Expected core impurity penalties")
        object.__setattr__(self, "impurity_penalties", penalties)
        charge = _exact_decimal(self.treatment_charge_per_dry_tonne, "treatment charge")
        if charge < 0:
            raise ForwardValidationError("A treatment charge cannot be negative")
        object.__setattr__(self, "treatment_charge_per_dry_tonne", charge)
        object.__setattr__(self, "by_products", frozenset(self.by_products))
        if self.by_products - set(names):
            raise ForwardValidationError("By-products must be payable components")
        if len(self.by_products) == len(names):
            raise ForwardValidationError("A concentrate needs at least one main payable metal")
        if self.quotation_period is not None and not isinstance(self.quotation_period, ChoiceRight):
            raise ForwardValidationError("Expected a quotation-period choice right")
        self._check_tranches(set(names))
        object.__setattr__(self, "provisional_fraction", positive(self.provisional_fraction, "provisional fraction"))
        if self.provisional_fraction > 1:
            raise ForwardValidationError("A provisional payment cannot exceed the provisional value")
        if self.delivery is not None and not isinstance(self.delivery, MetalDeliveryTerms):
            raise ForwardValidationError("Expected metal delivery terms")

    def _check_tranches(self, names):
        tranches = tuple(self.tranches)
        if any(not isinstance(t, PricingTranche) for t in tranches):
            raise ForwardValidationError("Expected pricing tranches")
        if len({t.tranche_id for t in tranches}) != len(tranches):
            raise ForwardValidationError("Duplicate tranche")
        totals: dict[str, Decimal] = {}
        for tranche in tranches:
            if tranche.component not in names:
                raise ForwardValidationError(f"Tranche {tranche.tranche_id} prices an unknown component")
            totals[tranche.component] = totals.get(tranche.component, Decimal(0)) + tranche.share
        if any(total != 1 for total in totals.values()):
            raise ForwardValidationError("Each component's tranche shares must sum to one")
        object.__setattr__(self, "tranches", tranches)

    @property
    def currency(self) -> str:
        return self.instrument.pricing_terms.currency

    # -- quotation periods and tranches -------------------------------------

    def elected_quotation_period(self, elections: Iterable[ChoiceElection], *, as_of: datetime) -> str | None:
        """The elected (or defaulted) quotation period, or None while the election is still open."""
        if self.quotation_period is None:
            raise ForwardValidationError("No quotation-period election is agreed")
        return resolve_choice(self.quotation_period, elections, as_of=as_of).choice

    def component_price(self, component: str, tranche_prices: Mapping[str, object]):
        """A component's price as the share-weighted average of its tranches' prices."""
        tranches = [t for t in self.tranches if t.component == component]
        if not tranches:
            raise ForwardValidationError(f"{component} is not priced in tranches")
        if missing := {t.tranche_id for t in tranches} - set(tranche_prices):
            raise MissingForwardInputError(f"Unpriced tranches {sorted(missing)}")
        total = None
        for tranche in tranches:
            part = tranche_prices[tranche.tranche_id] * tranche.share
            total = part if total is None else total + part
        return total

    # -- settlement -----------------------------------------------------------

    def material(self, assay: ConcentrateAssay) -> MultiMetalConcentrateAssay:
        if not isinstance(assay, ConcentrateAssay):
            raise ForwardValidationError("Expected a concentrate assay")
        grades = assay.composition.mass_fractions
        required = {c.component for c in self.components} | {p.component for p in self.impurity_penalties}
        if missing := required - grades.keys():
            raise MissingForwardInputError(f"Missing assay components {sorted(missing)}")
        factors = {c.component: c.factors(grades[c.component]) for c in self.components}
        return MultiMetalConcentrateAssay(
            name=assay.assay_id, composition=assay.composition, moisture_fraction=assay.moisture_fraction,
            recovery_fractions={k: Decimal(1) for k in factors},
            deduction_fractions={k: v[0] for k, v in factors.items()},
            payable_fractions={k: v[1] for k, v in factors.items()},
        )

    def settle(self, assay: ConcentrateAssay, *, wet_tonnes, prices: Mapping[str, object]) -> ConcentrateSettlementRecord:
        """Value one lot from an assay, its wet tonnage and a price per component."""
        if missing := {c.component for c in self.components} - set(prices):
            raise MissingForwardInputError(f"Missing metal prices {sorted(missing)}")
        material = self.material(assay)
        wet = positive(wet_tonnes, "wet tonnes")
        dry = material.wet_to_dry_mass(Q_(wet, "wmt"))
        rate = f"{self.currency}/metric_ton"
        result = material.settle(
            dry, dict(prices), currency=self.currency,
            treatment_charge=Q_(self.treatment_charge_per_dry_tonne, rate),
            refining_charges={c.component: Q_(c.refining_charge_per_payable_tonne, rate) for c in self.components},
            impurity_penalties=self.impurity_penalties,
        )
        values = {name: _exact_decimal((Q_(kg, "kg") * prices[name]).to(self.currency).magnitude, name)
                  for name, kg in result.payable_kg.items()}
        return ConcentrateSettlementRecord(
            stage=assay.stage, assay_id=assay.assay_id, lot_id=assay.lot_id, wet_tonnes=wet,
            dry_tonnes=_exact_decimal(dry.to("metric_ton").magnitude, "dry tonnes"),
            payable_kg=dict(result.payable_kg), component_values=values,
            gross_value=_money(result.gross_value, self.currency),
            deductions=_money(result.deductions, self.currency), net_value=_money(result.net_value, self.currency),
        )

    def by_product_credits(self, record: ConcentrateSettlementRecord) -> Money:
        total = sum((record.component_values[name] for name in self.by_products), Decimal(0))
        return Money(amount=total, currency=self.currency)

    def provisional_invoice(self, assay: ConcentrateAssay, *, wet_tonnes, prices) -> ConcentrateInvoice:
        if assay.stage is not AssayStage.PROVISIONAL:
            raise ForwardValidationError("A provisional invoice uses a provisional assay")
        record = self.settle(assay, wet_tonnes=wet_tonnes, prices=prices)
        amount = Money(amount=record.net_value.amount * self.provisional_fraction, currency=self.currency)
        return ConcentrateInvoice(settlement=record, amount=amount, amount_due=amount)

    def final_invoice(self, assay: ConcentrateAssay, *, wet_tonnes, prices,
                      provisional: ConcentrateInvoice | None = None) -> ConcentrateInvoice:
        """Settle on the final assay; with a provisional invoice, only the balance is due."""
        if assay.stage is not AssayStage.FINAL:
            raise ForwardValidationError("A final invoice uses the final assay")
        if provisional is not None and provisional.settlement.lot_id != assay.lot_id:
            raise ForwardValidationError("The provisional invoice is for a different lot")
        record = self.settle(assay, wet_tonnes=wet_tonnes, prices=prices)
        due = record.net_value if provisional is None else record.net_value - provisional.amount
        return ConcentrateInvoice(settlement=record, amount=record.net_value, amount_due=due, supersedes=provisional)
