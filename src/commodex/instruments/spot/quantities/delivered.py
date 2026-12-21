"""Quantities reported at distinct physical handover points."""

from ...observables.quantities.types import QuantityStage
from .measured import record_quantity


def delivered_quantity(value, unit, **details):
    return record_quantity(value, unit, stage=QuantityStage.DELIVERED, **details)


def loaded_quantity(value, unit, **details):
    return record_quantity(value, unit, stage=QuantityStage.LOADED, **details)


def discharged_quantity(value, unit, **details):
    return record_quantity(value, unit, stage=QuantityStage.DISCHARGED, **details)
