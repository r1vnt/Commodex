"""Quality substitution and grade optionality specifications."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal

from ....core.conventions.contract import NoticeRule, OptionHolder, QualityOptionalityRule
from ..identifiers import _text

__all__ = [
    "QualityOptionalitySpecification",
    "QualitySubstitutionOption",
]


def _opt_text(value: object, name: str) -> str | None:
    if value is None:
        return None
    return _text(value, name)


@dataclass(frozen=True, slots=True)
class QualitySubstitutionOption:
    """Single permitted substitute commodity grade and its price adjustment reference."""

    grade_id: str
    price_adjustment: Decimal | None = None
    adjustment_currency: str | None = None
    adjustment_convention_id: str | None = None
    requires_counterparty_consent: bool = False

    def __post_init__(self) -> None:
        object.__setattr__(self, "grade_id", _text(self.grade_id, "grade_id"))
        if self.price_adjustment is not None:
            if isinstance(self.price_adjustment, bool) or not isinstance(self.price_adjustment, (Decimal, int)):
                raise TypeError("price_adjustment must be an exact Decimal or int")
            dec = Decimal(self.price_adjustment)
            if not dec.is_finite():
                raise ValueError("price_adjustment must be finite")
            object.__setattr__(self, "price_adjustment", dec)
        ccy = _opt_text(self.adjustment_currency, "adjustment_currency")
        object.__setattr__(self, "adjustment_currency", ccy.upper() if ccy is not None else None)
        object.__setattr__(
            self,
            "adjustment_convention_id",
            _opt_text(self.adjustment_convention_id, "adjustment_convention_id"),
        )
        if type(self.requires_counterparty_consent) is not bool:
            raise TypeError("requires_counterparty_consent must be bool")


@dataclass(frozen=True, slots=True)
class QualityOptionalitySpecification:
    """Declarative quality substitution rights (alternative deliverable grades)."""

    primary_grade_id: str
    substitute_grades: tuple[QualitySubstitutionOption, ...]
    holder: OptionHolder | str = OptionHolder.SELLER
    core_rule: QualityOptionalityRule | None = None
    notice_rule: NoticeRule | None = None
    convention_id: str | None = None

    def __post_init__(self) -> None:
        primary = _text(self.primary_grade_id, "primary_grade_id")
        object.__setattr__(self, "primary_grade_id", primary)
        opts = tuple(self.substitute_grades)
        if not opts:
            raise ValueError("QualityOptionalitySpecification requires at least one substitute grade")
        if any(not isinstance(o, QualitySubstitutionOption) for o in opts):
            raise TypeError("substitute_grades must contain QualitySubstitutionOption instances")
        ids = [o.grade_id for o in opts]
        if len(set(ids)) != len(ids):
            raise ValueError("substitute_grades cannot contain duplicate grade_id values")
        if primary in ids:
            raise ValueError("primary_grade_id should not be repeated in substitute_grades")
        object.__setattr__(self, "substitute_grades", opts)
        object.__setattr__(self, "holder", OptionHolder(self.holder))
        if self.core_rule is not None and not isinstance(self.core_rule, QualityOptionalityRule):
            raise TypeError("core_rule must be a QualityOptionalityRule")
        if self.notice_rule is not None and not isinstance(self.notice_rule, NoticeRule):
            raise TypeError("notice_rule must be a NoticeRule")
        object.__setattr__(self, "convention_id", _opt_text(self.convention_id, "convention_id"))
