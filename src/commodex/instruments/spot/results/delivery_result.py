"""Scheduled delivery and supplied performance remain independently identifiable."""

from dataclasses import dataclass

from ..delivery import SpotDeliveryObligation
from ..resolution.trade_date import SpotDateResolution


@dataclass(frozen=True, slots=True, kw_only=True)
class SpotDeliveryResult:
    date_resolution: SpotDateResolution | None
    obligation: SpotDeliveryObligation | None

    @property
    def dates(self):
        return self.date_resolution.dates if self.date_resolution else None

    @property
    def locations(self):
        return self.obligation.locations if self.obligation else None

    @property
    def records(self):
        return self.obligation.state.records if self.obligation else ()
