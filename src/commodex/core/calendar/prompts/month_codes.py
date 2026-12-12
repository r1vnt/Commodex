"""Bidirectional standard futures delivery month-code infrastructure (F..Z)."""

from __future__ import annotations

import re
from datetime import date, datetime
from typing import Any

from ..constants import (
    FUTURES_CODE_TO_MONTH,
    FUTURES_MONTH_CODES,
    FUTURES_MONTH_TO_CODE,
    MONTH_ABBREVIATIONS,
    MONTH_NAMES,
)
from ..exceptions import InvalidMonthCodeError
from ..types import YearMonth
from .enums import FuturesMonthCode

_FULL_NAME_TO_MONTH: dict[str, int] = {
    name.lower(): num for num, name in MONTH_NAMES.items()
}
_ABBR_TO_MONTH: dict[str, int] = {
    abbr.lower(): num for num, abbr in MONTH_ABBREVIATIONS.items()
}
_FUTURES_CODE_YEAR_RE = re.compile(
    r"^\s*([FGHJKMNQUVXZfghjkmnquvxz])(?:(\d{1,4}))?\s*$"
)
_ISO_YM_RE = re.compile(r"^\s*(\d{4})-(\d{2})\s*$")


def is_valid_month_code(value: Any, *, case_sensitive: bool = False) -> bool:
    """Return ``True`` if ``value`` is a valid standard futures month code (F..Z)."""
    if isinstance(value, FuturesMonthCode):
        return True
    if type(value) is not str:
        return False
    token = value.strip()
    if len(token) != 1:
        return False
    return (
        (token in FUTURES_CODE_TO_MONTH)
        if case_sensitive
        else (token.upper() in FUTURES_CODE_TO_MONTH)
    )


def validate_month_code(
    value: Any, *, case_sensitive: bool = False
) -> FuturesMonthCode:
    """Validate and return canonical :class:`FuturesMonthCode`, raising :class:`InvalidMonthCodeError`."""
    if isinstance(value, FuturesMonthCode):
        return value
    if type(value) is not str or not value.strip():
        raise InvalidMonthCodeError(f"Invalid futures month code {value!r}.")
    token = value.strip()
    key = token if case_sensitive else token.upper()
    if key not in FUTURES_CODE_TO_MONTH:
        raise InvalidMonthCodeError(
            f"Unsupported futures month code {value!r}; expected one of {FUTURES_MONTH_CODES}."
        )
    return FuturesMonthCode.from_code(key)


def _extract_month(value: Any, *, case_sensitive: bool = False) -> int:
    if isinstance(value, FuturesMonthCode):
        return value.month_number
    if isinstance(value, YearMonth):
        return value.month
    if type(value) is date:
        return value.month
    if type(value) is datetime:
        raise InvalidMonthCodeError(
            "Exact datetime.date is required for month extraction, not datetime."
        )
    if type(value) is int:
        if 1 <= value <= 12:
            return value
        raise InvalidMonthCodeError(f"Month integer must lie in 1..12, got {value}.")
    if type(value) is bool:
        raise InvalidMonthCodeError("Boolean values are not valid month numbers.")
    if type(value) is not str:
        raise InvalidMonthCodeError(
            f"Unsupported month representation {type(value).__name__}."
        )
    raw = value.strip()
    if not raw:
        raise InvalidMonthCodeError("Month string cannot be empty.")

    iso_match = _ISO_YM_RE.match(raw)
    if iso_match:
        m = int(iso_match.group(2))
        if not 1 <= m <= 12:
            raise InvalidMonthCodeError(f"Invalid ISO month in {value!r}.")
        return m

    if raw.isdigit() and len(raw) <= 2:
        m = int(raw)
        if not 1 <= m <= 12:
            raise InvalidMonthCodeError(f"Month number {m} out of range 1..12.")
        return m

    key = raw if case_sensitive else raw.upper()
    if len(raw) == 1:
        if key in FUTURES_CODE_TO_MONTH:
            return FUTURES_CODE_TO_MONTH[key]
        raise InvalidMonthCodeError(
            f"Unknown or ambiguous single-letter month token {value!r}."
        )

    low = raw.lower()
    if low in _FULL_NAME_TO_MONTH:
        if case_sensitive and raw != MONTH_NAMES[_FULL_NAME_TO_MONTH[low]]:
            raise InvalidMonthCodeError(f"Case mismatch for month name {value!r}.")
        return _FULL_NAME_TO_MONTH[low]
    if low in _ABBR_TO_MONTH:
        m = _ABBR_TO_MONTH[low]
        if case_sensitive and raw not in {
            MONTH_ABBREVIATIONS[m],
            MONTH_ABBREVIATIONS[m].upper(),
        }:
            raise InvalidMonthCodeError(
                f"Case mismatch for abbreviated month {value!r}."
            )
        return m
    raise InvalidMonthCodeError(f"Invalid or ambiguous month representation {value!r}.")


def encode_month(value: Any, *, case_sensitive: bool = False) -> FuturesMonthCode:
    """Encode integer, name, abbreviation, code, ISO year-month, ``YearMonth``, or ``date`` to :class:`FuturesMonthCode`."""
    month_num = _extract_month(value, case_sensitive=case_sensitive)
    return FuturesMonthCode.from_month(month_num)


def decode_month(code: Any, *, case_sensitive: bool = False) -> int:
    """Decode a futures month code or representation into calendar month integer ``1..12``."""
    return encode_month(code, case_sensitive=case_sensitive).month_number


def month_code_to_number(
    code: str | FuturesMonthCode, *, case_sensitive: bool = False
) -> int:
    return validate_month_code(code, case_sensitive=case_sensitive).month_number


def month_number_to_code(month: int) -> FuturesMonthCode:
    if type(month) is not int or not 1 <= month <= 12:
        raise InvalidMonthCodeError(f"Month number must lie in 1..12, got {month!r}.")
    return FuturesMonthCode.from_month(month)


def month_name_to_code(name: str, *, case_sensitive: bool = False) -> FuturesMonthCode:
    if type(name) is not str or not name.strip():
        raise InvalidMonthCodeError("Month name must be a non-empty string.")
    raw = name.strip()
    low = raw.lower()
    if low in _FULL_NAME_TO_MONTH:
        num = _FULL_NAME_TO_MONTH[low]
        if case_sensitive and raw not in {MONTH_NAMES[num], MONTH_NAMES[num].upper()}:
            raise InvalidMonthCodeError(f"Case mismatch for month name {name!r}.")
        return FuturesMonthCode.from_month(num)
    if low in _ABBR_TO_MONTH:
        num = _ABBR_TO_MONTH[low]
        if case_sensitive and raw not in {
            MONTH_ABBREVIATIONS[num],
            MONTH_ABBREVIATIONS[num].upper(),
        }:
            raise InvalidMonthCodeError(
                f"Case mismatch for month abbreviation {name!r}."
            )
        return FuturesMonthCode.from_month(num)
    raise InvalidMonthCodeError(f"Invalid or ambiguous month name {name!r}.")


def month_code_to_name(
    code: str | FuturesMonthCode, *, abbreviated: bool = False, uppercase: bool = False
) -> str:
    mc = validate_month_code(code)
    out = mc.short_name if abbreviated else mc.full_name
    return out.upper() if uppercase else out


def normalise_month_code(value: Any, *, case_sensitive: bool = False) -> str:
    """Return canonical single-character uppercase futures month code string."""
    return encode_month(value, case_sensitive=case_sensitive).value


def _parse_optional_year_month(
    value: Any,
) -> tuple[FuturesMonthCode, int | None, int | None, str]:
    """Return ``(FuturesMonthCode, resolved_year_or_None, year_digits_or_None, kind)``."""
    if isinstance(value, YearMonth):
        return value.month_code, value.year, 4, "year_month"
    if type(value) is date:
        return FuturesMonthCode.from_month(value.month), value.year, 4, "year_month"
    if isinstance(value, FuturesMonthCode):
        return value, None, None, "bare"
    if type(value) is int:
        return month_number_to_code(value), None, None, "bare"
    if type(value) is str:
        raw = value.strip()
        iso_match = _ISO_YM_RE.match(raw)
        if iso_match:
            y, m = int(iso_match.group(1)), int(iso_match.group(2))
            if not 1 <= m <= 12 or not 1 <= y <= 9999:
                raise InvalidMonthCodeError(f"Invalid ISO year-month {value!r}.")
            return FuturesMonthCode.from_month(m), y, 4, "iso"
        m_match = _FUTURES_CODE_YEAR_RE.match(raw)
        if m_match and m_match.group(2) is not None:
            mc = FuturesMonthCode.from_code(m_match.group(1).upper())
            digits = m_match.group(2)
            if len(digits) == 4:
                return mc, int(digits), 4, "code"
            if len(digits) == 2:
                return mc, int(digits), 2, "code_2d"
            if len(digits) == 1:
                return mc, int(digits), 1, "code_1d"
            raise InvalidMonthCodeError(f"Unsupported year digit length in {value!r}.")
        return encode_month(raw), None, None, "bare"
    raise InvalidMonthCodeError(f"Unsupported month-code input {value!r}.")


def offset_month_code(
    value: Any, months: int, *, year: int | None = None
) -> str | YearMonth | FuturesMonthCode:
    """Offset a month code by ``months``, retaining and rolling calendar year information.

    Examples:
        - ``offset_month_code("Z27", 1)`` -> ``"F28"``
        - ``offset_month_code("Z2027", 1)`` -> ``"F2028"``
        - ``offset_month_code(YearMonth(2027, 12), 1)`` -> ``YearMonth(2028, 1)``
        - ``offset_month_code("Z", 1, year=2027)`` -> ``"F2028"`` (or ``YearMonth`` when YearMonth input)
    """
    if type(months) is not int:
        raise InvalidMonthCodeError("Offset months must be an exact int.")
    mc, parsed_y, digits, kind = _parse_optional_year_month(value)
    if year is not None:
        if type(year) is not int or not 1 <= year <= 9999:
            raise InvalidMonthCodeError(
                f"Explicit year must lie in 1..9999, got {year!r}."
            )
        effective_y = year
        digits = 4 if digits is None else digits
        if kind == "bare":
            kind = "code"
    else:
        effective_y = parsed_y

    if kind == "code_2d" and effective_y is not None:
        # Preserve modulo-100 year wrap cleanly; century shift requires 4-digit year.
        idx = (effective_y * 12 + (mc.month_number - 1)) + months
        new_y_mod, zero_m = divmod(idx, 12)
        new_code = FuturesMonthCode.from_month(zero_m + 1)
        return f"{new_code.value}{new_y_mod % 100:02d}"
    if kind == "code_1d" and effective_y is not None:
        idx = (effective_y * 12 + (mc.month_number - 1)) + months
        new_y_mod, zero_m = divmod(idx, 12)
        new_code = FuturesMonthCode.from_month(zero_m + 1)
        return f"{new_code.value}{new_y_mod % 10}"
    if effective_y is not None:
        shifted = YearMonth(effective_y, mc.month_number).offset(months)
        if kind == "year_month":
            return shifted
        if kind == "iso":
            return str(shifted)
        return shifted.code(year_digits=4 if digits == 4 else 2)

    # Bare month code without year: cyclic calendar month lookup
    zero_m = (mc.month_number - 1 + months) % 12
    return FuturesMonthCode.from_month(zero_m + 1)


def next_month_code(
    value: Any, *, year: int | None = None
) -> str | YearMonth | FuturesMonthCode:
    return offset_month_code(value, 1, year=year)


def previous_month_code(
    value: Any, *, year: int | None = None
) -> str | YearMonth | FuturesMonthCode:
    return offset_month_code(value, -1, year=year)


def compare_month_codes(lhs: Any, rhs: Any) -> int:
    """Compare two month codes chronologically (with year if present) or within annual cycle."""
    lm, ly, _ld, lk = _parse_optional_year_month(lhs)
    rm, ry, _rd, rk = _parse_optional_year_month(rhs)
    if (ly is not None) != (ry is not None):
        raise InvalidMonthCodeError(
            "Cannot compare year-qualified month code against bare month code."
        )
    if ly is not None and ry is not None:
        if (lk in {"code_1d", "code_2d"} or rk in {"code_1d", "code_2d"}) and lk != rk:
            raise InvalidMonthCodeError(
                "Cannot compare month codes of different abbreviated year precision."
            )
        a = (ly, lm.month_number)
        b = (ry, rm.month_number)
    else:
        a = (0, lm.month_number)
        b = (0, rm.month_number)
    return -1 if a < b else (1 if a > b else 0)


def month_codes_between(
    start: Any, end: Any, *, inclusive_end: bool = True
) -> tuple[Any, ...]:
    """Enumerate consecutive month codes from ``start`` to ``end``."""
    lm, ly, _ld, lk = _parse_optional_year_month(start)
    rm, ry, _rd, rk = _parse_optional_year_month(end)
    if ly is None or ry is None:
        # Bare cycle within one year (if end < start, wraps cleanly only if allowed? No: within 1..12)
        if ly is not None or ry is not None:
            raise InvalidMonthCodeError(
                "month_codes_between requires both bounds to share year precision."
            )
        s_m, e_m = lm.month_number, rm.month_number
        if e_m < s_m:
            raise InvalidMonthCodeError(
                "Bare month_codes_between requires start <= end."
            )
        stop = e_m + (1 if inclusive_end else 0)
        return tuple(FuturesMonthCode.from_month(m) for m in range(s_m, stop))

    if lk in {"code_1d", "code_2d"} or rk in {"code_1d", "code_2d"}:
        if lk != rk:
            raise InvalidMonthCodeError(
                "month_codes_between requires matching year precision."
            )
        if lk == "code_2d" and ry < ly and (ly - ry) > 50:
            # Cross-century e.g. Z99 -> F00 vs reversed
            raise InvalidMonthCodeError(
                "Reversed or cross-century 2-digit bounds require 4-digit years."
            )
    start_idx = ly * 12 + (lm.month_number - 1)
    end_idx = ry * 12 + (rm.month_number - 1)
    if end_idx < start_idx:
        raise InvalidMonthCodeError("month_codes_between requires start <= end.")
    step_count = (end_idx - start_idx) + (1 if inclusive_end else 0)
    return tuple(offset_month_code(start, i) for i in range(step_count))


def generate_month_codes(
    start: Any, count: int, *, year: int | None = None, step_months: int = 1
) -> tuple[Any, ...]:
    """Generate ``count`` consecutive futures month codes starting at ``start``."""
    if type(count) is not int or count < 0:
        raise InvalidMonthCodeError("count must be a non-negative integer.")
    if type(step_months) is not int or step_months == 0:
        raise InvalidMonthCodeError("step_months must be a non-zero integer.")
    return tuple(
        offset_month_code(start, i * step_months, year=year) for i in range(count)
    )


__all__ = (
    "FUTURES_CODE_TO_MONTH",
    "FUTURES_MONTH_CODES",
    "FUTURES_MONTH_TO_CODE",
    "FuturesMonthCode",
    "compare_month_codes",
    "decode_month",
    "encode_month",
    "generate_month_codes",
    "is_valid_month_code",
    "month_code_to_name",
    "month_code_to_number",
    "month_codes_between",
    "month_name_to_code",
    "month_number_to_code",
    "next_month_code",
    "normalise_month_code",
    "offset_month_code",
    "previous_month_code",
    "validate_month_code",
)
