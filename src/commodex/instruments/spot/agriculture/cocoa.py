"""Cocoa bean count, fermentation, moisture and defect evidence."""

from dataclasses import dataclass

from ....core.units.assays.agriculture.softs import CocoaQualitySpec
from .common import AgriculturalSpot


@dataclass(frozen=True, slots=True, kw_only=True)
class CocoaSpot(AgriculturalSpot):
    quality_types = (CocoaQualitySpec,)
