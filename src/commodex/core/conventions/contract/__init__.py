"""Contract conventions package — reusable contractual attributes."""

from __future__ import annotations

from .contract_size import ContractSizeConvention
from .enums import (
    ExerciseMethod,
    ExerciseOutcomeType,
    ExerciseStyle,
    ExpiryRuleType,
    ExtensionType,
    MakeUpPricingBasis,
    NoticeDayCountUnit,
    NoticeType,
    OptionHolder,
    SwingPeriodUnit,
    TakeOrPayShortfallTreatment,
    TerminationTriggerType,
)
from .exercise_outcome import (
    ExerciseOutcomeConvention,
    cash_exercise_outcome,
    futures_exercise_outcome,
    physical_exercise_outcome,
)
from .exercise_style import (
    ExerciseStyleConvention,
    ExerciseWindow,
    american_exercise,
    bermudan_exercise,
    european_exercise,
)
from .expiry_style import ExpiryTreatmentConvention
from .lifecycle_terms import ContractExtensionConvention, LifecycleTermsConvention
from .notice_terms import NoticeRule, NoticeTermsConvention
from .optionality import (
    ContractOptionalityConvention,
    DeliveryOptionalityRule,
    MakeUpRightsRule,
    QualityOptionalityRule,
    QuantityOptionalityRule,
    SwingRightsRule,
    TakeOrPayRule,
)
from .termination import (
    TerminationConvention,
    TerminationRight,
    default_termination_convention,
)
from .types import ContractContext, ContractConvention, ContractReference
from .validation import (
    ContractValidationError,
    ensure_valid_contract_convention,
    validate_contract_convention,
)

__all__ = [
    "ContractContext",
    "ContractConvention",
    "ContractExtensionConvention",
    "ContractOptionalityConvention",
    "ContractReference",
    "ContractSizeConvention",
    "ContractValidationError",
    "DeliveryOptionalityRule",
    "ExerciseMethod",
    "ExerciseOutcomeConvention",
    "ExerciseOutcomeType",
    "ExerciseStyle",
    "ExerciseStyleConvention",
    "ExerciseWindow",
    "ExpiryRuleType",
    "ExpiryTreatmentConvention",
    "ExtensionType",
    "LifecycleTermsConvention",
    "MakeUpPricingBasis",
    "MakeUpRightsRule",
    "NoticeDayCountUnit",
    "NoticeRule",
    "NoticeTermsConvention",
    "NoticeType",
    "OptionHolder",
    "QualityOptionalityRule",
    "QuantityOptionalityRule",
    "SwingPeriodUnit",
    "SwingRightsRule",
    "TakeOrPayRule",
    "TakeOrPayShortfallTreatment",
    "TerminationConvention",
    "TerminationRight",
    "TerminationTriggerType",
    "american_exercise",
    "bermudan_exercise",
    "cash_exercise_outcome",
    "default_termination_convention",
    "ensure_valid_contract_convention",
    "european_exercise",
    "futures_exercise_outcome",
    "physical_exercise_outcome",
    "validate_contract_convention",
]
