"""Quality-adjusted physical invoice delegating formulas to Core Conventions (Section 18.3)."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from typing import Any

from ....core.conventions.quality import (
    QualityAdjustmentRule,
    QualityRejectionRule,
    evaluate_quality_adjustment,
)
from ....core.conventions.settlement.differential import (
    PriceDifferential,
    apply_differentials,
)
from ...specifications.identifiers import _text
from ..enums import EvaluationStatus, PayoffOutcomeType
from ..linear.base import _extract_mode, apply_rounding, resolve_linear_input
from ..primitives.types import _exact_decimal
from ..types import PayoffDependency, PayoffResult
from .base import (
    BasePhysicalPayoff,
    PhysicalElementKind,
    PhysicalPayoffElement,
    PhysicalPayoffOutcome,
)

__all__ = (
    "QualityAttributeRuleBinding",
    "QualityAdjustedInvoicePayoff",
)


@dataclass(frozen=True, slots=True, kw_only=True)
class QualityAttributeRuleBinding:
    """Binds an observed quality assay key to a Core Conventions :class:`QualityAdjustmentRule`."""

    attribute_name: str
    observable_key: str
    adjustment_rule: QualityAdjustmentRule
    target_value: Decimal | None = None
    rejection_rule: QualityRejectionRule | None = None

    def __post_init__(self) -> None:
        object.__setattr__(self, "attribute_name", _text(self.attribute_name, "attribute_name"))
        object.__setattr__(self, "observable_key", _text(self.observable_key, "observable_key"))
        if not isinstance(self.adjustment_rule, QualityAdjustmentRule):
            raise TypeError("adjustment_rule must be a Core Conventions QualityAdjustmentRule")
        if self.target_value is not None:
            object.__setattr__(self, "target_value", _exact_decimal(self.target_value, "target_value"))
        if self.rejection_rule is not None and not isinstance(self.rejection_rule, QualityRejectionRule):
            raise TypeError("rejection_rule must be a Core Conventions QualityRejectionRule or None")


@dataclass(frozen=True, kw_only=True)
class QualityAdjustedInvoicePayoff(BasePhysicalPayoff):
    """Quality- and location-adjusted invoice ``V = Q_accepted * P_adj + C`` (Section 18.3).

    Delegates additive penalties, piecewise premiums, multiplicative factors, and location/freight
    differentials directly to Core Conventions ``quality`` and ``settlement.differential``.
    """

    benchmark_key: str
    quality_bindings: tuple[QualityAttributeRuleBinding, ...] = ()
    differentials: tuple[PriceDifferential, ...] = ()

    def __post_init__(self) -> None:
        super().__post_init__()
        object.__setattr__(self, "benchmark_key", _text(self.benchmark_key, "benchmark_key"))
        qbs = tuple(self.quality_bindings)
        for qb in qbs:
            if not isinstance(qb, QualityAttributeRuleBinding):
                raise TypeError("All quality_bindings must be QualityAttributeRuleBinding instances")
        object.__setattr__(self, "quality_bindings", qbs)
        ds = tuple(self.differentials)
        for d in ds:
            if not isinstance(d, PriceDifferential):
                raise TypeError("All differentials must be Core Conventions PriceDifferential instances")
        object.__setattr__(self, "differentials", ds)

    def get_underlying_references(self) -> tuple[str, ...]:
        refs = [self.commodity_reference, self.benchmark_key]
        if self.quantity_key is not None:
            refs.append(self.quantity_key)
        for qb in self.quality_bindings:
            refs.append(qb.observable_key)
        return tuple(dict.fromkeys(refs))

    def get_dependencies(self) -> tuple[PayoffDependency, ...]:
        deps: list[PayoffDependency] = [
            PayoffDependency(
                dependency_id=f"{self.payoff_id}:benchmark",
                dependency_kind="benchmark",
                target_reference=self.benchmark_key,
            )
        ]
        for qb in self.quality_bindings:
            deps.append(
                PayoffDependency(
                    dependency_id=f"{self.payoff_id}:quality:{qb.attribute_name}",
                    dependency_kind="quality_assay",
                    target_reference=qb.observable_key,
                )
            )
        return tuple(deps)

    def _resolve_price_and_quality(
        self, context: Any
    ) -> tuple[Decimal | None, bool, tuple[tuple[str, Decimal], ...], tuple[str, ...], tuple[str, ...]]:
        bp, ok_bp = resolve_linear_input(context, self.benchmark_key)
        missing: list[str] = []
        if not ok_bp or bp is None:
            missing.append(self.benchmark_key)

        measured: list[tuple[QualityAttributeRuleBinding, Decimal]] = []
        for qb in self.quality_bindings:
            val, ok_v = resolve_linear_input(context, qb.observable_key)
            if not ok_v or val is None:
                missing.append(qb.observable_key)
            else:
                measured.append((qb, val))

        if missing or bp is None:
            return None, False, (), tuple(dict.fromkeys(missing)), ()

        # Apply location / contractual differentials via Core Conventions
        bench_unit = self.price_unit or f"{self.currency}/{self.quantity_unit}"
        diff_res = apply_differentials(
            bp,
            benchmark_unit=bench_unit,
            differentials=self.differentials,
            benchmark_id=self.benchmark_key,
        )
        running_price = diff_res.physical_price
        quality_deltas: list[tuple[str, Decimal]] = []
        rejected = False
        diags: list[str] = [
            f"benchmark_price={format(bp.normalize(), 'f')}",
            f"post_differential_price={format(running_price.normalize(), 'f')}",
        ]

        for qb, m_val in measured:
            if qb.rejection_rule is not None:
                rr = qb.rejection_rule
                if (rr.minimum_limit is not None and m_val < rr.minimum_limit) or (
                    rr.maximum_limit is not None and m_val > rr.maximum_limit
                ):
                    rejected = True
                    diags.append(f"rejected_attribute={qb.attribute_name}:{format(m_val.normalize(), 'f')}")
            qres = evaluate_quality_adjustment(qb.adjustment_rule, m_val, target_value=qb.target_value)
            if qres.is_multiplicative:
                prev = running_price
                running_price = running_price * qres.value
                delta = running_price - prev
            else:
                delta = qres.value
                running_price = running_price + delta
            quality_deltas.append((qb.attribute_name, delta))
            diags.append(f"quality_delta[{qb.attribute_name}]={format(delta.normalize(), 'f')}")

        diags.append(f"adjusted_price={format(running_price.normalize(), 'f')}")
        return running_price, rejected, tuple(quality_deltas), (), tuple(diags)

    def _resolve_unit_price(self, context: Any) -> tuple[Decimal | None, tuple[str, ...], tuple[str, ...]]:
        price, _, _, miss, diags = self._resolve_price_and_quality(context)
        return price, miss, diags

    def evaluate_physical(self, context: Any) -> PhysicalPayoffOutcome | None:
        qty, q_miss = self._resolve_quantity(context)
        price, rejected, q_deltas, p_miss, p_diags = self._resolve_price_and_quality(context)
        if q_miss or p_miss or qty is None or price is None:
            return None
        if rejected:
            # Cargo rejected under contractual acceptance condition -> zero accepted quantity & invoice
            rej_elem = PhysicalPayoffElement(
                element_id=f"{self.payoff_id}:cargo_rejected",
                kind=PhysicalElementKind.RESIDUAL_PERFORMANCE_OBLIGATION,
                description="Delivery rejected due to off-specification quality breach",
                quantity=qty,
                quantity_unit=self.quantity_unit,
                commodity_reference=self.commodity_reference,
            )
            return PhysicalPayoffOutcome(
                side=self.side,
                commodity_reference=self.commodity_reference,
                quantity=Decimal("0"),
                quantity_unit=self.quantity_unit,
                unit_price=price,
                price_unit=self.price_unit or f"{self.currency}/{self.quantity_unit}",
                invoice_value=Decimal("0"),
                party_cash_flow=Decimal("0"),
                party_physical_quantity=Decimal("0"),
                currency=self.currency,
                elements=(),
                residual_obligations=(rej_elem,),
                diagnostics=("acceptance_status=REJECTED", *p_diags),
            )

        adj_total, adj_elems, a_miss = self._resolve_adjustments(qty, context)
        if a_miss:
            return None

        invoice_val = apply_rounding(qty * price + adj_total, self.rounding, unit=self.currency)
        party_cash = invoice_val * self.side.cash_sign
        party_phys = qty * self.side.physical_sign

        phys_elem = PhysicalPayoffElement(
            element_id=f"{self.payoff_id}:commodity",
            kind=PhysicalElementKind.COMMODITY_DELIVERY,
            description=f"{'Receive' if self.side.physical_sign > 0 else 'Deliver'} {self.commodity_reference}",
            quantity=party_phys,
            quantity_unit=self.quantity_unit,
            commodity_reference=self.commodity_reference,
        )
        cash_elem = PhysicalPayoffElement(
            element_id=f"{self.payoff_id}:cash_invoice",
            kind=PhysicalElementKind.CASH_PAYMENT,
            description="Quality-adjusted contractual invoice",
            cash_amount=party_cash,
            currency=self.currency,
        )
        q_elems = tuple(
            PhysicalPayoffElement(
                element_id=f"{self.payoff_id}:quality:{attr}",
                kind=PhysicalElementKind.QUALITY_ADJUSTMENT,
                description=f"Quality adjustment for {attr}",
                cash_amount=(qty * delta) * self.side.cash_sign,
                currency=self.currency,
            )
            for attr, delta in q_deltas
            if delta != Decimal("0")
        )
        return PhysicalPayoffOutcome(
            side=self.side,
            commodity_reference=self.commodity_reference,
            quantity=qty,
            quantity_unit=self.quantity_unit,
            unit_price=price,
            price_unit=self.price_unit or f"{self.currency}/{self.quantity_unit}",
            invoice_value=invoice_val,
            party_cash_flow=party_cash,
            party_physical_quantity=party_phys,
            currency=self.currency,
            elements=(phys_elem, cash_elem, *q_elems, *adj_elems),
            diagnostics=("acceptance_status=ACCEPTED", *p_diags),
        )
