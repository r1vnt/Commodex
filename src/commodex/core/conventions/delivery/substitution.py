"""Contractual substitution rules for permitted alternative grades or delivery locations."""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from decimal import Decimal
from typing import cast

from .enums import SubstitutionScope

__all__ = [
    "SubstitutionConvention",
    "SubstitutionOption",
    "validate_substitution",
]


def _opt_text(value: object, name: str) -> str | None:
    if value is None:
        return None
    if not isinstance(value, str):
        raise TypeError(f"{name} must be a string")
    cleaned = value.strip()
    if not cleaned:
        raise ValueError(f"{name} cannot be blank")
    return cleaned


def _decimal(value: object, name: str) -> Decimal:
    if isinstance(value, bool) or not isinstance(value, (Decimal, int)):
        raise TypeError(f"{name} must be a Decimal or int")
    result = Decimal(value) if isinstance(value, int) else value
    if not result.is_finite():
        raise ValueError(f"{name} must be finite")
    return result


@dataclass(frozen=True, slots=True)
class SubstitutionOption:
    """One contractually approved alternative grade and/or delivery location."""

    grade_id: str | None = None
    location_id: str | None = None
    price_differential: Decimal = Decimal(0)
    differential_unit: str | None = None
    description: str = ""

    def __post_init__(self) -> None:
        g = _opt_text(self.grade_id, "grade_id")
        loc = _opt_text(self.location_id, "location_id")
        if g is None and loc is None:
            raise ValueError("SubstitutionOption must specify grade_id, location_id, or both")
        object.__setattr__(self, "grade_id", g)
        object.__setattr__(self, "location_id", loc)
        object.__setattr__(
            self, "price_differential", _decimal(self.price_differential, "price_differential")
        )
        object.__setattr__(
            self, "differential_unit", _opt_text(self.differential_unit, "differential_unit")
        )
        if not isinstance(self.description, str):
            raise TypeError("description must be a string")


@dataclass(frozen=True, slots=True)
class SubstitutionConvention:
    """Specifies permitted alternative grades/locations and required consent or adjustments."""

    scope: SubstitutionScope | str = SubstitutionScope.PROHIBITED
    permitted_options: Iterable[SubstitutionOption] = ()
    requires_counterparty_consent: bool = True
    requires_price_adjustment: bool = False
    description: str = ""

    def __post_init__(self) -> None:
        scope = SubstitutionScope(self.scope)
        object.__setattr__(self, "scope", scope)
        opts = tuple(self.permitted_options)
        if not all(isinstance(opt, SubstitutionOption) for opt in opts):
            raise TypeError("permitted_options must contain SubstitutionOption instances")
        if scope is SubstitutionScope.PROHIBITED and opts:
            raise ValueError("PROHIBITED substitution cannot list permitted_options")
        object.__setattr__(self, "permitted_options", opts)
        if type(self.requires_counterparty_consent) is not bool:
            raise TypeError("requires_counterparty_consent must be a bool")
        if type(self.requires_price_adjustment) is not bool:
            raise TypeError("requires_price_adjustment must be a bool")
        if not isinstance(self.description, str):
            raise TypeError("description must be a string")


def validate_substitution(
    convention: SubstitutionConvention,
    *,
    proposed_grade_id: str | None = None,
    proposed_location_id: str | None = None,
    counterparty_consented: bool = False,
    price_adjustment_supplied: bool = False,
) -> SubstitutionOption:
    """Validate a proposed grade/location substitution and return the matching approved option."""
    if not isinstance(convention, SubstitutionConvention):
        raise TypeError("convention must be a SubstitutionConvention")
    scope = cast(SubstitutionScope, convention.scope)
    if scope is SubstitutionScope.PROHIBITED:
        raise ValueError("Delivery substitution is prohibited by convention")
    if proposed_grade_id is not None and scope is SubstitutionScope.LOCATION_ONLY:
        raise ValueError("Grade substitution is not permitted under scope='location_only'")
    if proposed_location_id is not None and scope is SubstitutionScope.GRADE_ONLY:
        raise ValueError("Location substitution is not permitted under scope='grade_only'")
    if convention.requires_counterparty_consent and not counterparty_consented:
        raise ValueError("Delivery substitution requires counterparty consent")
    if convention.requires_price_adjustment and not price_adjustment_supplied:
        raise ValueError("Delivery substitution requires an explicit price adjustment")

    for opt in convention.permitted_options:
        if opt.grade_id == proposed_grade_id and opt.location_id == proposed_location_id:
            return opt
    raise ValueError(
        f"Proposed substitution (grade={proposed_grade_id!r}, location={proposed_location_id!r}) "
        "is not in permitted_options"
    )
