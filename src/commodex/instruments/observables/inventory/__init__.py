"""Commodity inventory and storage observables package (Section 20).

Covers opening, closing, working, cushion, available, reserved, strategic, on-warrant,
off-warrant, and in-transit inventory observations, periodic stock reports, storage fill
levels, recognised losses, inventory changes, and audited inventory reconciliation
(``I_close = I_open + Q_in - Q_out - L + A``) that explicitly reports unexplained variance
rather than silently forcing observed closing balances to match calculated figures.
"""

from __future__ import annotations

from .available_inventory import create_available_inventory
from .base import (
    BaseInventoryObservable,
    InventoryObservationRegistry,
    InventoryProviderProtocol,
)
from .closing_inventory import create_closing_inventory
from .cushion_inventory import create_cushion_inventory
from .in_transit import create_in_transit_inventory
from .inventory_changes import compute_inventory_change
from .inventory_reconciliation import reconcile_inventory
from .losses import create_inventory_loss
from .off_warrant import create_off_warrant_inventory
from .on_warrant import create_on_warrant_inventory
from .opening_inventory import create_opening_inventory
from .reserved_inventory import create_reserved_inventory
from .stock_reports import create_stock_report
from .storage_levels import create_storage_level_observation
from .strategic_inventory import create_strategic_inventory
from .types import (
    InventoryCategory,
    InventoryChangeObservation,
    InventoryLossKind,
    InventoryLossObservation,
    InventoryObservation,
    InventoryReconciliationResult,
    StockReportRecord,
    StorageLevelObservation,
)
from .validation import (
    InventoryValidationIssue,
    InventoryValidationResult,
    validate_inventory_observation,
    validate_inventory_reconciliation,
    validate_storage_level,
)
from .working_inventory import create_working_inventory

__all__ = (
    # Core types & enums
    "InventoryCategory",
    "InventoryLossKind",
    "InventoryObservation",
    "InventoryChangeObservation",
    "InventoryLossObservation",
    "StockReportRecord",
    "StorageLevelObservation",
    "InventoryReconciliationResult",
    "InventoryValidationIssue",
    "InventoryValidationResult",
    # External provider socket & registry
    "BaseInventoryObservable",
    "InventoryProviderProtocol",
    "InventoryObservationRegistry",
    # Inventory constructors (Section 20.1)
    "create_opening_inventory",
    "create_closing_inventory",
    "create_working_inventory",
    "create_cushion_inventory",
    "create_available_inventory",
    "create_reserved_inventory",
    "create_strategic_inventory",
    "create_on_warrant_inventory",
    "create_off_warrant_inventory",
    "create_in_transit_inventory",
    "create_inventory_loss",
    "create_stock_report",
    "create_storage_level_observation",
    # Changes, reconciliation & validation
    "compute_inventory_change",
    "reconcile_inventory",
    "validate_inventory_observation",
    "validate_storage_level",
    "validate_inventory_reconciliation",
)
