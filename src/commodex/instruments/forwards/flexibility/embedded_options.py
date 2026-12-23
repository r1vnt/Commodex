"""References to economically optional contractual features, and the boundary with valuation.

Forwards describe the rights: holder, kind, exercise style, the obligations
they act on, outstanding status and the payoff they lead to. Valuation,
optimal or stochastic exercise, Greeks and real-options models are out of
scope; ``valuation_owner`` names the package expected to own them (for
example ``"options"``, ``"physical"``, ``"gas"`` or ``"structured"``).
Materially non-linear arrangements, such as swing contracts, are flagged so
they are owned there rather than by the forward.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable
from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum

from ....core.conventions.contract import ExerciseStyle
from ...specifications.identifiers import _text
from ..exceptions import ForwardValidationError
from .rights import RightStatus

__all__ = ["EmbeddedOptionKind", "EmbeddedOptionReference", "OptionalityRegister", "OutstandingRight"]


class EmbeddedOptionKind(StrEnum):
    VOLUME = "volume"
    SWING = "swing"
    TIMING = "timing"
    DESTINATION = "destination"
    LOCATION = "location"
    GRADE = "grade"
    SUBSTITUTION = "substitution"
    NOMINATION = "nomination"
    CARRY_FORWARD = "carry_forward"
    MAKE_UP = "make_up"
    CANCELLATION = "cancellation"
    EXTENSION = "extension"
    PRICE = "price"


_NON_LINEAR = {EmbeddedOptionKind.SWING, EmbeddedOptionKind.VOLUME, EmbeddedOptionKind.MAKE_UP,
               EmbeddedOptionKind.PRICE}


@dataclass(frozen=True, slots=True)
class EmbeddedOptionReference:
    right_id: str
    kind: EmbeddedOptionKind
    holder: str
    exercise_style: ExerciseStyle
    obligation_ids: tuple[str, ...] = ()
    expires_at: datetime | None = None
    payoff_reference: str | None = None
    valuation_owner: str | None = None
    materially_non_linear: bool | None = None

    def __post_init__(self):
        object.__setattr__(self, "right_id", _text(self.right_id, "right_id"))
        object.__setattr__(self, "kind", EmbeddedOptionKind(self.kind))
        object.__setattr__(self, "holder", _text(self.holder, "holder"))
        object.__setattr__(self, "exercise_style", ExerciseStyle(self.exercise_style))
        object.__setattr__(self, "obligation_ids", tuple(_text(o, "obligation id") for o in self.obligation_ids))
        if self.materially_non_linear is None:
            object.__setattr__(self, "materially_non_linear", self.kind in _NON_LINEAR)
        if self.materially_non_linear and not self.valuation_owner:
            raise ForwardValidationError(
                f"{self.right_id} is materially non-linear: name the package that owns its valuation")

    @property
    def requires_external_valuation(self) -> bool:
        """Forwards never value optionality; this flags rights whose value is material."""
        return bool(self.materially_non_linear or self.payoff_reference)


@dataclass(frozen=True, slots=True)
class OutstandingRight:
    reference: EmbeddedOptionReference
    status: RightStatus


@dataclass(frozen=True, slots=True)
class OptionalityRegister:
    """Every embedded option of one forward, with a status source per right."""

    references: tuple[EmbeddedOptionReference, ...]

    def __post_init__(self):
        refs = tuple(self.references)
        if len({r.right_id for r in refs}) != len(refs):
            raise ForwardValidationError("Embedded option right ids must be unique")
        object.__setattr__(self, "references", refs)

    def statuses(self, status_of: Callable[[EmbeddedOptionReference], RightStatus], *,
                 as_of: datetime) -> tuple[OutstandingRight, ...]:
        """Each right's status: ``status_of`` reads it from its resolver; expiry dates are applied on top."""
        result = []
        for ref in self.references:
            status = RightStatus(status_of(ref))
            if ref.expires_at is not None and as_of > ref.expires_at and status.outstanding:
                status = RightStatus.EXPIRED
            result.append(OutstandingRight(ref, status))
        return tuple(result)

    def outstanding(self, status_of, *, as_of: datetime) -> tuple[OutstandingRight, ...]:
        return tuple(r for r in self.statuses(status_of, as_of=as_of) if r.status.outstanding)

    def by_owner(self) -> dict[str, tuple[EmbeddedOptionReference, ...]]:
        owners: dict[str, list[EmbeddedOptionReference]] = {}
        for ref in self.references:
            owners.setdefault(ref.valuation_owner or "forwards", []).append(ref)
        return {k: tuple(v) for k, v in owners.items()}

    def of_kind(self, kinds: Iterable[EmbeddedOptionKind]) -> tuple[EmbeddedOptionReference, ...]:
        kinds = {EmbeddedOptionKind(k) for k in kinds}
        return tuple(r for r in self.references if r.kind in kinds)
