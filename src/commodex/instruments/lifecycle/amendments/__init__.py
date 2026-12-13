"""Versioned contractual and schedule amendments."""

from .types import (
    Amendment, AmendmentKind, AmendmentResult, AmendmentImpact, LifecycleVersion, ObligationLink,
)
from .schedule_amendment import apply_amendment, regenerate_dependencies, holiday_amendment
from .expiry_amendment import expiry_amendment
from .delivery_amendment import delivery_amendment
from .quantity_amendment import quantity_amendment, partial_termination
from .benchmark_amendment import benchmark_amendment
from .novation import novate_contract
from .replacement import replace_product
from .extension import extend_contract, extend_payment
from .corrections import correct_event
from .impact_analysis import (
    VersionComparison, compare_lifecycle_versions, get_affected_events, get_affected_obligations, preview_amendment,
)
from .validation import validate_amendment

__all__ = (
    "Amendment",
    "AmendmentImpact",
    "AmendmentKind",
    "AmendmentResult",
    "LifecycleVersion",
    "ObligationLink",
    "VersionComparison",
    "apply_amendment",
    "benchmark_amendment",
    "compare_lifecycle_versions",
    "correct_event",
    "delivery_amendment",
    "expiry_amendment",
    "extend_contract",
    "extend_payment",
    "get_affected_events",
    "get_affected_obligations",
    "holiday_amendment",
    "novate_contract",
    "partial_termination",
    "preview_amendment",
    "quantity_amendment",
    "regenerate_dependencies",
    "replace_product",
    "validate_amendment",
)
