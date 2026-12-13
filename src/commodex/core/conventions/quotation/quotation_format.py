"""Display formatting and fractional notation parsing for commodity quotations."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from fractions import Fraction
from typing import cast

from ..enums import RoundingMode
from .enums import QuotationFormatStyle

__all__ = [
    "QuotationFormat",
    "parse_fractional_quote",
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
class QuotationFormat:
    """Display precision and notation convention for market quotations."""

    display_precision: int = 2
    style: QuotationFormatStyle | str = QuotationFormatStyle.DECIMAL
    unit_suffix: str | None = None
    show_sign: bool = False
    fractional_separator: str = "'"

    def __post_init__(self) -> None:
        if (
            isinstance(self.display_precision, bool)
            or not isinstance(self.display_precision, int)
            or self.display_precision < 0
        ):
            raise ValueError("display_precision must be a non-negative integer")
        object.__setattr__(self, "style", QuotationFormatStyle(self.style))
        object.__setattr__(self, "unit_suffix", _opt_text(self.unit_suffix, "unit_suffix"))
        if type(self.show_sign) is not bool:
            raise TypeError("show_sign must be a bool")
        if not isinstance(self.fractional_separator, str) or not self.fractional_separator:
            raise ValueError("fractional_separator must be a non-empty string")

    def format_quote(
        self,
        price: Decimal | int,
        *,
        rounding_mode: RoundingMode | str = RoundingMode.HALF_UP,
        include_suffix: bool = True,
    ) -> str:
        """Render ``price`` according to display precision and quotation style."""
        val = _decimal(price, "price")
        mode = RoundingMode(rounding_mode)
        style = cast(QuotationFormatStyle, self.style)

        if style in {
            QuotationFormatStyle.FRACTIONAL_EIGHTHS,
            QuotationFormatStyle.FRACTIONAL_QUARTERS,
        }:
            denom = 8 if style is QuotationFormatStyle.FRACTIONAL_EIGHTHS else 4
            sign_prefix = "-" if val < 0 else ("+" if self.show_sign and val > 0 else "")
            abs_val = abs(val)
            scaled = Fraction(abs_val) * denom
            total_parts = int(
                (Decimal(scaled.numerator) / Decimal(scaled.denominator)).quantize(
                    Decimal(1), rounding=mode.decimal_rounding
                )
            )
            whole, frac = divmod(total_parts, denom)
            core = f"{sign_prefix}{whole}{self.fractional_separator}{frac}"
            if include_suffix and self.unit_suffix:
                return f"{core} {self.unit_suffix}"
            return core

        quantum = (
            Decimal(1)
            if self.display_precision == 0
            else Decimal(1).scaleb(-self.display_precision)
        )
        rounded = val.quantize(quantum, rounding=mode.decimal_rounding)
        sign_prefix = "+" if self.show_sign and rounded > 0 else ""
        rendered = f"{sign_prefix}{rounded:.{self.display_precision}f}"

        if style is QuotationFormatStyle.PERCENTAGE:
            return f"{rendered}%"
        if style is QuotationFormatStyle.BASIS_POINTS:
            suffix = self.unit_suffix or "bps"
            return f"{rendered} {suffix}" if include_suffix else rendered
        if style is QuotationFormatStyle.POINTS:
            suffix = self.unit_suffix or "pts"
            return f"{rendered} {suffix}" if include_suffix else rendered
        if include_suffix and self.unit_suffix:
            return f"{rendered} {self.unit_suffix}"
        return rendered


def parse_fractional_quote(
    text: str,
    *,
    denominator: int = 8,
    separator: str = "'",
) -> Decimal:
    """Parse exchange fractional notation (e.g. ``\"450'2\"`` with denominator 8 -> ``Decimal(\"450.25\")``)."""
    if not isinstance(text, str) or not text.strip():
        raise ValueError("Fractional quote text must be non-empty")
    if isinstance(denominator, bool) or not isinstance(denominator, int) or denominator <= 0:
        raise ValueError("denominator must be a positive integer")
    cleaned = text.strip()
    sign = Decimal(-1) if cleaned.startswith("-") else Decimal(1)
    if cleaned[0] in "+-":
        cleaned = cleaned[1:]
    if separator not in cleaned:
        raise ValueError(f"Expected fractional separator {separator!r} in {text!r}")
    whole_str, frac_str = cleaned.split(separator, 1)
    if not whole_str.isdigit() or not frac_str.isdigit():
        raise ValueError(f"Invalid fractional quote {text!r}")
    whole = int(whole_str)
    frac = int(frac_str)
    if frac >= denominator:
        raise ValueError(f"Fractional part {frac} must be less than denominator {denominator}")
    exact = Fraction(whole * denominator + frac, denominator)
    return sign * (Decimal(exact.numerator) / Decimal(exact.denominator))
