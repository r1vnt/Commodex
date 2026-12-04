"""Typed request objects for domain-specific commodity conversion routing."""
from __future__ import annotations

from abc import ABC, abstractmethod
from collections.abc import Mapping
from dataclasses import dataclass, field
from decimal import Decimal
from types import MappingProxyType
from typing import TYPE_CHECKING, Any

import pint

from commodex.core.units.config import ConversionPolicy, resolve_conversion_policy
from commodex.core.units.exceptions import MissingReferenceConditionsError, UnsupportedConversionError
from commodex.core.units.registry import parse_unit, validate_registry_quantity

if TYPE_CHECKING:
    from commodex.core.units.assays.energy.natural_gas import GasAssay
    from commodex.core.units.assays.energy.petroleum import LiquidCorrectionMethod, LiquidState
    from commodex.core.units.heat_content import HeatContentAssay
    from commodex.core.units.processing import GenerationProcess
    from commodex.core.units.reference_conditions import GasReferenceConditions
    from commodex.core.units.registry import Quantity, Unit


def _validate_request_endpoints(quantity: Any, target_unit: Any, policy: Any, strict: Any) -> ConversionPolicy:
    if not isinstance(quantity, pint.Quantity):
        raise TypeError(f"Expected pint.Quantity, got {type(quantity).__name__}")
    validate_registry_quantity(quantity)
    parse_unit(target_unit)
    return resolve_conversion_policy(policy=policy, strict=strict)


class ConversionRequest(ABC):
    """Abstract base class for typed commodity conversion requests."""

    __slots__ = ()

    @property
    @abstractmethod
    def resolved_policy(self) -> ConversionPolicy:
        """Effective conversion policy for this request."""

    @abstractmethod
    def execute(self) -> Any:
        """Execute this conversion request via its dedicated domain handler."""


@dataclass(frozen=True, slots=True)
class PhysicalConversionRequest(ConversionRequest):
    """Typed request for physical unit, density, pressure-datum, and bulk-basis conversions."""

    quantity: Quantity
    target_unit: str | Unit
    assay: Any = None
    basis: str | None = None
    moisture_fraction: float | Decimal | None = None
    grade: float | Decimal | None = None
    component: str = "Fe"
    p_atm: Quantity | float | Decimal | None = None
    atmospheric_pressure: Quantity | float | Decimal | None = None
    api_gravity: float | None = None
    specific_gravity: float | None = None
    bbl_per_mt: float | None = None
    policy: ConversionPolicy | str | None = None
    strict: bool | None = None
    return_metadata: bool = False
    uncertainties: Any = None
    covariance: Any = None
    correlations: Any = None

    def __post_init__(self) -> None:
        _validate_request_endpoints(self.quantity, self.target_unit, self.policy, self.strict)

    @property
    def resolved_policy(self) -> ConversionPolicy:
        return resolve_conversion_policy(policy=self.policy, strict=self.strict)

    def execute(self) -> Any:
        from commodex.core.units.conversions import _execute_physical_request

        return _execute_physical_request(self)


@dataclass(frozen=True, slots=True)
class FinancialConversionRequest(ConversionRequest):
    """Typed request for FX currency conversions, price-quote arbitrage, and settlement rounding."""

    quantity: Quantity
    target_unit: str | Unit
    rates: Mapping[tuple[str, str] | str, Any] | None = None
    base_currency: str = "USD"
    source_currency: str | None = None
    target_currency: str | None = None
    quantize_settlement: bool = False
    assay: Any = None
    basis: str | None = None
    active_only: bool | None = None
    product: str | None = None
    policy: ConversionPolicy | str | None = None
    strict: bool | None = None
    return_metadata: bool = False
    uncertainties: Any = None
    covariance: Any = None
    correlations: Any = None

    def __post_init__(self) -> None:
        _validate_request_endpoints(self.quantity, self.target_unit, self.policy, self.strict)

    @property
    def resolved_policy(self) -> ConversionPolicy:
        return resolve_conversion_policy(policy=self.policy, strict=self.strict)

    def execute(self) -> Any:
        from commodex.core.units.conversions import _execute_financial_request

        return _execute_financial_request(self)


@dataclass(frozen=True, slots=True)
class GasConversionRequest(ConversionRequest):
    """Typed request for contractual gas reference-volume and gas heating-value conversions."""

    quantity: Quantity
    target_unit: str | Unit
    source_reference: GasReferenceConditions | None = None
    target_reference: GasReferenceConditions | None = None
    gas_conservation: str = "dry_gas"
    assay: GasAssay | None = None
    btu_per_scf: float | None = None
    basis: str | None = None
    policy: ConversionPolicy | str | None = None
    strict: bool | None = None
    return_metadata: bool = False
    uncertainties: Any = None
    covariance: Any = None
    correlations: Any = None

    def __post_init__(self) -> None:
        _validate_request_endpoints(self.quantity, self.target_unit, self.policy, self.strict)
        if (self.source_reference is None) != (self.target_reference is None):
            raise MissingReferenceConditionsError("Both source_reference and target_reference are required.")
        if self.source_reference is not None and (self.assay is not None or self.btu_per_scf is not None or self.basis is not None):
            raise UnsupportedConversionError(
                "Gas reference-state routing cannot be combined with gas calorific assay overrides."
            )
        if self.source_reference is None and self.gas_conservation != "dry_gas":
            raise MissingReferenceConditionsError("gas_conservation requires source_reference and target_reference.")

    @property
    def resolved_policy(self) -> ConversionPolicy:
        return resolve_conversion_policy(policy=self.policy, strict=self.strict)

    def execute(self) -> Any:
        from commodex.core.units.conversions import _execute_gas_request

        return _execute_gas_request(self)


@dataclass(frozen=True, slots=True)
class ThermalConversionRequest(ConversionRequest):
    """Typed request for calorific HHV/LHV/GCV/NCV fuel-to-energy and energy-density conversions."""

    quantity: Quantity
    target_unit: str | Unit
    assay: Any = None
    heat_content: HeatContentAssay | None = None
    basis: str | None = None
    analytical_basis: str | None = None
    heat_overrides: Mapping[str, Any] = field(default_factory=dict)
    policy: ConversionPolicy | str | None = None
    strict: bool | None = None
    return_metadata: bool = False
    uncertainties: Any = None
    covariance: Any = None
    correlations: Any = None

    def __post_init__(self) -> None:
        _validate_request_endpoints(self.quantity, self.target_unit, self.policy, self.strict)
        object.__setattr__(self, "heat_overrides", MappingProxyType(dict(self.heat_overrides)))

    @property
    def resolved_policy(self) -> ConversionPolicy:
        return resolve_conversion_policy(policy=self.policy, strict=self.strict)

    def execute(self) -> Any:
        from commodex.core.units.conversions import _execute_thermal_request

        return _execute_thermal_request(self)


@dataclass(frozen=True, slots=True)
class CustodyTransferRequest(ConversionRequest):
    """Typed request for liquid CTPL / VCF custody-transfer volume and price conversions."""

    quantity: Quantity
    target_unit: str | Unit
    assay: Any = None
    liquid_method: LiquidCorrectionMethod | None = None
    liquid_observed_state: LiquidState | None = None
    observed_temp: float | Quantity | None = None
    rates: Mapping[tuple[str, str] | str, Any] | None = None
    base_currency: str = "USD"
    source_currency: str | None = None
    target_currency: str | None = None
    quantize_settlement: bool = False
    policy: ConversionPolicy | str | None = None
    strict: bool | None = None
    return_metadata: bool = False
    uncertainties: Any = None
    covariance: Any = None
    correlations: Any = None

    def __post_init__(self) -> None:
        _validate_request_endpoints(self.quantity, self.target_unit, self.policy, self.strict)
        if (self.liquid_method is None) != (self.liquid_observed_state is None):
            raise MissingReferenceConditionsError("Supply both liquid_method and liquid_observed_state.")
        if self.liquid_method is not None and self.observed_temp is not None:
            raise UnsupportedConversionError(
                "Use either legacy observed_temp or explicit liquid CTPL correction, not both."
            )

    @property
    def resolved_policy(self) -> ConversionPolicy:
        return resolve_conversion_policy(policy=self.policy, strict=self.strict)

    def execute(self) -> Any:
        from commodex.core.units.conversions import _execute_custody_transfer_request

        return _execute_custody_transfer_request(self)


@dataclass(frozen=True, slots=True)
class ProcessingConversionRequest(ConversionRequest):
    """Typed request for power-generation heat-rate, yield, and active-content conversions."""

    quantity: Quantity
    target_unit: str | Unit
    energy_process: GenerationProcess | None = None
    assay: Any = None
    basis: str | None = None
    active_only: bool | None = None
    product: str | None = None
    moisture_fraction: float | Decimal | None = None
    grade: float | Decimal | None = None
    component: str = "Fe"
    policy: ConversionPolicy | str | None = None
    strict: bool | None = None
    return_metadata: bool = False
    uncertainties: Any = None
    covariance: Any = None
    correlations: Any = None

    def __post_init__(self) -> None:
        _validate_request_endpoints(self.quantity, self.target_unit, self.policy, self.strict)
        if self.energy_process is not None and self.assay is not None:
            raise UnsupportedConversionError(
                "Convert the fuel to thermal energy first, then apply the generation process."
            )

    @property
    def resolved_policy(self) -> ConversionPolicy:
        return resolve_conversion_policy(policy=self.policy, strict=self.strict)

    def execute(self) -> Any:
        from commodex.core.units.conversions import _execute_processing_request

        return _execute_processing_request(self)


__all__ = (
    "ConversionRequest",
    "CustodyTransferRequest",
    "FinancialConversionRequest",
    "GasConversionRequest",
    "PhysicalConversionRequest",
    "ProcessingConversionRequest",
    "ThermalConversionRequest",
)
