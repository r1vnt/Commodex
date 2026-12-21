"""Commodity-sector cashflow policies built on Commodex's generic cashflow types (Section 9).

Provides declarative, extensible monetary policies across all 20 commodity sectors so every sector
reuses the same generic ``CashFlow``, ``schedules/``, ``contractual/``, ``derivatives/``, and
``physical/`` building blocks without premature instrument definitions or separate engines.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field, replace
from enum import StrEnum
from types import MappingProxyType

from ...core.conventions.enums import RoundingMode
from ..specifications.identifiers import _text
from .amounts import AmountPrecisionPolicy
from .base import CashFlow
from .enums import (
    CashFlowComponentKind,
    CashFlowType,
    CustomCashFlowType,
    NettingEligibility,
    SettlementMethod,
)
from .metadata import CashFlowMetadata
from .physical.quality_adjustments import QualityAttributeKind
from .schedules.base import PaymentConventionKind, PaymentTrigger
from .schedules.payment_lags import PaymentLag

__all__ = (
    "CommoditySector",
    "SectorCashFlowPolicy",
    "SectorPolicyRegistry",
    "BUILTIN_SECTOR_POLICIES",
    "get_sector_policy",
    "list_sector_policies",
)


class CommoditySector(StrEnum):
    """Canonical 20 commodity sectors supported via generic cashflow types and sector policies."""

    CRUDE_OIL_AND_REFINED_PRODUCTS = "crude_oil_and_refined_products"
    NATURAL_GAS_AND_LNG = "natural_gas_and_lng"
    ELECTRICITY = "electricity"
    COAL = "coal"
    BASE_METALS = "base_metals"
    PRECIOUS_METALS = "precious_metals"
    BATTERY_AND_CRITICAL_MINERALS = "battery_and_critical_minerals"
    AGRICULTURE = "agriculture"
    SOFT_COMMODITIES = "soft_commodities"
    LIVESTOCK = "livestock"
    DAIRY = "dairy"
    CHEMICALS_AND_FERTILISERS = "chemicals_and_fertilisers"
    FORESTRY = "forestry"
    NUCLEAR_FUELS = "nuclear_fuels"
    SEAFOOD = "seafood"
    WATER = "water"
    FREIGHT = "freight"
    CARBON_MARKETS = "carbon_markets"
    RENEWABLE_ENERGY = "renewable_energy"
    WEATHER_MARKETS = "weather_markets"


@dataclass(frozen=True, slots=True, kw_only=True)
class SectorCashFlowPolicy:
    """Declarative monetary policy tailoring generic cashflow building blocks to a commodity sector."""

    sector: CommoditySector | str
    policy_id: str
    description: str
    supported_cashflow_types: frozenset[CashFlowType]
    typical_triggers: tuple[PaymentTrigger, ...]
    typical_payment_conventions: tuple[PaymentConventionKind, ...]
    typical_quality_attributes: tuple[QualityAttributeKind, ...] = ()
    typical_component_kinds: tuple[CashFlowComponentKind, ...] = ()
    default_settlement_method: SettlementMethod = SettlementMethod.CASH_WIRE
    default_netting_eligibility: NettingEligibility = NettingEligibility.ELIGIBLE
    supports_provisional_and_true_up: bool = False
    supports_negative_prices: bool = False
    default_payment_lag: PaymentLag = field(default_factory=lambda: PaymentLag.business_days(5))
    default_rounding_decimal_places: int = 2
    default_rounding_mode: RoundingMode = RoundingMode.HALF_UP
    tags: frozenset[str] = frozenset()

    def __post_init__(self) -> None:
        sec: CommoditySector | str = (
            self.sector
            if isinstance(self.sector, CommoditySector)
            else _text(str(self.sector), "sector")
        )
        object.__setattr__(self, "sector", sec)
        object.__setattr__(self, "policy_id", _text(self.policy_id, "policy_id"))
        object.__setattr__(self, "description", _text(self.description, "description"))
        object.__setattr__(self, "supported_cashflow_types", frozenset(self.supported_cashflow_types))
        object.__setattr__(self, "typical_triggers", tuple(self.typical_triggers))
        object.__setattr__(self, "typical_payment_conventions", tuple(self.typical_payment_conventions))
        object.__setattr__(self, "typical_quality_attributes", tuple(self.typical_quality_attributes))
        object.__setattr__(self, "typical_component_kinds", tuple(self.typical_component_kinds))
        object.__setattr__(self, "tags", frozenset(self.tags))

    def supports_cashflow_type(self, cashflow_type: CashFlowType | CustomCashFlowType) -> bool:
        """Return True if ``cashflow_type`` is a custom extension or in this sector's standard types."""
        if isinstance(cashflow_type, CustomCashFlowType):
            return True
        return cashflow_type in self.supported_cashflow_types

    def precision_policy(self) -> AmountPrecisionPolicy:
        """Build an :class:`AmountPrecisionPolicy` reflecting this sector's contractual rounding defaults."""
        return AmountPrecisionPolicy(
            decimal_places=self.default_rounding_decimal_places,
            rounding_mode=self.default_rounding_mode,
        )

    def apply_to_metadata(self, metadata: CashFlowMetadata | None = None) -> CashFlowMetadata:
        """Apply sector policy defaults to :class:`CashFlowMetadata` without overwriting explicit choices."""
        base = metadata or CashFlowMetadata()
        sec_label = self.sector.value if isinstance(self.sector, CommoditySector) else str(self.sector)
        attrs = dict(base.attributes)
        attrs.setdefault("commodity_sector", sec_label)
        attrs.setdefault("sector_policy_id", self.policy_id)
        return replace(
            base,
            settlement_method=base.settlement_method or self.default_settlement_method,
            tags=base.tags | self.tags | {sec_label},
            attributes=attrs,
        )

    def check_cashflow_alignment(self, cf: CashFlow) -> tuple[str, ...]:
        """Return non-fatal alignment diagnostics checking ``cf`` against this sector policy."""
        diagnostics: list[str] = []
        if not self.supports_cashflow_type(cf.cashflow_type):
            diagnostics.append(
                f"CashFlowType {cf.cashflow_type.value!r} is outside standard types for sector {self.policy_id!r}"
            )
        if not self.supports_provisional_and_true_up and cf.cashflow_type in (
            CashFlowType.PROVISIONAL_PAYMENT,
            CashFlowType.PROVISIONAL_SETTLEMENT,
            CashFlowType.TRUE_UP,
        ):
            diagnostics.append(
                f"Sector policy {self.policy_id!r} does not enable provisional/true-up billing by default"
            )
        return tuple(diagnostics)


def _build_builtin_sector_policies() -> Mapping[CommoditySector, SectorCashFlowPolicy]:
    policies = (
        SectorCashFlowPolicy(
            sector=CommoditySector.CRUDE_OIL_AND_REFINED_PRODUCTS,
            policy_id="sector:crude_oil_and_refined_products",
            description="Cargo payments, provisional pricing, quality differentials, terminal and freight charges",
            supported_cashflow_types=frozenset(
                {
                    CashFlowType.PURCHASE,
                    CashFlowType.SALE,
                    CashFlowType.COMMODITY_PAYMENT,
                    CashFlowType.DELIVERY_PAYMENT,
                    CashFlowType.INVOICE_PAYMENT,
                    CashFlowType.PROVISIONAL_PAYMENT,
                    CashFlowType.PROVISIONAL_SETTLEMENT,
                    CashFlowType.TRUE_UP,
                    CashFlowType.QUALITY_ADJUSTMENT,
                    CashFlowType.QUANTITY_ADJUSTMENT,
                    CashFlowType.LOCATION_ADJUSTMENT,
                    CashFlowType.FREIGHT,
                    CashFlowType.DEMURRAGE,
                    CashFlowType.DESPATCH,
                    CashFlowType.HANDLING_FEE,
                    CashFlowType.PORT_CHARGE,
                    CashFlowType.STORAGE_FEE,
                    CashFlowType.INSPECTION_FEE,
                    CashFlowType.SWAP_SETTLEMENT,
                    CashFlowType.FUTURES_SETTLEMENT,
                    CashFlowType.OPTION_SETTLEMENT,
                    CashFlowType.VARIATION_MARGIN,
                }
            ),
            typical_triggers=(
                PaymentTrigger.BILL_OF_LADING_DATE,
                PaymentTrigger.DISCHARGE_COMPLETION,
                PaymentTrigger.INVOICE_RECEIPT,
                PaymentTrigger.PUBLICATION_DATE,
            ),
            typical_payment_conventions=(
                PaymentConventionKind.AGAINST_DOCUMENTS,
                PaymentConventionKind.AFTER_PRICE_PUBLICATION,
                PaymentConventionKind.DEFERRED,
            ),
            typical_quality_attributes=(
                QualityAttributeKind.CRUDE_API_GRAVITY,
                QualityAttributeKind.CRUDE_SULPHUR,
            ),
            typical_component_kinds=(
                CashFlowComponentKind.BASE_AMOUNT,
                CashFlowComponentKind.QUALITY_ADJUSTMENT,
                CashFlowComponentKind.FREIGHT,
                CashFlowComponentKind.FEE,
                CashFlowComponentKind.TRUE_UP,
            ),
            default_settlement_method=SettlementMethod.LETTER_OF_CREDIT,
            supports_provisional_and_true_up=True,
            supports_negative_prices=True,
            default_payment_lag=PaymentLag.calendar_days(30),
            tags=frozenset({"energy", "oil"}),
        ),
        SectorCashFlowPolicy(
            sector=CommoditySector.NATURAL_GAS_AND_LNG,
            policy_id="sector:natural_gas_and_lng",
            description="Energy-based invoices, capacity fees, take-or-pay, imbalance charges, boil-off adjustments",
            supported_cashflow_types=frozenset(
                {
                    CashFlowType.COMMODITY_PAYMENT,
                    CashFlowType.DELIVERY_PAYMENT,
                    CashFlowType.INVOICE_PAYMENT,
                    CashFlowType.PROVISIONAL_PAYMENT,
                    CashFlowType.TRUE_UP,
                    CashFlowType.HEAT_CONTENT_ADJUSTMENT,
                    CashFlowType.QUALITY_ADJUSTMENT,
                    CashFlowType.CAPACITY_RESERVATION,
                    CashFlowType.CAPACITY_UTILISATION,
                    CashFlowType.CAPACITY_OVERRUN,
                    CashFlowType.CAPACITY_FEE,
                    CashFlowType.TRANSPORT_FEE,
                    CashFlowType.STORAGE_FEE,
                    CashFlowType.TAKE_OR_PAY,
                    CashFlowType.SHIP_OR_PAY,
                    CashFlowType.MAKE_UP,
                    CashFlowType.IMBALANCE_CHARGE,
                    CashFlowType.DAMAGES,
                    CashFlowType.ADJUSTMENT,
                    CashFlowType.SWAP_SETTLEMENT,
                    CashFlowType.FUTURES_SETTLEMENT,
                }
            ),
            typical_triggers=(
                PaymentTrigger.DELIVERY_COMPLETION,
                PaymentTrigger.INVOICE_RECEIPT,
                PaymentTrigger.BILL_OF_LADING_DATE,
            ),
            typical_payment_conventions=(
                PaymentConventionKind.DAY_OF_FOLLOWING_MONTH,
                PaymentConventionKind.PERIODIC,
                PaymentConventionKind.AGAINST_DOCUMENTS,
            ),
            typical_quality_attributes=(
                QualityAttributeKind.GAS_CALORIFIC_VALUE,
                QualityAttributeKind.LNG_ENERGY_CONTENT,
            ),
            typical_component_kinds=(
                CashFlowComponentKind.BASE_AMOUNT,
                CashFlowComponentKind.CAPACITY,
                CashFlowComponentKind.STORAGE,
                CashFlowComponentKind.QUALITY_ADJUSTMENT,
                CashFlowComponentKind.PENALTY,
            ),
            supports_provisional_and_true_up=True,
            supports_negative_prices=True,
            default_payment_lag=PaymentLag.day_of_following_month(20),
            tags=frozenset({"energy", "gas", "lng"}),
        ),
        SectorCashFlowPolicy(
            sector=CommoditySector.ELECTRICITY,
            policy_id="sector:electricity",
            description="Metered generation, consumption, peak/off-peak payments, capacity payments, imbalance settlements",
            supported_cashflow_types=frozenset(
                {
                    CashFlowType.COMMODITY_PAYMENT,
                    CashFlowType.DELIVERY_PAYMENT,
                    CashFlowType.INVOICE_PAYMENT,
                    CashFlowType.CAPACITY_RESERVATION,
                    CashFlowType.CAPACITY_AVAILABILITY,
                    CashFlowType.CAPACITY_UTILISATION,
                    CashFlowType.CAPACITY_FEE,
                    CashFlowType.IMBALANCE_CHARGE,
                    CashFlowType.SWAP_SETTLEMENT,
                    CashFlowType.FORWARD_SETTLEMENT,
                    CashFlowType.FUTURES_SETTLEMENT,
                    CashFlowType.OPTION_SETTLEMENT,
                    CashFlowType.CERTIFICATE_PAYMENT,
                    CashFlowType.TRUE_UP,
                }
            ),
            typical_triggers=(
                PaymentTrigger.DELIVERY_COMPLETION,
                PaymentTrigger.FINAL_FIXING_DATE,
                PaymentTrigger.INVOICE_RECEIPT,
            ),
            typical_payment_conventions=(
                PaymentConventionKind.DAY_OF_FOLLOWING_MONTH,
                PaymentConventionKind.PERIODIC,
                PaymentConventionKind.IN_ARREARS,
            ),
            typical_component_kinds=(
                CashFlowComponentKind.BASE_AMOUNT,
                CashFlowComponentKind.CAPACITY,
                CashFlowComponentKind.PENALTY,
                CashFlowComponentKind.TRUE_UP,
            ),
            supports_provisional_and_true_up=True,
            supports_negative_prices=True,
            default_payment_lag=PaymentLag.day_of_following_month(20),
            tags=frozenset({"energy", "power"}),
        ),
        SectorCashFlowPolicy(
            sector=CommoditySector.COAL,
            policy_id="sector:coal",
            description="Tonnage payments, calorific adjustments, moisture and ash penalties",
            supported_cashflow_types=frozenset(
                {
                    CashFlowType.PURCHASE,
                    CashFlowType.SALE,
                    CashFlowType.COMMODITY_PAYMENT,
                    CashFlowType.DELIVERY_PAYMENT,
                    CashFlowType.PROVISIONAL_PAYMENT,
                    CashFlowType.TRUE_UP,
                    CashFlowType.HEAT_CONTENT_ADJUSTMENT,
                    CashFlowType.MOISTURE_ADJUSTMENT,
                    CashFlowType.QUALITY_ADJUSTMENT,
                    CashFlowType.QUANTITY_ADJUSTMENT,
                    CashFlowType.FREIGHT,
                    CashFlowType.DEMURRAGE,
                    CashFlowType.DESPATCH,
                    CashFlowType.INSPECTION_FEE,
                    CashFlowType.SWAP_SETTLEMENT,
                }
            ),
            typical_triggers=(
                PaymentTrigger.BILL_OF_LADING_DATE,
                PaymentTrigger.QUALITY_INSPECTION,
                PaymentTrigger.DISCHARGE_COMPLETION,
            ),
            typical_payment_conventions=(
                PaymentConventionKind.AGAINST_DOCUMENTS,
                PaymentConventionKind.DEFERRED,
            ),
            typical_quality_attributes=(
                QualityAttributeKind.COAL_HEAT_CONTENT,
                QualityAttributeKind.COAL_MOISTURE,
                QualityAttributeKind.COAL_ASH,
                QualityAttributeKind.COAL_SULPHUR,
            ),
            supports_provisional_and_true_up=True,
            default_payment_lag=PaymentLag.business_days(5),
            tags=frozenset({"energy", "bulk", "coal"}),
        ),
        SectorCashFlowPolicy(
            sector=CommoditySector.BASE_METALS,
            policy_id="sector:base_metals",
            description="Deliverable metal payments, warehouse charges, premiums and financing",
            supported_cashflow_types=frozenset(
                {
                    CashFlowType.PURCHASE,
                    CashFlowType.SALE,
                    CashFlowType.COMMODITY_PAYMENT,
                    CashFlowType.DELIVERY_PAYMENT,
                    CashFlowType.PROVISIONAL_PAYMENT,
                    CashFlowType.TRUE_UP,
                    CashFlowType.QUALITY_ADJUSTMENT,
                    CashFlowType.LOCATION_ADJUSTMENT,
                    CashFlowType.STORAGE_FEE,
                    CashFlowType.HANDLING_FEE,
                    CashFlowType.PROCESSING_FEE,
                    CashFlowType.PRINCIPAL,
                    CashFlowType.INTEREST,
                    CashFlowType.REPO,
                    CashFlowType.FORWARD_SETTLEMENT,
                    CashFlowType.FUTURES_SETTLEMENT,
                    CashFlowType.SWAP_SETTLEMENT,
                    CashFlowType.OPTION_SETTLEMENT,
                }
            ),
            typical_triggers=(
                PaymentTrigger.DELIVERY_COMPLETION,
                PaymentTrigger.BILL_OF_LADING_DATE,
                PaymentTrigger.FINAL_FIXING_DATE,
            ),
            typical_payment_conventions=(
                PaymentConventionKind.ON_DELIVERY,
                PaymentConventionKind.AGAINST_DOCUMENTS,
                PaymentConventionKind.AFTER_PRICE_PUBLICATION,
            ),
            typical_quality_attributes=(
                QualityAttributeKind.METAL_PURITY_ASSAY,
                QualityAttributeKind.CONCENTRATE_PAYABLE_METAL,
            ),
            supports_provisional_and_true_up=True,
            default_payment_lag=PaymentLag.business_days(2),
            tags=frozenset({"metals", "base_metals"}),
        ),
        SectorCashFlowPolicy(
            sector=CommoditySector.PRECIOUS_METALS,
            policy_id="sector:precious_metals",
            description="Bullion purchases, purity adjustments, leasing, custody and refining",
            supported_cashflow_types=frozenset(
                {
                    CashFlowType.PURCHASE,
                    CashFlowType.SALE,
                    CashFlowType.COMMODITY_PAYMENT,
                    CashFlowType.DELIVERY_PAYMENT,
                    CashFlowType.QUALITY_ADJUSTMENT,
                    CashFlowType.PROCESSING_FEE,
                    CashFlowType.STORAGE_FEE,
                    CashFlowType.INTEREST,
                    CashFlowType.FINANCING_FEE,
                    CashFlowType.ROYALTY,
                    CashFlowType.FORWARD_SETTLEMENT,
                    CashFlowType.OPTION_SETTLEMENT,
                    CashFlowType.BYPRODUCT_CREDIT,
                }
            ),
            typical_triggers=(
                PaymentTrigger.TRADE_DATE,
                PaymentTrigger.QUALITY_INSPECTION,
                PaymentTrigger.DELIVERY_COMPLETION,
            ),
            typical_payment_conventions=(
                PaymentConventionKind.SAME_DAY,
                PaymentConventionKind.ON_DELIVERY,
                PaymentConventionKind.PERIODIC,
            ),
            typical_quality_attributes=(QualityAttributeKind.PRECIOUS_METAL_FINENESS,),
            supports_provisional_and_true_up=True,
            default_payment_lag=PaymentLag.business_days(2),
            tags=frozenset({"metals", "precious_metals"}),
        ),
        SectorCashFlowPolicy(
            sector=CommoditySector.BATTERY_AND_CRITICAL_MINERALS,
            policy_id="sector:battery_and_critical_minerals",
            description="Assay-based pricing, payable content, processing charges",
            supported_cashflow_types=frozenset(
                {
                    CashFlowType.PURCHASE,
                    CashFlowType.SALE,
                    CashFlowType.COMMODITY_PAYMENT,
                    CashFlowType.DELIVERY_PAYMENT,
                    CashFlowType.PROVISIONAL_PAYMENT,
                    CashFlowType.TRUE_UP,
                    CashFlowType.QUALITY_ADJUSTMENT,
                    CashFlowType.MOISTURE_ADJUSTMENT,
                    CashFlowType.PROCESSING_FEE,
                    CashFlowType.BYPRODUCT_CREDIT,
                    CashFlowType.INSPECTION_FEE,
                    CashFlowType.ROYALTY,
                }
            ),
            typical_triggers=(
                PaymentTrigger.BILL_OF_LADING_DATE,
                PaymentTrigger.QUALITY_INSPECTION,
                PaymentTrigger.FINAL_FIXING_DATE,
            ),
            typical_payment_conventions=(
                PaymentConventionKind.AGAINST_DOCUMENTS,
                PaymentConventionKind.AFTER_PRICE_PUBLICATION,
            ),
            typical_quality_attributes=(
                QualityAttributeKind.CONCENTRATE_PAYABLE_METAL,
                QualityAttributeKind.METAL_PURITY_ASSAY,
            ),
            supports_provisional_and_true_up=True,
            default_payment_lag=PaymentLag.business_days(5),
            tags=frozenset({"metals", "critical_minerals"}),
        ),
        SectorCashFlowPolicy(
            sector=CommoditySector.AGRICULTURE,
            policy_id="sector:agriculture",
            description="Weight adjustments, grade premiums, moisture discounts, storage and freight",
            supported_cashflow_types=frozenset(
                {
                    CashFlowType.PURCHASE,
                    CashFlowType.SALE,
                    CashFlowType.COMMODITY_PAYMENT,
                    CashFlowType.DELIVERY_PAYMENT,
                    CashFlowType.PROVISIONAL_PAYMENT,
                    CashFlowType.TRUE_UP,
                    CashFlowType.QUANTITY_ADJUSTMENT,
                    CashFlowType.QUALITY_ADJUSTMENT,
                    CashFlowType.MOISTURE_ADJUSTMENT,
                    CashFlowType.STORAGE_FEE,
                    CashFlowType.FREIGHT,
                    CashFlowType.TRANSPORT_FEE,
                    CashFlowType.INSPECTION_FEE,
                    CashFlowType.FUTURES_SETTLEMENT,
                    CashFlowType.OPTION_SETTLEMENT,
                }
            ),
            typical_triggers=(
                PaymentTrigger.BILL_OF_LADING_DATE,
                PaymentTrigger.DISCHARGE_COMPLETION,
                PaymentTrigger.QUALITY_INSPECTION,
            ),
            typical_payment_conventions=(
                PaymentConventionKind.AGAINST_DOCUMENTS,
                PaymentConventionKind.ON_DELIVERY,
            ),
            typical_quality_attributes=(
                QualityAttributeKind.GRAIN_PROTEIN,
                QualityAttributeKind.GRAIN_MOISTURE,
                QualityAttributeKind.GRAIN_FOREIGN_MATERIAL,
            ),
            supports_provisional_and_true_up=True,
            default_payment_lag=PaymentLag.business_days(5),
            tags=frozenset({"agriculture", "grains"}),
        ),
        SectorCashFlowPolicy(
            sector=CommoditySector.SOFT_COMMODITIES,
            policy_id="sector:soft_commodities",
            description="Grade differentials, lot payments, warehousing and inspection",
            supported_cashflow_types=frozenset(
                {
                    CashFlowType.PURCHASE,
                    CashFlowType.SALE,
                    CashFlowType.COMMODITY_PAYMENT,
                    CashFlowType.DELIVERY_PAYMENT,
                    CashFlowType.QUALITY_ADJUSTMENT,
                    CashFlowType.QUANTITY_ADJUSTMENT,
                    CashFlowType.LOCATION_ADJUSTMENT,
                    CashFlowType.STORAGE_FEE,
                    CashFlowType.HANDLING_FEE,
                    CashFlowType.INSPECTION_FEE,
                    CashFlowType.FUTURES_SETTLEMENT,
                    CashFlowType.OPTION_SETTLEMENT,
                }
            ),
            typical_triggers=(
                PaymentTrigger.BILL_OF_LADING_DATE,
                PaymentTrigger.QUALITY_INSPECTION,
                PaymentTrigger.DELIVERY_COMPLETION,
            ),
            typical_payment_conventions=(
                PaymentConventionKind.AGAINST_DOCUMENTS,
                PaymentConventionKind.ON_ACCEPTANCE,
            ),
            supports_provisional_and_true_up=True,
            default_payment_lag=PaymentLag.business_days(5),
            tags=frozenset({"agriculture", "softs"}),
        ),
        SectorCashFlowPolicy(
            sector=CommoditySector.LIVESTOCK,
            policy_id="sector:livestock",
            description="Weight-linked and grade-linked consideration, delivery adjustments",
            supported_cashflow_types=frozenset(
                {
                    CashFlowType.PURCHASE,
                    CashFlowType.SALE,
                    CashFlowType.COMMODITY_PAYMENT,
                    CashFlowType.DELIVERY_PAYMENT,
                    CashFlowType.QUANTITY_ADJUSTMENT,
                    CashFlowType.QUALITY_ADJUSTMENT,
                    CashFlowType.TRANSPORT_FEE,
                    CashFlowType.INSPECTION_FEE,
                    CashFlowType.FUTURES_SETTLEMENT,
                }
            ),
            typical_triggers=(
                PaymentTrigger.DELIVERY_COMPLETION,
                PaymentTrigger.QUALITY_INSPECTION,
                PaymentTrigger.INVOICE_RECEIPT,
            ),
            typical_payment_conventions=(
                PaymentConventionKind.ON_DELIVERY,
                PaymentConventionKind.ON_ACCEPTANCE,
            ),
            default_payment_lag=PaymentLag.business_days(3),
            tags=frozenset({"agriculture", "livestock"}),
        ),
        SectorCashFlowPolicy(
            sector=CommoditySector.DAIRY,
            policy_id="sector:dairy",
            description="Component-based pricing, volume payments, quality incentives",
            supported_cashflow_types=frozenset(
                {
                    CashFlowType.PURCHASE,
                    CashFlowType.SALE,
                    CashFlowType.COMMODITY_PAYMENT,
                    CashFlowType.DELIVERY_PAYMENT,
                    CashFlowType.QUALITY_ADJUSTMENT,
                    CashFlowType.QUANTITY_ADJUSTMENT,
                    CashFlowType.STORAGE_FEE,
                    CashFlowType.TRANSPORT_FEE,
                    CashFlowType.REBATE,
                    CashFlowType.FUTURES_SETTLEMENT,
                }
            ),
            typical_triggers=(
                PaymentTrigger.DELIVERY_COMPLETION,
                PaymentTrigger.QUALITY_INSPECTION,
                PaymentTrigger.INVOICE_RECEIPT,
            ),
            typical_payment_conventions=(
                PaymentConventionKind.PERIODIC,
                PaymentConventionKind.DAY_OF_FOLLOWING_MONTH,
            ),
            typical_quality_attributes=(QualityAttributeKind.DAIRY_FAT_PROTEIN,),
            default_payment_lag=PaymentLag.day_of_following_month(20),
            tags=frozenset({"agriculture", "dairy"}),
        ),
        SectorCashFlowPolicy(
            sector=CommoditySector.CHEMICALS_AND_FERTILISERS,
            policy_id="sector:chemicals_and_fertilisers",
            description="Concentration adjustments, bulk delivery and handling charges",
            supported_cashflow_types=frozenset(
                {
                    CashFlowType.PURCHASE,
                    CashFlowType.SALE,
                    CashFlowType.COMMODITY_PAYMENT,
                    CashFlowType.DELIVERY_PAYMENT,
                    CashFlowType.PROVISIONAL_PAYMENT,
                    CashFlowType.TRUE_UP,
                    CashFlowType.QUALITY_ADJUSTMENT,
                    CashFlowType.QUANTITY_ADJUSTMENT,
                    CashFlowType.HANDLING_FEE,
                    CashFlowType.TRANSPORT_FEE,
                    CashFlowType.FREIGHT,
                    CashFlowType.STORAGE_FEE,
                    CashFlowType.INSPECTION_FEE,
                }
            ),
            typical_triggers=(
                PaymentTrigger.BILL_OF_LADING_DATE,
                PaymentTrigger.DISCHARGE_COMPLETION,
                PaymentTrigger.INVOICE_RECEIPT,
            ),
            typical_payment_conventions=(
                PaymentConventionKind.AGAINST_DOCUMENTS,
                PaymentConventionKind.DEFERRED,
            ),
            typical_quality_attributes=(QualityAttributeKind.BIOFUEL_SUSTAINABILITY,),
            supports_provisional_and_true_up=True,
            default_payment_lag=PaymentLag.calendar_days(30),
            tags=frozenset({"industrials", "chemicals"}),
        ),
        SectorCashFlowPolicy(
            sector=CommoditySector.FORESTRY,
            policy_id="sector:forestry",
            description="Volume and grade payments, harvesting and transportation",
            supported_cashflow_types=frozenset(
                {
                    CashFlowType.PURCHASE,
                    CashFlowType.SALE,
                    CashFlowType.COMMODITY_PAYMENT,
                    CashFlowType.DELIVERY_PAYMENT,
                    CashFlowType.QUALITY_ADJUSTMENT,
                    CashFlowType.QUANTITY_ADJUSTMENT,
                    CashFlowType.TRANSPORT_FEE,
                    CashFlowType.HANDLING_FEE,
                    CashFlowType.ROYALTY,
                    CashFlowType.FEE,
                }
            ),
            typical_triggers=(
                PaymentTrigger.DELIVERY_COMPLETION,
                PaymentTrigger.QUALITY_INSPECTION,
                PaymentTrigger.INVOICE_RECEIPT,
            ),
            typical_payment_conventions=(
                PaymentConventionKind.ON_DELIVERY,
                PaymentConventionKind.PERIODIC,
            ),
            default_payment_lag=PaymentLag.calendar_days(30),
            tags=frozenset({"forestry", "timber"}),
        ),
        SectorCashFlowPolicy(
            sector=CommoditySector.NUCLEAR_FUELS,
            policy_id="sector:nuclear_fuels",
            description="Material deliveries, conversion, enrichment and fabrication services",
            supported_cashflow_types=frozenset(
                {
                    CashFlowType.PURCHASE,
                    CashFlowType.SALE,
                    CashFlowType.COMMODITY_PAYMENT,
                    CashFlowType.DELIVERY_PAYMENT,
                    CashFlowType.PROCESSING_FEE,
                    CashFlowType.STORAGE_FEE,
                    CashFlowType.TRANSPORT_FEE,
                    CashFlowType.QUALITY_ADJUSTMENT,
                    CashFlowType.INSPECTION_FEE,
                    CashFlowType.PREPAYMENT,
                    CashFlowType.ADVANCE,
                }
            ),
            typical_triggers=(
                PaymentTrigger.DELIVERY_COMPLETION,
                PaymentTrigger.REGULATORY_VERIFICATION,
                PaymentTrigger.MILESTONE_COMPLETION,
                PaymentTrigger.INVOICE_RECEIPT,
            ),
            typical_payment_conventions=(
                PaymentConventionKind.ON_ACCEPTANCE,
                PaymentConventionKind.PROGRESS_PAYMENTS,
                PaymentConventionKind.DEFERRED,
            ),
            default_payment_lag=PaymentLag.calendar_days(30),
            tags=frozenset({"energy", "nuclear"}),
        ),
        SectorCashFlowPolicy(
            sector=CommoditySector.SEAFOOD,
            policy_id="sector:seafood",
            description="Weight, species, quality and cold-storage charges",
            supported_cashflow_types=frozenset(
                {
                    CashFlowType.PURCHASE,
                    CashFlowType.SALE,
                    CashFlowType.COMMODITY_PAYMENT,
                    CashFlowType.DELIVERY_PAYMENT,
                    CashFlowType.QUANTITY_ADJUSTMENT,
                    CashFlowType.QUALITY_ADJUSTMENT,
                    CashFlowType.STORAGE_FEE,
                    CashFlowType.HANDLING_FEE,
                    CashFlowType.TRANSPORT_FEE,
                    CashFlowType.INSPECTION_FEE,
                }
            ),
            typical_triggers=(
                PaymentTrigger.DELIVERY_COMPLETION,
                PaymentTrigger.QUALITY_INSPECTION,
                PaymentTrigger.INVOICE_RECEIPT,
            ),
            typical_payment_conventions=(
                PaymentConventionKind.ON_DELIVERY,
                PaymentConventionKind.ON_ACCEPTANCE,
            ),
            default_payment_lag=PaymentLag.calendar_days(14),
            tags=frozenset({"agriculture", "seafood"}),
        ),
        SectorCashFlowPolicy(
            sector=CommoditySector.WATER,
            policy_id="sector:water",
            description="Extraction rights, delivery fees, usage and capacity charges",
            supported_cashflow_types=frozenset(
                {
                    CashFlowType.PURCHASE,
                    CashFlowType.SALE,
                    CashFlowType.DELIVERY_PAYMENT,
                    CashFlowType.CAPACITY_RESERVATION,
                    CashFlowType.CAPACITY_UTILISATION,
                    CashFlowType.CAPACITY_FEE,
                    CashFlowType.TRANSPORT_FEE,
                    CashFlowType.ROYALTY,
                    CashFlowType.TAKE_OR_PAY,
                    CashFlowType.FEE,
                }
            ),
            typical_triggers=(
                PaymentTrigger.DELIVERY_COMPLETION,
                PaymentTrigger.REGULATORY_VERIFICATION,
                PaymentTrigger.INVOICE_RECEIPT,
            ),
            typical_payment_conventions=(
                PaymentConventionKind.PERIODIC,
                PaymentConventionKind.IN_ARREARS,
                PaymentConventionKind.IN_ADVANCE,
            ),
            default_payment_lag=PaymentLag.calendar_days(30),
            tags=frozenset({"utilities", "water"}),
        ),
        SectorCashFlowPolicy(
            sector=CommoditySector.FREIGHT,
            policy_id="sector:freight",
            description="Charter hire, demurrage, despatch and derivative settlements",
            supported_cashflow_types=frozenset(
                {
                    CashFlowType.FREIGHT,
                    CashFlowType.CHARTER_HIRE,
                    CashFlowType.DEMURRAGE,
                    CashFlowType.DESPATCH,
                    CashFlowType.DEADFREIGHT,
                    CashFlowType.BUNKER_ADJUSTMENT,
                    CashFlowType.PORT_CHARGE,
                    CashFlowType.FORWARD_SETTLEMENT,
                    CashFlowType.SWAP_SETTLEMENT,
                    CashFlowType.OPTION_SETTLEMENT,
                    CashFlowType.VARIATION_MARGIN,
                }
            ),
            typical_triggers=(
                PaymentTrigger.BILL_OF_LADING_DATE,
                PaymentTrigger.DISCHARGE_COMPLETION,
                PaymentTrigger.FINAL_FIXING_DATE,
                PaymentTrigger.INVOICE_RECEIPT,
            ),
            typical_payment_conventions=(
                PaymentConventionKind.IN_ADVANCE,
                PaymentConventionKind.PERIODIC,
                PaymentConventionKind.AFTER_PRICE_PUBLICATION,
            ),
            default_payment_lag=PaymentLag.business_days(5),
            tags=frozenset({"logistics", "freight"}),
        ),
        SectorCashFlowPolicy(
            sector=CommoditySector.CARBON_MARKETS,
            policy_id="sector:carbon_markets",
            description="Allowance transfers, offset payments, invalidation-related compensation",
            supported_cashflow_types=frozenset(
                {
                    CashFlowType.ALLOWANCE_PAYMENT,
                    CashFlowType.CERTIFICATE_PAYMENT,
                    CashFlowType.COMPLIANCE_PAYMENT,
                    CashFlowType.COMPLIANCE_CHARGE,
                    CashFlowType.DAMAGES,
                    CashFlowType.PENALTY,
                    CashFlowType.REFUND,
                    CashFlowType.FORWARD_SETTLEMENT,
                    CashFlowType.FUTURES_SETTLEMENT,
                    CashFlowType.OPTION_SETTLEMENT,
                    CashFlowType.SWAP_SETTLEMENT,
                }
            ),
            typical_triggers=(
                PaymentTrigger.CERTIFICATE_ISSUANCE_OR_TRANSFER,
                PaymentTrigger.REGULATORY_VERIFICATION,
                PaymentTrigger.EXPIRY_DATE,
            ),
            typical_payment_conventions=(
                PaymentConventionKind.ON_DELIVERY,
                PaymentConventionKind.AGAINST_DOCUMENTS,
                PaymentConventionKind.WITHIN_WINDOW,
            ),
            typical_quality_attributes=(QualityAttributeKind.ENVIRONMENTAL_ELIGIBILITY,),
            default_payment_lag=PaymentLag.business_days(3),
            tags=frozenset({"environmental", "carbon"}),
        ),
        SectorCashFlowPolicy(
            sector=CommoditySector.RENEWABLE_ENERGY,
            policy_id="sector:renewable_energy",
            description="Certificate payments, contingent issuance and performance payments",
            supported_cashflow_types=frozenset(
                {
                    CashFlowType.CERTIFICATE_PAYMENT,
                    CashFlowType.ISSUANCE_PAYMENT,
                    CashFlowType.PERFORMANCE_PAYMENT,
                    CashFlowType.DELIVERY_PAYMENT,
                    CashFlowType.CONTINGENT,
                    CashFlowType.CONDITIONAL,
                    CashFlowType.PENALTY,
                    CashFlowType.DAMAGES,
                }
            ),
            typical_triggers=(
                PaymentTrigger.CERTIFICATE_ISSUANCE_OR_TRANSFER,
                PaymentTrigger.REGULATORY_VERIFICATION,
                PaymentTrigger.DELIVERY_COMPLETION,
            ),
            typical_payment_conventions=(
                PaymentConventionKind.ON_DELIVERY,
                PaymentConventionKind.PERIODIC,
                PaymentConventionKind.IN_ARREARS,
            ),
            typical_quality_attributes=(
                QualityAttributeKind.ENVIRONMENTAL_ELIGIBILITY,
                QualityAttributeKind.BIOFUEL_SUSTAINABILITY,
            ),
            default_payment_lag=PaymentLag.business_days(5),
            tags=frozenset({"environmental", "renewables"}),
        ),
        SectorCashFlowPolicy(
            sector=CommoditySector.WEATHER_MARKETS,
            policy_id="sector:weather_markets",
            description="Index-triggered and conditional insurance or derivative payments",
            supported_cashflow_types=frozenset(
                {
                    CashFlowType.INSURANCE_PAYOUT,
                    CashFlowType.OPTION_SETTLEMENT,
                    CashFlowType.SWAP_SETTLEMENT,
                    CashFlowType.FINAL_SETTLEMENT,
                    CashFlowType.CONTINGENT,
                    CashFlowType.CONDITIONAL,
                    CashFlowType.UPFRONT_PREMIUM,
                    CashFlowType.DEFERRED_PREMIUM,
                    CashFlowType.PERIODIC_PREMIUM,
                }
            ),
            typical_triggers=(
                PaymentTrigger.PUBLICATION_DATE,
                PaymentTrigger.FINAL_FIXING_DATE,
                PaymentTrigger.EXPIRY_DATE,
                PaymentTrigger.REGULATORY_VERIFICATION,
            ),
            typical_payment_conventions=(
                PaymentConventionKind.AFTER_PRICE_PUBLICATION,
                PaymentConventionKind.IN_ADVANCE,
                PaymentConventionKind.WITHIN_WINDOW,
            ),
            default_payment_lag=PaymentLag.business_days(5),
            tags=frozenset({"weather", "parametric"}),
        ),
    )
    return MappingProxyType({p.sector: p for p in policies if isinstance(p.sector, CommoditySector)})


BUILTIN_SECTOR_POLICIES: Mapping[CommoditySector, SectorCashFlowPolicy] = _build_builtin_sector_policies()


class SectorPolicyRegistry:
    """Extensible registry of built-in and user-supplied commodity-sector cashflow policies."""

    def __init__(self, *, include_builtins: bool = True) -> None:
        self._policies: dict[str, SectorCashFlowPolicy] = {}
        if include_builtins:
            for sector, policy in BUILTIN_SECTOR_POLICIES.items():
                self._policies[sector.value] = policy

    def register(self, policy: SectorCashFlowPolicy, *, overwrite: bool = False) -> None:
        if not isinstance(policy, SectorCashFlowPolicy):
            raise TypeError(f"Expected SectorCashFlowPolicy, got {type(policy).__name__}")
        key = policy.sector.value if isinstance(policy.sector, CommoditySector) else str(policy.sector)
        if key in self._policies and not overwrite:
            raise ValueError(f"Sector policy already registered for {key!r}; pass overwrite=True to replace")
        self._policies[key] = policy

    def get(self, sector: CommoditySector | str) -> SectorCashFlowPolicy:
        key = sector.value if isinstance(sector, CommoditySector) else _text(str(sector), "sector")
        if key not in self._policies:
            raise KeyError(f"No sector cashflow policy registered for {key!r}")
        return self._policies[key]

    def contains(self, sector: CommoditySector | str) -> bool:
        key = sector.value if isinstance(sector, CommoditySector) else str(sector).strip()
        return key in self._policies

    def list_policies(self) -> tuple[SectorCashFlowPolicy, ...]:
        return tuple(self._policies.values())


def get_sector_policy(sector: CommoditySector | str) -> SectorCashFlowPolicy:
    """Retrieve the built-in :class:`SectorCashFlowPolicy` for ``sector``."""
    key = sector if isinstance(sector, CommoditySector) else CommoditySector(str(sector))
    return BUILTIN_SECTOR_POLICIES[key]


def list_sector_policies() -> tuple[SectorCashFlowPolicy, ...]:
    """Return all 20 built-in commodity-sector cashflow policies."""
    return tuple(BUILTIN_SECTOR_POLICIES.values())
