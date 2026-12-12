from typing import Protocol


class PricingObservationProvider(Protocol):
    def get_observations(self, benchmark_id, period, as_of): ...


class DeliveryIntervalProvider(Protocol):
    def get_delivery_intervals(self, period, as_of): ...


class QuantityNormaliser(Protocol):
    def __call__(self, quantity_interval, target_unit, as_of): ...
