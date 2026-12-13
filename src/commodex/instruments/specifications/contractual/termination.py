"""Early termination, maturity, and contract extension term specifications."""

from __future__ import annotations

from dataclasses import dataclass

from ....core.conventions.contract import (
    ContractExtensionConvention,
    TerminationConvention,
    TerminationRight,
    TerminationTriggerType,
)
from ..identifiers import _text

__all__ = [
    "TerminationSpecification",
]


def _opt_text(value: object, name: str) -> str | None:
    if value is None:
        return None
    return _text(value, name)


@dataclass(frozen=True, slots=True)
class TerminationSpecification:
    """Declarative contractual termination, break-clause, and extension provisions."""

    triggers: tuple[TerminationTriggerType, ...] = (TerminationTriggerType.MATURITY,)
    termination_rights: tuple[TerminationRight, ...] = ()
    termination_convention: TerminationConvention | None = None
    extension_convention: ContractExtensionConvention | None = None
    mutual_termination_permitted: bool = True
    close_out_valuation_convention_id: str | None = None
    convention_id: str | None = None

    def __post_init__(self) -> None:
        trigs = tuple(dict.fromkeys(TerminationTriggerType(t) for t in self.triggers))
        if not trigs:
            raise ValueError("TerminationSpecification requires at least one termination trigger")
        object.__setattr__(self, "triggers", trigs)
        rights = tuple(self.termination_rights)
        if any(not isinstance(r, TerminationRight) for r in rights):
            raise TypeError("termination_rights must contain TerminationRight instances")
        object.__setattr__(self, "termination_rights", rights)
        if self.termination_convention is not None and not isinstance(
            self.termination_convention, TerminationConvention
        ):
            raise TypeError("termination_convention must be a TerminationConvention")
        if self.extension_convention is not None and not isinstance(
            self.extension_convention, ContractExtensionConvention
        ):
            raise TypeError("extension_convention must be a ContractExtensionConvention")
        if type(self.mutual_termination_permitted) is not bool:
            raise TypeError("mutual_termination_permitted must be bool")
        object.__setattr__(
            self,
            "close_out_valuation_convention_id",
            _opt_text(self.close_out_valuation_convention_id, "close_out_valuation_convention_id"),
        )
        object.__setattr__(self, "convention_id", _opt_text(self.convention_id, "convention_id"))

    @property
    def supports_early_termination(self) -> bool:
        return any(t is not TerminationTriggerType.MATURITY for t in self.triggers) or bool(
            self.termination_rights
        )
