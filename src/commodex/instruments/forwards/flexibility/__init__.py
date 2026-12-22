"""Embedded commodity-specific contractual flexibility.

Describes contractual choices (quantity, timing, destination, location,
grade, product substitution, nominations, carry-forward, make-up,
take-or-pay and cancellation) with their constraints, validates supplied
elections, and reports contractual consequences and outstanding rights.

It builds on the core contract optionality conventions and never values
optionality: option valuation, optimal or stochastic exercise, Greeks and
dynamic optimisation belong to later options/pricing packages, which can
use these records as building blocks (see :mod:`.embedded_options`).
"""

from __future__ import annotations

from .cancellation import (
    CancellationNotice,
    CancellationOutcome,
    CancellationRight,
    apply_cancellation,
    resolve_cancellation,
)
from .carry_forward import (
    CarryForwardRule,
    CreditBank,
    QuantityCredit,
    carry_forward,
)
from .destination import (
    DestinationFlexibility,
    destination_flexibility_from_cargo,
    resolve_destination,
)
from .embedded_options import (
    EmbeddedOptionKind,
    EmbeddedOptionReference,
    OptionalityRegister,
    OutstandingRight,
)
from .grade import (
    GradeFlexibility,
    GradeOutcome,
    resolve_grade,
)
from .location import (
    LocationFlexibility,
    LocationOutcome,
    resolve_location,
)
from .make_up import (
    MakeUpTerms,
    recover_make_up,
)
from .nomination_rights import (
    NominationRight,
    NominationRightState,
    nomination_right_state,
)
from .rights import (
    ChoiceElection,
    ChoiceOutcome,
    ChoiceRight,
    RightStatus,
    aware,
    resolve_choice,
)
from .substitution import (
    ProductSubstitutionRight,
    SubstituteProduct,
    SubstitutionOutcome,
    resolve_product_substitution,
)
from .take_or_pay import (
    PeriodTake,
    ShortfallCharge,
    TakeOrPayPeriodResult,
    TakeOrPayReconciliation,
    TakeOrPayTerms,
    reconcile_take_or_pay,
)
from .timing import (
    TimingChange,
    TimingElection,
    TimingFlexibility,
    TimingOutcome,
    minimum_gap_violations,
    resolve_timing,
)
from .volume import (
    VolumeCheck,
    VolumeElection,
    VolumeElectionResult,
    VolumeFlexibility,
    VolumeLevel,
    VolumeLimit,
    VolumeViolation,
    resolve_volume_elections,
    validate_volumes,
)

__all__ = [
    "CancellationNotice",
    "CancellationOutcome",
    "CancellationRight",
    "CarryForwardRule",
    "ChoiceElection",
    "ChoiceOutcome",
    "ChoiceRight",
    "CreditBank",
    "DestinationFlexibility",
    "EmbeddedOptionKind",
    "EmbeddedOptionReference",
    "GradeFlexibility",
    "GradeOutcome",
    "LocationFlexibility",
    "LocationOutcome",
    "MakeUpTerms",
    "NominationRight",
    "NominationRightState",
    "OptionalityRegister",
    "OutstandingRight",
    "PeriodTake",
    "ProductSubstitutionRight",
    "QuantityCredit",
    "RightStatus",
    "ShortfallCharge",
    "SubstituteProduct",
    "SubstitutionOutcome",
    "TakeOrPayPeriodResult",
    "TakeOrPayReconciliation",
    "TakeOrPayTerms",
    "TimingChange",
    "TimingElection",
    "TimingFlexibility",
    "TimingOutcome",
    "VolumeCheck",
    "VolumeElection",
    "VolumeElectionResult",
    "VolumeFlexibility",
    "VolumeLevel",
    "VolumeLimit",
    "VolumeViolation",
    "apply_cancellation",
    "aware",
    "carry_forward",
    "destination_flexibility_from_cargo",
    "minimum_gap_violations",
    "nomination_right_state",
    "reconcile_take_or_pay",
    "recover_make_up",
    "resolve_cancellation",
    "resolve_choice",
    "resolve_destination",
    "resolve_grade",
    "resolve_location",
    "resolve_product_substitution",
    "resolve_timing",
    "resolve_volume_elections",
    "validate_volumes",
]
