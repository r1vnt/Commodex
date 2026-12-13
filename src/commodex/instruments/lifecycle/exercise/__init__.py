"""Option exercise and assignment lifecycle package (Section 13)."""

from .american import can_exercise_american, exercise_american
from .assignment import allocate_pro_rata_assignment, record_assignment
from .automatic import (
    AutomaticExerciseEvaluation,
    evaluate_automatic_exercise,
    process_automatic_exercise,
)
from .bermudan import (
    can_exercise_bermudan,
    exercise_bermudan,
    get_bermudan_exercise_dates,
)
from .conditional import ConditionalExerciseCriteria, process_conditional_exercise
from .eligibility import (
    ExerciseEligibilityResult,
    check_exercise_eligibility,
    is_exercise_eligible,
)
from .european import can_exercise_european, exercise_european
from .exercise_notice import submit_exercise_notice
from .exercise_windows import (
    ExerciseWindowSpec,
    get_exercise_deadline,
    get_exercise_window,
    is_exercise_window_open,
    open_exercise_window,
)
from .lapse import record_lapse
from .manual import process_manual_exercise
from .outcomes import commit_exercise_execution, resolve_exercise_outcome
from .partial_exercise import (
    process_partial_exercise,
    validate_partial_exercise_quantity,
)
from .position_creation import (
    create_position_instructions_for_exercise,
    create_writer_position_instruction,
    emit_position_creation_event,
    holder_position_direction,
    writer_position_direction,
)
from .types import (
    AssignmentId,
    AssignmentMethod,
    AssignmentRecord,
    ExerciseActionResult,
    ExerciseId,
    ExerciseMethod,
    ExerciseOutcomeConvention,
    ExerciseOutcomeRecord,
    ExerciseOutcomeType,
    ExerciseRecord,
    ExerciseState,
    ExerciseStyle,
    ExerciseStyleConvention,
    ExerciseWindow,
    LapseRecord,
    OptionLifecycleStatus,
    OptionRight,
    PositionCreationInstruction,
    PositionDirection,
    PositionInstructionId,
)
from .validation import validate_exercise_state

__all__ = (
    # Core convention re-exports
    "ExerciseStyle",
    "ExerciseMethod",
    "ExerciseOutcomeType",
    "ExerciseStyleConvention",
    "ExerciseOutcomeConvention",
    "ExerciseWindow",
    # Types & enums
    "ExerciseId",
    "AssignmentId",
    "PositionInstructionId",
    "OptionRight",
    "OptionLifecycleStatus",
    "AssignmentMethod",
    "PositionDirection",
    "ExerciseRecord",
    "AssignmentRecord",
    "PositionCreationInstruction",
    "ExerciseOutcomeRecord",
    "LapseRecord",
    "ExerciseState",
    "ExerciseActionResult",
    # Windows & eligibility
    "ExerciseWindowSpec",
    "get_exercise_window",
    "get_exercise_deadline",
    "is_exercise_window_open",
    "open_exercise_window",
    "ExerciseEligibilityResult",
    "check_exercise_eligibility",
    "is_exercise_eligible",
    # Styles
    "can_exercise_european",
    "exercise_european",
    "can_exercise_american",
    "exercise_american",
    "get_bermudan_exercise_dates",
    "can_exercise_bermudan",
    "exercise_bermudan",
    # Trigger mechanisms
    "AutomaticExerciseEvaluation",
    "evaluate_automatic_exercise",
    "process_automatic_exercise",
    "process_manual_exercise",
    "ConditionalExerciseCriteria",
    "process_conditional_exercise",
    "validate_partial_exercise_quantity",
    "process_partial_exercise",
    # Notices, assignment, lapse, outcomes, position creation
    "submit_exercise_notice",
    "record_assignment",
    "allocate_pro_rata_assignment",
    "record_lapse",
    "resolve_exercise_outcome",
    "commit_exercise_execution",
    "holder_position_direction",
    "writer_position_direction",
    "create_position_instructions_for_exercise",
    "create_writer_position_instruction",
    "emit_position_creation_event",
    # Validation
    "validate_exercise_state",
)
