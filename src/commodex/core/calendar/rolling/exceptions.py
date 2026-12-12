"""Roll feasibility and data errors remain distinct from programming errors."""


class RollError(ValueError):
    pass


class InvalidRollSpecification(RollError):
    pass


class UnavailableObservation(RollError):
    pass


class ConflictingObservation(RollError):
    pass


class UnknownRollEligibility(RollError):
    pass


class InfeasibleRollError(RollError):
    pass


class RollInformationLeakError(RollError):
    pass
