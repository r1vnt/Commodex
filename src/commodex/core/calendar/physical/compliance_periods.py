"""Compliance obligations, certificate vintages and surrender dates stay separate."""

from dataclasses import dataclass

from ..periods.exceptions import IncompatiblePeriodError
from .windows import PhysicalWindow, resolve_window


@dataclass(frozen=True, slots=True)
class ComplianceCalendar:
    scheme_id: str
    compliance: PhysicalWindow
    vintage: PhysicalWindow | None = None
    surrender_rule: object | None = None

    def __post_init__(self):
        if (
            self.compliance.scope_id != self.scheme_id
            or self.compliance.kind != "compliance"
        ):
            raise IncompatiblePeriodError(
                "Compliance window must belong to its scheme."
            )
        if self.vintage is not None and (
            self.vintage.scope_id != self.scheme_id or self.vintage.kind != "vintage"
        ):
            raise IncompatiblePeriodError("Vintage window must belong to its scheme.")
        if self.surrender_rule is not None and (
            self.surrender_rule.system_id != self.scheme_id
            or self.surrender_rule.kind != "surrender"
        ):
            raise IncompatiblePeriodError(
                "Surrender deadline must belong to its scheme."
            )


@dataclass(frozen=True, slots=True)
class ComplianceSchedule:
    scheme_id: str
    compliance: object
    vintage: object | None
    surrender: object | None


def resolve_compliance_calendar(calendar, *, scheme_id, context):
    if calendar.scheme_id != scheme_id:
        raise IncompatiblePeriodError("Environmental schemes are isolated.")
    from dataclasses import replace

    from ..periods.enums import PeriodPurpose

    compliance = replace(
        resolve_window(
            calendar.compliance,
            context=context,
            scope_id=scheme_id,
            kinds=("compliance",),
        ),
        purpose=PeriodPurpose.COMPLIANCE,
    )
    vintage = (
        None
        if calendar.vintage is None
        else replace(
            resolve_window(
                calendar.vintage,
                context=context,
                scope_id=scheme_id,
                kinds=("vintage",),
            ),
            purpose=PeriodPurpose.VINTAGE,
        )
    )
    surrender = None
    if calendar.surrender_rule is not None:
        from .nominations import resolve_nomination_deadline

        surrender = resolve_nomination_deadline(
            compliance,
            calendar.surrender_rule,
            calendar.compliance.convention,
            context=context,
        )
    return ComplianceSchedule(scheme_id, compliance, vintage, surrender)
