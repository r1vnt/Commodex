"""Detailed instrument locations and contractual price adjustments."""

from enum import StrEnum


class DeliveryPointType(StrEnum):
    PHYSICAL_HUB = "physical_hub"
    VIRTUAL_TRADING_POINT = "virtual_trading_point"
    PIPELINE_NODE = "pipeline_node"
    PIPELINE_INTERCONNECTION = "pipeline_interconnection"
    ELECTRICITY_BIDDING_ZONE = "electricity_bidding_zone"
    ELECTRICITY_NETWORK_NODE = "electricity_network_node"
    TERMINAL = "terminal"
    STORAGE_FACILITY = "storage_facility"
    WAREHOUSE = "warehouse"
    VAULT = "vault"
    PORT = "port"
    REFINERY = "refinery"
    PRODUCTION_FACILITY = "production_facility"
    FARM_OR_COLLECTION_POINT = "farm_or_collection_point"
    REGISTRY_ACCOUNT = "registry_account"
    BOOK_ENTRY_LOCATION = "book_entry_location"
    GEOGRAPHIC_REGION = "geographic_region"
    CUSTOM = "custom"


class LocationAdjustmentType(StrEnum):
    FIXED_PREMIUM = "fixed_premium"
    FIXED_DISCOUNT = "fixed_discount"
    PERCENTAGE = "percentage"
    REFERENCE_SPREAD = "reference_spread"
    TRANSPORTATION = "transportation"
    QUALITY_LOCATION = "quality_location"
    CUSTOM_FORMULA = "custom_formula"
