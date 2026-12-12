"""External systems supply observations, exposure multipliers and deterministic extensions."""

from typing import Protocol


class RollObservationProvider(Protocol):
    def get_observations(self, contract_ids, observation_types, start, end, as_of): ...
    def get_latest_observation(self, contract_id, observation_type, as_of): ...
    def get_available_contracts(self, product_id, as_of): ...


class ContractUniverseProvider(Protocol):
    def get_roll_contracts(self, product_id, as_of): ...


class ExposureNormaliser(Protocol):
    def normalise(self, exposure_spec, target_unit, target_currency, as_of): ...
