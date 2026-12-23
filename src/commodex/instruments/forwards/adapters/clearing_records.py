"""Clearing records: the agreement or clearing house an instrument is collateralised under."""

from __future__ import annotations

from decimal import Decimal

from ..references import PartyReference
from ..settlement.collateral import CollateralAgreementReference

__all__ = ["clearing_record"]


def clearing_record(data) -> CollateralAgreementReference:
    """Margin amounts are supplied by the clearing house; nothing here calculates them."""
    extra = {"segregation": data["segregation"]} if "segregation" in data else {}
    return CollateralAgreementReference(
        agreement_id=data["agreement_id"], arrangement=data["arrangement"],
        party_a=PartyReference(party_id=data["party_a"]), party_b=PartyReference(party_id=data["party_b"]),
        instrument_ids=frozenset(data["instrument_ids"]), clearing_house_id=data.get("clearing_house_id"),
        minimum_transfer_amount=Decimal(data.get("minimum_transfer_amount", "0")), **extra)
