"""Versioned references, with the canonical payoff identity owned by Base."""
from dataclasses import dataclass
from ..base.types import PayoffReference
from ..specifications.identifiers import _text
from .types import _opt_text

__all__ = ("PayoffReference", "ExpressionReference", "ImplementationReference")


@dataclass(frozen=True, slots=True)
class ExpressionReference:
    expression_id: str
    version: str | None = None

    def __post_init__(self):
        object.__setattr__(self, "expression_id", _text(self.expression_id, "expression_id"))
        object.__setattr__(self, "version", _opt_text(self.version, "version"))


@dataclass(frozen=True, slots=True)
class ImplementationReference:
    implementation_id: str
    version: str | None = None

    def __post_init__(self):
        object.__setattr__(self, "implementation_id", _text(self.implementation_id, "implementation_id"))
        object.__setattr__(self, "version", _opt_text(self.version, "version"))
