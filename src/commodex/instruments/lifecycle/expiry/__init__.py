"""Public API for Commodex instrument expiry, maturity, and prompt dates (Section 9)."""

from .amendments import amend_expiry
from .expiration_outcomes import (
    ExpiryOutcomeResolution,
    get_post_expiry_obligations,
    resolve_expiry_outcome,
)
from .expiration_windows import (
    ExpirationWindowSpec,
    get_expiration_window,
    is_in_expiration_window,
)
from .expiry import get_expiry, get_time_to_expiry, is_expired
from .expiry_processing import ExpiryProcessingResult, process_expiry
from .last_trade import (
    TradingVsContractualExpiry,
    confirm_trading_expiry,
    inspect_trading_vs_contractual_expiry,
)
from .maturity import confirm_maturity, get_maturity, is_matured
from .prompt import apply_substitute_prompt, get_prompt_date, resolve_prompt_date
from .settlement_election import record_expiry_settlement_election
from .types import (
    ExpirationOutcomeType,
    ExpirationType,
    ExpiryRecord,
    PostExpiryObligation,
    PromptBasis,
)
from .validation import (
    ExpiryValidationIssue,
    ExpiryValidationResult,
    validate_expiry_record,
)

__all__ = (
    # Core types & enums (Sections 9.2 & 9.3)
    "ExpirationType",
    "ExpirationOutcomeType",
    "PromptBasis",
    "PostExpiryObligation",
    "ExpiryRecord",
    "ExpiryOutcomeResolution",
    "ExpiryProcessingResult",
    "ExpirationWindowSpec",
    "TradingVsContractualExpiry",
    # Required Section 9.3 functions
    "get_expiry",
    "get_maturity",
    "get_prompt_date",
    "get_time_to_expiry",
    "is_expired",
    "is_matured",
    "resolve_expiry_outcome",
    "process_expiry",
    "get_post_expiry_obligations",
    # Prompt dates, windows, amendments, settlement election, validation
    "resolve_prompt_date",
    "apply_substitute_prompt",
    "confirm_maturity",
    "confirm_trading_expiry",
    "inspect_trading_vs_contractual_expiry",
    "get_expiration_window",
    "is_in_expiration_window",
    "record_expiry_settlement_election",
    "amend_expiry",
    "ExpiryValidationIssue",
    "ExpiryValidationResult",
    "validate_expiry_record",
)
