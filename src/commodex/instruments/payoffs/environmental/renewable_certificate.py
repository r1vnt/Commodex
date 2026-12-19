"""Renewable energy certificate (GO, REC, I-REC, REGO) entitlement and monetisation payoff (Section 25.1)."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from typing import Any

from ...observables.environmental.types import CertificateKind
from ...specifications.identifiers import _text
from ..enums import EvaluationStatus, PayoffOutcomeType
from ..linear.base import _extract_mode, apply_rounding, resolve_linear_input
from ..primitives.types import _exact_decimal
from ..types import PayoffDependency, PayoffResult
from .base import (
    BaseEnvironmentalPayoff,
    EnvironmentalSettlementMode,
    EnvironmentalUnitIdentity,
    ensure_environmental_fungibility,
    resolve_environmental_object,
)

__all__ = ("RenewableCertificatePayoff",)

_ZERO = Decimal("0")


@dataclass(frozen=True, kw_only=True)
class RenewableCertificatePayoff(BaseEnvironmentalPayoff):
    """Entitlement transfer and/or monetisation of energy attribute certificates (GO, REC, I-REC, REGO).

    Strictly enforces non-fungibility across certificate regimes (e.g. EU GO != US REC != UK REGO)
    even though all are denominated in MWh.
    """

    entitlement_identity: EnvironmentalUnitIdentity
    settlement_mode: EnvironmentalSettlementMode = EnvironmentalSettlementMode.COMPOSITE
    certificate_quantity: Decimal | None = None
    certificate_quantity_key: str | None = None
    generation_quantity_key: str | None = None  # Alternative: derive certificates = Q_gen * certificates_per_mwh
    certificates_per_generation_unit: Decimal = Decimal("1")
    certificate_price: Decimal | None = None
    certificate_price_key: str | None = None
    delivered_identity_key: str | None = None
    require_same_vintage: bool = True

    def __post_init__(self) -> None:
        super().__post_init__()
        if not isinstance(self.entitlement_identity, EnvironmentalUnitIdentity):
            raise TypeError("RenewableCertificatePayoff requires an explicit EnvironmentalUnitIdentity")
        if self.entitlement_identity.certificate_kind is None:
            raise ValueError("RenewableCertificatePayoff requires entitlement_identity.certificate_kind to be set")
        sm = (
            self.settlement_mode
            if isinstance(self.settlement_mode, EnvironmentalSettlementMode)
            else EnvironmentalSettlementMode(str(self.settlement_mode))
        )
        object.__setattr__(self, "settlement_mode", sm)
        if self.certificate_quantity is not None:
            cq = _exact_decimal(self.certificate_quantity, "certificate_quantity")
            if cq < _ZERO:
                raise ValueError("certificate_quantity must be >= 0")
            object.__setattr__(self, "certificate_quantity", cq)
        if self.certificate_quantity_key is not None:
            object.__setattr__(
                self, "certificate_quantity_key", _text(self.certificate_quantity_key, "certificate_quantity_key")
            )
        if self.generation_quantity_key is not None:
            object.__setattr__(
                self, "generation_quantity_key", _text(self.generation_quantity_key, "generation_quantity_key")
            )
        if self.certificate_quantity is None and self.certificate_quantity_key is None and self.generation_quantity_key is None:
            raise ValueError(
                "RenewableCertificatePayoff requires certificate_quantity, certificate_quantity_key, or generation_quantity_key"
            )
        cpg = _exact_decimal(self.certificates_per_generation_unit, "certificates_per_generation_unit")
        if cpg <= _ZERO:
            raise ValueError("certificates_per_generation_unit must be > 0")
        object.__setattr__(self, "certificates_per_generation_unit", cpg)
        if self.certificate_price is not None:
            object.__setattr__(self, "certificate_price", _exact_decimal(self.certificate_price, "certificate_price"))
        if self.certificate_price_key is not None:
            object.__setattr__(self, "certificate_price_key", _text(self.certificate_price_key, "certificate_price_key"))
        if sm in (EnvironmentalSettlementMode.CASH, EnvironmentalSettlementMode.COMPOSITE):
            if self.certificate_price is None and self.certificate_price_key is None:
                raise ValueError("Cash or composite certificate settlement requires certificate_price or certificate_price_key")
        if self.delivered_identity_key is not None:
            object.__setattr__(self, "delivered_identity_key", _text(self.delivered_identity_key, "delivered_identity_key"))

    def get_dependencies(self) -> tuple[PayoffDependency, ...]:
        deps: list[PayoffDependency] = []
        for name, key in (
            ("certificate_quantity", self.certificate_quantity_key),
            ("generation_quantity", self.generation_quantity_key),
            ("certificate_price", self.certificate_price_key),
            ("delivered_identity", self.delivered_identity_key),
        ):
            if key is not None:
                deps.append(
                    PayoffDependency(
                        dependency_id=f"{self.payoff_id}:{name}",
                        dependency_kind="environmental_observable",
                        target_reference=key,
                    )
                )
        return tuple(deps)

    def evaluate(self, context: Any) -> PayoffResult:
        eval_mode = _extract_mode(context)
        if self.delivered_identity_key is not None:
            del_id, ok_id = resolve_environmental_object(context, self.delivered_identity_key)
            if not ok_id or del_id is None:
                return PayoffResult(
                    payoff_id=self.payoff_id,
                    status=EvaluationStatus.UNRESOLVED,
                    outcome_type=PayoffOutcomeType.ENTITLEMENT,
                    mode=eval_mode,
                    value=None,
                    currency=self.currency,
                    unresolved_requirements=(self.delivered_identity_key,),
                )
            ensure_environmental_fungibility(
                self.entitlement_identity, del_id, require_same_vintage=self.require_same_vintage
            )

        missing: list[str] = []
        cert_qty: Decimal | None = None
        if self.generation_quantity_key is not None:
            gen, ok_g = resolve_linear_input(context, self.generation_quantity_key)
            if not ok_g or gen is None:
                missing.append(self.generation_quantity_key)
            else:
                cert_qty = gen * self.certificates_per_generation_unit
        else:
            cert_qty, ok_q = resolve_linear_input(
                context,
                self.certificate_quantity_key,
                static_value=None if self.certificate_quantity_key is not None else self.certificate_quantity,
                is_parameter=True,
            )
            if not ok_q or cert_qty is None:
                missing.append(self.certificate_quantity_key or "certificate_quantity")

        px: Decimal | None = None
        if self.settlement_mode in (EnvironmentalSettlementMode.CASH, EnvironmentalSettlementMode.COMPOSITE):
            px, ok_p = resolve_linear_input(
                context,
                self.certificate_price_key,
                static_value=None if self.certificate_price_key is not None else self.certificate_price,
                is_parameter=True,
            )
            if not ok_p or px is None:
                missing.append(self.certificate_price_key or "certificate_price")

        if missing or cert_qty is None:
            return PayoffResult(
                payoff_id=self.payoff_id,
                status=EvaluationStatus.UNRESOLVED,
                outcome_type=PayoffOutcomeType.ENTITLEMENT
                if self.settlement_mode is EnvironmentalSettlementMode.ENTITLEMENT_TRANSFER
                else PayoffOutcomeType.COMPOSITE,
                mode=eval_mode,
                value=None,
                currency=self.currency,
                unresolved_requirements=tuple(missing),
            )

        if self.settlement_mode is EnvironmentalSettlementMode.ENTITLEMENT_TRANSFER:
            return PayoffResult(
                payoff_id=self.payoff_id,
                status=EvaluationStatus.COMPLETE,
                outcome_type=PayoffOutcomeType.ENTITLEMENT,
                mode=eval_mode,
                value=None,
                quantity=cert_qty * self.contract_multiplier * self.position_side.sign,
                unit=self.entitlement_identity.unit,
                currency=self.currency,
                diagnostics=(
                    f"certificate={self.entitlement_identity.canonical_label}",
                    f"certificate_kind={self.entitlement_identity.certificate_kind.value if self.entitlement_identity.certificate_kind else ''}",
                ),
            )

        assert px is not None
        cash_val = apply_rounding(
            cert_qty * px * self.contract_multiplier * self.position_side.sign, self.rounding, unit=self.currency
        )
        outcome = (
            PayoffOutcomeType.CASH
            if self.settlement_mode is EnvironmentalSettlementMode.CASH
            else PayoffOutcomeType.COMPOSITE
        )
        return PayoffResult(
            payoff_id=self.payoff_id,
            status=EvaluationStatus.COMPLETE,
            outcome_type=outcome,
            mode=eval_mode,
            value=cash_val,
            quantity=cert_qty * self.contract_multiplier,
            unit=self.entitlement_identity.unit,
            currency=self.currency,
            diagnostics=(f"certificate={self.entitlement_identity.canonical_label}",),
        )
