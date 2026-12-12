from datetime import UTC, date, datetime

import pytest

from commodex.core.calendar.periods.types import PricingPeriodContext
from commodex.core.calendar.types import UTCTimestamp


@pytest.fixture
def physical_metadata():
    known = UTCTimestamp(datetime(2026, 12, 1, tzinfo=UTC))
    return {
        "published_at": known,
        "recorded_at": known,
        "effective_from": date(2026, 1, 1),
    }


@pytest.fixture
def physical_context():
    known = UTCTimestamp(datetime(2026, 12, 10, tzinfo=UTC))
    return PricingPeriodContext(known, known, strict=False)
