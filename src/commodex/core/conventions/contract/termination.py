"""Contractual maturity, mutual termination, and early-termination conventions."""

from __future__ import annotations

from dataclasses import dataclass

from .enums import OptionHolder, TerminationTriggerType
from .notice_terms import NoticeRule

__all__ = [
    "TerminationConvention",
    "TerminationRight",
    "default_termination_convention",
]


def _text(value: object, name: str) -> str:
    if not isinstance(value, str):
        raise TypeError(f"{name} must be a string")
    cleaned = value.strip()
    if not cleaned:
        raise ValueError(f"{name} cannot be blank")
    return cleaned


def _opt_text(value: object, name: str) -> str | None:
    if value is None:
        return None
    return _text(value, name)


@dataclass(frozen=True, slots=True)
class TerminationRight:
    """Single contractual termination trigger and its notice/settlement references."""

    trigger_type: TerminationTriggerType
    exercisable_by: OptionHolder | None = None
    notice_rule: NoticeRule | None = None
    settlement_convention_id: str | None = None
    break_fee_reference: str | None = None
    earliest_effective_reference: str | None = None
    requires_mutual_consent: bool = False
    notes: str = ""

    def __post_init__(self) -> None:
        trigger = TerminationTriggerType(self.trigger_type)
        holder = OptionHolder(self.exercisable_by) if self.exercisable_by is not None else None
        if self.notice_rule is not None and not isinstance(self.notice_rule, NoticeRule):
            raise TypeError("notice_rule must be a NoticeRule")
        if type(self.requires_mutual_consent) is not bool:
            raise TypeError("requires_mutual_consent must be bool")
        if trigger is TerminationTriggerType.MUTUAL_TERMINATION and not self.requires_mutual_consent:
            object.__setattr__(self, "requires_mutual_consent", True)
        if not isinstance(self.notes, str):
            raise TypeError("notes must be a string")

        object.__setattr__(self, "trigger_type", trigger)
        object.__setattr__(self, "exercisable_by", holder)
        object.__setattr__(
            self,
            "settlement_convention_id",
            _opt_text(self.settlement_convention_id, "settlement_convention_id"),
        )
        object.__setattr__(
            self,
            "break_fee_reference",
            _opt_text(self.break_fee_reference, "break_fee_reference"),
        )
        object.__setattr__(
            self,
            "earliest_effective_reference",
            _opt_text(self.earliest_effective_reference, "earliest_effective_reference"),
        )


@dataclass(frozen=True, slots=True)
class TerminationConvention:
    """Contractual maturity and early-termination framework."""

    maturity_treatment: str = "contractual_maturity"
    rights: tuple[TerminationRight, ...] = ()
    closeout_netting_permitted: bool = False
    settlement_convention_id: str | None = None
    notes: str = ""

    def __post_init__(self) -> None:
        rights = tuple(self.rights)
        if any(not isinstance(right, TerminationRight) for right in rights):
            raise TypeError("rights must contain TerminationRight instances")
        if type(self.closeout_netting_permitted) is not bool:
            raise TypeError("closeout_netting_permitted must be bool")
        if not isinstance(self.notes, str):
            raise TypeError("notes must be a string")

        object.__setattr__(
            self, "maturity_treatment", _text(self.maturity_treatment, "maturity_treatment")
        )
        object.__setattr__(self, "rights", rights)
        object.__setattr__(
            self,
            "settlement_convention_id",
            _opt_text(self.settlement_convention_id, "settlement_convention_id"),
        )

    def supports_trigger(self, trigger_type: TerminationTriggerType | str) -> bool:
        """Return True if ``trigger_type`` is included in this convention."""
        target = TerminationTriggerType(trigger_type)
        if target is TerminationTriggerType.MATURITY:
            return True
        return any(right.trigger_type is target for right in self.rights)

    def rights_for(self, trigger_type: TerminationTriggerType | str) -> tuple[TerminationRight, ...]:
        """Return termination rights matching ``trigger_type``."""
        target = TerminationTriggerType(trigger_type)
        return tuple(right for right in self.rights if right.trigger_type is target)


def default_termination_convention(
    *,
    allow_mutual_termination: bool = True,
    allow_contractual_early_termination: bool = False,
    settlement_convention_id: str | None = None,
) -> TerminationConvention:
    """Build a standard termination convention with maturity and optional early triggers."""
    rights: list[TerminationRight] = [
        TerminationRight(
            trigger_type=TerminationTriggerType.MATURITY,
            settlement_convention_id=settlement_convention_id,
        )
    ]
    if allow_mutual_termination:
        rights.append(
            TerminationRight(
                trigger_type=TerminationTriggerType.MUTUAL_TERMINATION,
                exercisable_by=OptionHolder.MUTUAL,
                requires_mutual_consent=True,
                settlement_convention_id=settlement_convention_id,
            )
        )
    if allow_contractual_early_termination:
        rights.append(
            TerminationRight(
                trigger_type=TerminationTriggerType.CONTRACTUAL_EARLY_TERMINATION,
                exercisable_by=OptionHolder.EITHER_PARTY,
                settlement_convention_id=settlement_convention_id,
            )
        )
    return TerminationConvention(
        rights=tuple(rights),
        settlement_convention_id=settlement_convention_id,
    )
