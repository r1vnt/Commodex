"""Public API for Commodex instrument lifecycle listings (Section 6)."""

from .activation import activate_series
from .contract_series import ListedContractSeries
from .delisting import delist_instrument
from .discontinuation import ProductDiscontinuationRecord, discontinue_product
from .eligibility import ListingEligibilityResult, check_listing_eligibility
from .first_trade import confirm_first_trade, schedule_first_trade
from .listing import ListingActionResult, confirm_listing, project_listing
from .listing_cycles import ListingHorizonRule, project_listing_horizon
from .new_products import ProductLaunchRecord, launch_product
from .relisting import relist_instrument
from .replacement import (
    ProductReplacementRecord,
    migrate_listing_to_replacement,
    replace_product,
)
from .suspension import SuspensionResult, suspend_listing
from .types import (
    ListingHorizonKind,
    ListingId,
    ListingKind,
    ListingRecord,
    ListingStatus,
)
from .validation import (
    ListingValidationIssue,
    ListingValidationResult,
    validate_contract_series,
    validate_listing,
)

__all__ = (
    # Core types
    "ListingId",
    "ListingStatus",
    "ListingKind",
    "ListingHorizonKind",
    "ListingRecord",
    "ListingActionResult",
    "ListedContractSeries",
    # Lifecycle operations (Section 6.2)
    "ProductLaunchRecord",
    "launch_product",
    "project_listing",
    "confirm_listing",
    "schedule_first_trade",
    "confirm_first_trade",
    "activate_series",
    "SuspensionResult",
    "suspend_listing",
    "relist_instrument",
    "delist_instrument",
    "ProductDiscontinuationRecord",
    "discontinue_product",
    "ProductReplacementRecord",
    "replace_product",
    "migrate_listing_to_replacement",
    # Dynamic listing cycles & eligibility (Section 6.3)
    "ListingHorizonRule",
    "project_listing_horizon",
    "ListingEligibilityResult",
    "check_listing_eligibility",
    # Validation
    "ListingValidationIssue",
    "ListingValidationResult",
    "validate_listing",
    "validate_contract_series",
)
