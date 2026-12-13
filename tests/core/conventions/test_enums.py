from decimal import Decimal

import pytest

from commodex.core import conventions
from commodex.core.calendar import enums as calendar_enums
from commodex.core.conventions import enums, types


def test_shared_enum_identity():
    assert enums.IntervalBoundary is calendar_enums.IntervalBoundary
    assert enums.ConventionFamily is types.ConventionFamily
    assert enums.MissingDataPolicy is not calendar_enums.MissingDataPolicy


@pytest.mark.parametrize("name", enums.__all__)
def test_public_imports_and_wire_values(name):
    enum = getattr(enums, name)
    assert name in conventions.__all__
    assert getattr(conventions, name) is enum
    for member in enum:
        assert enum(member.name.lower()) is member


@pytest.mark.parametrize(
    "mode, expected",
    [
        (enums.RoundingMode.HALF_UP, (3, -3)),
        (enums.RoundingMode.HALF_EVEN, (2, -2)),
        (enums.RoundingMode.FLOOR, (2, -3)),
        (enums.RoundingMode.CEILING, (3, -2)),
        (enums.RoundingMode.TOWARDS_ZERO, (2, -2)),
    ],
)
def test_decimal_rounding(mode, expected):
    values = (Decimal("2.5"), Decimal("-2.5"))
    assert tuple(v.quantize(Decimal(1), rounding=mode.decimal_rounding) for v in values) == expected
