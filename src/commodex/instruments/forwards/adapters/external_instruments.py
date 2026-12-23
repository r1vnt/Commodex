"""External product definitions, ETRM/CTRM records and forward curve identifiers."""

from __future__ import annotations

from dataclasses import replace
from datetime import date

from ..base import ForwardProduct
from ..market_data.requirements import CurveAssignment, CurveKey
from ..metadata import SourceReference, forward_metadata
from ..references import (
    CommodityReference,
    GradeReference,
    LocationReference,
    SpecificationReference,
)
from . import trade_records

__all__ = ["curve_assignment", "etrm_record", "product"]


def product(data) -> ForwardProduct:
    extra = {"conventions": trade_records.convention(data["convention"])} if "convention" in data else {}
    return ForwardProduct(
        product_id=data["product_id"], commodity=CommodityReference(commodity_id=data["commodity_id"]),
        specification=SpecificationReference(specification_id=data["specification_id"],
                                             version=data.get("specification_version")),
        contract_type=data.get("contract_type", "outright"), **extra)


def etrm_record(data):
    """A contract from an ETRM/CTRM system, keeping the system, record id and record version as its source."""
    contract = trade_records.contract(data["contract"])
    source = SourceReference(system=data["system"], record_id=data["record_id"], version=data.get("record_version"))
    metadata = forward_metadata(source=source, base=contract.instrument.metadata)
    return replace(contract, instrument=replace(contract.instrument, metadata=metadata))


def curve_assignment(data) -> tuple[str | None, CurveKey, CurveAssignment]:
    """``(instrument_id, key, assignment)``. Identifiers only: no curve values are ever imported."""
    day = lambda name: date.fromisoformat(data[name]) if name in data else None
    key = CurveKey(
        commodity=CommodityReference(commodity_id=data["commodity_id"]), quotation_unit=data.get("quotation_unit"),
        quotation_currency=data.get("quotation_currency"), delivery_start=day("delivery_start"),
        delivery_end=day("delivery_end"),
        location=LocationReference(location_id=data["location_id"]) if "location_id" in data else None,
        grade=GradeReference(grade_id=data["grade_id"]) if "grade_id" in data else None)
    assignment = CurveAssignment(forward_curve_id=data.get("forward_curve_id"),
                                 discount_curve_id=data.get("discount_curve_id"), fx_curves=data.get("fx_curves", {}))
    return data.get("instrument_id"), key, assignment
