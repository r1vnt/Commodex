"""CSV lifecycle event adapter for tabular exchange/vendor/operations exports (Section 25)."""

from __future__ import annotations

from collections.abc import Iterable, Mapping
import csv
from datetime import date, datetime
import io
from pathlib import Path

from ....core.calendar.types import UTCTimestamp
from ..enums import LifecycleEventStatus, LifecycleEventType
from ..types import LifecycleEvent, TemporalPoint
from .base import (
    BaseLifecycleAdapter,
    LifecycleAdapterError,
    LifecycleProviderCategory,
    filter_events_window,
)

__all__ = ("CsvLifecycleAdapter",)

_KNOWN_COLUMNS = frozenset(
    {
        "event_id",
        "instrument_id",
        "event_type",
        "status",
        "scheduled_at",
        "effective_at",
        "occurred_at",
        "recorded_at",
        "published_at",
        "calendar_id",
        "rule_id",
    }
)


def _parse_csv_temporal(raw: str | None) -> TemporalPoint | None:
    if raw is None:
        return None
    cleaned = raw.strip()
    if not cleaned:
        return None
    if "T" not in cleaned and " " not in cleaned:
        return date.fromisoformat(cleaned)
    if cleaned.endswith("Z"):
        cleaned = cleaned[:-1] + "+00:00"
    return UTCTimestamp(datetime.fromisoformat(cleaned))


def _parse_csv_utc(raw: str | None) -> UTCTimestamp | None:
    pt = _parse_csv_temporal(raw)
    if pt is None:
        return None
    if isinstance(pt, UTCTimestamp):
        return pt
    raise LifecycleAdapterError(
        f"Expected timezone-aware ISO 8601 timestamp for UTC column, got date-only {raw!r}"
    )


class CsvLifecycleAdapter(BaseLifecycleAdapter):
    """External lifecycle event provider parsing flat CSV tables."""

    def __init__(
        self,
        events: Iterable[LifecycleEvent] = (),
        *,
        provider_id: str = "csv.lifecycle",
        category: LifecycleProviderCategory | str = LifecycleProviderCategory.USER_CONFIGURATION,
    ) -> None:
        super().__init__(provider_id, category=category)
        grouped: dict[str, list[LifecycleEvent]] = {}
        for ev in events:
            grouped.setdefault(str(ev.instrument_id), []).append(ev)
        self._by_instrument = {k: tuple(v) for k, v in grouped.items()}

    @classmethod
    def from_csv_text(
        cls,
        text: str,
        *,
        provider_id: str = "csv.lifecycle",
        category: LifecycleProviderCategory | str = LifecycleProviderCategory.USER_CONFIGURATION,
        column_map: Mapping[str, str] | None = None,
        delimiter: str = ",",
    ) -> CsvLifecycleAdapter:
        """Parse lifecycle events from CSV text, capturing unmapped extra columns in ``payload``."""
        col_map = dict(column_map or {})
        reader = csv.DictReader(io.StringIO(text), delimiter=delimiter)
        if reader.fieldnames is None:
            raise LifecycleAdapterError("CSV lifecycle input is missing a header row")

        events: list[LifecycleEvent] = []
        for row_idx, row in enumerate(reader, start=2):
            normalised: dict[str, str] = {}
            for raw_key, val in row.items():
                if raw_key is None:
                    continue
                canonical_key = col_map.get(raw_key.strip(), raw_key.strip())
                normalised[canonical_key] = (val or "").strip()

            try:
                extra_payload = {
                    k: v for k, v in normalised.items() if k not in _KNOWN_COLUMNS and v != ""
                }
                ev = LifecycleEvent(
                    event_id=normalised["event_id"],
                    instrument_id=normalised["instrument_id"],
                    event_type=LifecycleEventType(normalised["event_type"]),
                    status=LifecycleEventStatus(normalised.get("status") or "scheduled"),
                    scheduled_at=_parse_csv_temporal(normalised.get("scheduled_at")),
                    effective_at=_parse_csv_temporal(normalised.get("effective_at")),
                    occurred_at=_parse_csv_temporal(normalised.get("occurred_at")),
                    recorded_at=_parse_csv_utc(normalised.get("recorded_at")),
                    published_at=_parse_csv_utc(normalised.get("published_at")),
                    calendar_id=normalised.get("calendar_id") or None,
                    rule_id=normalised.get("rule_id") or None,
                    payload=extra_payload,
                )
            except Exception as exc:
                raise LifecycleAdapterError(
                    f"Failed to parse lifecycle CSV row {row_idx}: {exc}"
                ) from exc
            events.append(ev)

        return cls(events, provider_id=provider_id, category=category)

    @classmethod
    def from_file(
        cls,
        path: str | Path,
        *,
        provider_id: str | None = None,
        category: LifecycleProviderCategory | str = LifecycleProviderCategory.USER_CONFIGURATION,
        column_map: Mapping[str, str] | None = None,
        delimiter: str = ",",
    ) -> CsvLifecycleAdapter:
        file_path = Path(path)
        return cls.from_csv_text(
            file_path.read_text(encoding="utf-8"),
            provider_id=provider_id or f"csv:{file_path.name}",
            category=category,
            column_map=column_map,
            delimiter=delimiter,
        )

    def list_instruments(self) -> tuple[str, ...]:
        return tuple(sorted(self._by_instrument.keys()))

    def get_events(
        self,
        instrument_id: str,
        *,
        start: date | datetime | UTCTimestamp | None = None,
        end: date | datetime | UTCTimestamp | None = None,
        as_of: date | datetime | UTCTimestamp | None = None,
    ) -> tuple[LifecycleEvent, ...]:
        return filter_events_window(
            self._by_instrument.get(str(instrument_id), ()),
            start=start,
            end=end,
            as_of=as_of,
        )

    def get_historical_events(
        self,
        instrument_id: str,
        *,
        as_of: date | datetime | UTCTimestamp,
        start: date | datetime | UTCTimestamp | None = None,
        end: date | datetime | UTCTimestamp | None = None,
    ) -> tuple[LifecycleEvent, ...]:
        return self.get_events(instrument_id, start=start, end=end, as_of=as_of)
