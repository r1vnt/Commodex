"""Forward economic components use the Base leg model directly."""

from ..base.types import InstrumentLeg, InstrumentObligation, ObservationRequirement

ForwardLeg = InstrumentLeg
__all__ = ["ForwardLeg", "InstrumentObligation", "ObservationRequirement"]
