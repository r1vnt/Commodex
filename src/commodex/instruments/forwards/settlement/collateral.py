"""Collateral and clearing references for a forward, and externally supplied margin.

The forward records which collateral agreement or clearing house governs it.
Margin requirements are supplied from outside, by a clearing house or a
bilateral margin process, and turned into transfers with the existing
Cashflows margin builders. Nothing here calculates margin, models credit
exposure or optimises collateral.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import Decimal

from ...cashflows.financing.collateral_interest import (
    CollateralInterestSpec,
    build_collateral_interest,
)
from ...cashflows.margin.classification import (
    ClearingArrangementKind,
    CollateralAssetKind,
    CollateralSegregationKind,
    MarginSettlementModel,
    MarginTypeKind,
)
from ...cashflows.margin.collateral import (
    CollateralActionKind,
    CollateralTransferSpec,
    build_collateral_transfer,
)
from ...cashflows.margin.collateral_returns import (
    CollateralReturnSpec,
    build_collateral_return,
)
from ...cashflows.margin.initial_margin import (
    InitialMarginSpec,
    evaluate_initial_margin,
)
from ...cashflows.margin.variation_margin import (
    VariationMarginTransferSpec,
    build_variation_margin_transfer,
)
from ...cashflows.money import _exact_decimal
from ...specifications.identifiers import _text
from ..exceptions import ForwardValidationError
from ..references import PartyReference

__all__ = [
    "ClearingArrangementKind",
    "CollateralAgreementReference",
    "CollateralAssetKind",
    "CollateralMovement",
    "InitialMarginRequirement",
    "VariationMarginRequirement",
    "collateral_interest",
    "collateral_movement",
    "collateral_return",
    "initial_margin_transfer",
    "variation_margin_transfer",
]


@dataclass(frozen=True, slots=True, kw_only=True)
class CollateralAgreementReference:
    """A bilateral collateral agreement or a clearing house's rules, by reference.

    ``party_a`` and ``party_b`` are the two parties to the agreement; for a
    cleared forward ``party_b`` is the clearing house or clearing member.
    """

    agreement_id: str
    arrangement: ClearingArrangementKind
    party_a: PartyReference
    party_b: PartyReference
    instrument_ids: frozenset[str] = field(default_factory=frozenset)
    clearing_house_id: str | None = None
    minimum_transfer_amount: Decimal = Decimal(0)
    segregation: CollateralSegregationKind = CollateralSegregationKind.SEGREGATED_INDIVIDUAL
    interest_terms_reference: str | None = None
    eligibility_reference: str | None = None

    def __post_init__(self):
        object.__setattr__(self, "agreement_id", _text(self.agreement_id, "agreement_id"))
        object.__setattr__(self, "arrangement", ClearingArrangementKind(self.arrangement))
        object.__setattr__(self, "segregation", CollateralSegregationKind(self.segregation))
        object.__setattr__(self, "instrument_ids", frozenset(self.instrument_ids))
        object.__setattr__(self, "minimum_transfer_amount",
                           _exact_decimal(self.minimum_transfer_amount, "minimum_transfer_amount"))
        if self.minimum_transfer_amount < 0:
            raise ForwardValidationError("The minimum transfer amount cannot be negative")
        if self.party_a == self.party_b:
            raise ForwardValidationError("An agreement needs two distinct parties")
        if (self.arrangement is ClearingArrangementKind.CENTRALLY_CLEARED) != bool(self.clearing_house_id):
            raise ForwardValidationError("A cleared forward, and only a cleared forward, names its clearing house")

    def check(self, instrument_id: str | None, *parties: PartyReference):
        if instrument_id is not None and self.instrument_ids and instrument_id not in self.instrument_ids:
            raise ForwardValidationError(f"{instrument_id} is not covered by agreement {self.agreement_id}")
        for party in parties:
            if party not in (self.party_a, self.party_b):
                raise ForwardValidationError(f"{party.party_id} is not a party to agreement {self.agreement_id}")

    def other(self, party: PartyReference) -> PartyReference:
        self.check(None, party)
        return self.party_b if party == self.party_a else self.party_a


@dataclass(frozen=True, slots=True, kw_only=True)
class InitialMarginRequirement:
    """Initial margin set by the clearing house or agreed margin process; ``required`` is the total."""

    requirement_id: str
    agreement_id: str
    poster: PartyReference
    currency: str
    required: Decimal
    posted: Decimal
    as_of: datetime
    source: str

    def __post_init__(self):
        object.__setattr__(self, "source", _text(self.source, "source"))
        for name in ("required", "posted"):
            object.__setattr__(self, name, _exact_decimal(getattr(self, name), name))
            if getattr(self, name) < 0:
                raise ForwardValidationError(f"{name} margin cannot be negative")


@dataclass(frozen=True, slots=True, kw_only=True)
class VariationMarginRequirement:
    """Variation margin supplied from outside; ``signed_for_party_a`` is what party A receives."""

    requirement_id: str
    agreement_id: str
    currency: str
    signed_for_party_a: Decimal
    determination_date: date
    source: str
    settlement_model: MarginSettlementModel = MarginSettlementModel.COLLATERALISED_TO_MARKET

    def __post_init__(self):
        object.__setattr__(self, "source", _text(self.source, "source"))
        object.__setattr__(self, "signed_for_party_a", _exact_decimal(self.signed_for_party_a, "signed_for_party_a"))


def _agreement(agreement, requirement, instrument_id):
    if not isinstance(agreement, CollateralAgreementReference):
        raise ForwardValidationError("Supply the collateral agreement reference")
    if requirement is not None and requirement.agreement_id != agreement.agreement_id:
        raise ForwardValidationError("The requirement was issued under another agreement")
    agreement.check(instrument_id)


def initial_margin_transfer(agreement: CollateralAgreementReference, requirement: InitialMarginRequirement, *,
                            instrument_id: str, payment_date, asset_kind=CollateralAssetKind.CASH, **asset):
    """Post or release the difference between required and posted initial margin."""
    _agreement(agreement, requirement, instrument_id)
    return evaluate_initial_margin(InitialMarginSpec(
        transfer_id=requirement.requirement_id, instrument_id=instrument_id, currency=requirement.currency,
        poster=requirement.poster, receiver=agreement.other(requirement.poster), payment_or_delivery_date=payment_date,
        required_initial_margin=requirement.required, posted_initial_margin=requirement.posted,
        minimum_transfer_amount=agreement.minimum_transfer_amount, asset_kind=CollateralAssetKind(asset_kind),
        segregation=agreement.segregation, clearing_arrangement=agreement.arrangement, **asset,
    ))


def variation_margin_transfer(agreement: CollateralAgreementReference, requirement: VariationMarginRequirement, *,
                              instrument_id: str, payment_date, asset_kind=CollateralAssetKind.CASH, **asset):
    _agreement(agreement, requirement, instrument_id)
    return build_variation_margin_transfer(VariationMarginTransferSpec(
        transfer_id=requirement.requirement_id, instrument_id=instrument_id, currency=requirement.currency,
        party_a=agreement.party_a, party_b=agreement.party_b, determination_date=requirement.determination_date,
        payment_or_delivery_date=payment_date, signed_variation_for_party_a=requirement.signed_for_party_a,
        settlement_model=requirement.settlement_model, clearing_arrangement=agreement.arrangement,
        segregation=agreement.segregation, asset_kind=CollateralAssetKind(asset_kind),
        minimum_transfer_amount=agreement.minimum_transfer_amount, **asset,
    ))


@dataclass(frozen=True, slots=True, kw_only=True)
class CollateralMovement:
    """A cash or non-cash collateral delivery instructed under the agreement."""

    movement_id: str
    deliverer: PartyReference
    currency: str
    amount_or_value: Decimal
    date: date | None
    margin_type: MarginTypeKind = MarginTypeKind.VARIATION_MARGIN
    action: CollateralActionKind = CollateralActionKind.POST
    asset_kind: CollateralAssetKind = CollateralAssetKind.CASH
    asset_identifier: str | None = None
    quantity_or_par_value: Decimal | None = None


def collateral_movement(agreement: CollateralAgreementReference, movement: CollateralMovement, *, instrument_id):
    """Cash collateral becomes a cashflow; non-cash collateral becomes a delivery obligation."""
    _agreement(agreement, None, instrument_id)
    return build_collateral_transfer(CollateralTransferSpec(
        transfer_id=movement.movement_id, instrument_id=instrument_id, margin_type=MarginTypeKind(movement.margin_type),
        action=CollateralActionKind(movement.action), asset_kind=CollateralAssetKind(movement.asset_kind),
        currency=movement.currency, deliverer=movement.deliverer, receiver=agreement.other(movement.deliverer),
        amount_or_supplied_value=movement.amount_or_value, payment_or_delivery_date=movement.date,
        asset_identifier=movement.asset_identifier, quantity_or_par_value=movement.quantity_or_par_value,
        segregation=agreement.segregation, clearing_arrangement=agreement.arrangement,
    ))


def collateral_return(agreement: CollateralAgreementReference, *, return_id, instrument_id, poster, currency,
                      posted_balance, requested, payment_date, allow_partial=True, **asset):
    """Return collateral to ``poster``, never more than is posted unless partial returns are refused."""
    _agreement(agreement, None, instrument_id)
    return build_collateral_return(CollateralReturnSpec(
        return_id=return_id, instrument_id=instrument_id, currency=currency, collateral_holder=agreement.other(poster),
        collateral_poster=poster, payment_or_delivery_date=payment_date, posted_balance=posted_balance,
        requested_return_amount=requested, allow_partial_cap_to_balance=allow_partial,
        segregation=agreement.segregation, clearing_arrangement=agreement.arrangement, **asset,
    ))


def collateral_interest(agreement: CollateralAgreementReference, spec: CollateralInterestSpec, observations=None):
    """Interest on posted cash collateral, using the agreement's parties and the shared interest builder."""
    if not isinstance(spec, CollateralInterestSpec):
        raise ForwardValidationError("Supply a collateral interest specification")
    _agreement(agreement, None, str(spec.instrument_id))
    agreement.check(str(spec.instrument_id), spec.collateral_holder, spec.collateral_poster)
    return build_collateral_interest(spec, observations=observations)
