"""Public API for Commodex instrument lifecycle notices (Section 8)."""

from .assignment_notice import create_assignment_notice
from .delivery_notice import create_delivery_notice
from .documentary_notice import (
    create_documentary_notice,
    create_loading_notice,
    create_nomination_notice,
    create_quality_notice,
    create_shipment_notice,
)
from .exercise_notice import create_exercise_notice
from .first_notice import confirm_first_notice, schedule_first_notice
from .intention_to_deliver import create_intention_to_deliver
from .last_notice import confirm_last_notice, schedule_last_notice
from .notice_acceptance import accept_notice
from .notice_rejection import reject_notice
from .notice_submission import get_notice_history, get_pending_notices, record_notice
from .notice_windows import (
    NoticeWindowSpec,
    get_notice_deadline,
    get_notice_window,
    is_notice_window_open,
)
from .notice_withdrawal import withdraw_notice
from .settlement_election import create_settlement_election_notice
from .termination_notice import create_force_majeure_notice, create_termination_notice
from .types import (
    NoticeActionResult,
    NoticeBook,
    NoticeId,
    NoticeRecord,
    NoticeStatus,
    NoticeType,
)
from .validation import (
    NoticeValidationIssue,
    NoticeValidationResult,
    validate_notice,
)

__all__ = (
    # Core types
    "NoticeId",
    "NoticeType",
    "NoticeStatus",
    "NoticeRecord",
    "NoticeActionResult",
    "NoticeBook",
    "NoticeWindowSpec",
    # Required Section 8.3 lifecycle functions
    "get_notice_window",
    "is_notice_window_open",
    "get_notice_deadline",
    "validate_notice",
    "record_notice",
    "accept_notice",
    "reject_notice",
    "withdraw_notice",
    "get_pending_notices",
    "get_notice_history",
    # First/last milestones & specialised notice builders (Section 8.2)
    "schedule_first_notice",
    "confirm_first_notice",
    "schedule_last_notice",
    "confirm_last_notice",
    "create_delivery_notice",
    "create_intention_to_deliver",
    "create_assignment_notice",
    "create_settlement_election_notice",
    "create_exercise_notice",
    "create_termination_notice",
    "create_force_majeure_notice",
    "create_documentary_notice",
    "create_nomination_notice",
    "create_shipment_notice",
    "create_loading_notice",
    "create_quality_notice",
    # Validation
    "NoticeValidationIssue",
    "NoticeValidationResult",
)
