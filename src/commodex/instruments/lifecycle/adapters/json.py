"""JSON and JSON-Lines lifecycle adapter using lossless event serialisation (Section 25)."""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from datetime import date, datetime
import json
from pathlib import Path
from typing import Any

from ....core.calendar.types import UTCTimestamp
from ..events.serialisation import event_from_dict, event_to_dict
from ..types import LifecycleEvent
from .base import (
    BaseLifecycleAdapter,
    LifecycleAdapterError,
    LifecycleProviderCategory,
    filter_events_window,
)

__all__ = ("JsonLifecycleAdapter",)


def _parse_json_events(payload: Any) -> tuple[LifecycleEvent, ...]:
    if isinstance(payload, Mapping):
        if "events" in payload and isinstance(payload["events"], list):
            raw_items = payload["events"]
        elif "event_id" in payload:
            raw_items = [payload]
        else:
            raw_items = []
            for val in payload.values():
                if isinstance(val, list):
                    raw_items.extend(val)
    elif isinstance(payload, list):
        raw_items = payload
    else:
        raise LifecycleAdapterError(
            f"Unsupported JSON lifecycle payload root type: {type(payload).__name__}"
        )

    events: list[LifecycleEvent] = []
    for item in raw_items:
        if not isinstance(item, Mapping):
            raise LifecycleAdapterError("Every JSON lifecycle event entry must be an object")
        try:
            events.append(event_from_dict(item))
        except Exception as exc:
            raise LifecycleAdapterError(f"Invalid lifecycle event JSON entry: {exc}") from exc
    return tuple(events)


class JsonLifecycleAdapter(BaseLifecycleAdapter):
    """External lifecycle event provider loading structured JSON or JSON-Lines feeds."""

    def __init__(
        self,
        events: Iterable[LifecycleEvent] = (),
        *,
        provider_id: str = "json.lifecycle",
        category: LifecycleProviderCategory | str = LifecycleProviderCategory.USER_CONFIGURATION,
    ) -> None:
        super().__init__(provider_id, category=category)
        grouped: dict[str, list[LifecycleEvent]] = {}
        for ev in events:
            if not isinstance(ev, LifecycleEvent):
                raise TypeError("events must contain LifecycleEvent instances")
            grouped.setdefault(str(ev.instrument_id), []).append(ev)
        self._by_instrument: dict[str, tuple[LifecycleEvent, ...]] = {
            k: tuple(v) for k, v in grouped.items()
        }

    @classmethod
    def from_json_text(
        cls,
        text: str,
        *,
        provider_id: str = "json.lifecycle",
        category: LifecycleProviderCategory | str = LifecycleProviderCategory.USER_CONFIGURATION,
    ) -> JsonLifecycleAdapter:
        """Load lifecycle events from a JSON string (array, ``{"events": [...]}``, or instrument map)."""
        try:
            payload = json.loads(text)
        except json.JSONDecodeError as exc:
            raise LifecycleAdapterError(f"Malformed lifecycle JSON: {exc}") from exc
        return cls(_parse_json_events(payload), provider_id=provider_id, category=category)

    @classmethod
    def from_json_lines(
        cls,
        text: str,
        *,
        provider_id: str = "jsonl.lifecycle",
        category: LifecycleProviderCategory | str = LifecycleProviderCategory.USER_CONFIGURATION,
    ) -> JsonLifecycleAdapter:
        """Load lifecycle events from newline-delimited JSON (JSONL)."""
        events: list[LifecycleEvent] = []
        for lineno, raw_line in enumerate(text.splitlines(), start=1):
            line = raw_line.strip()
            if not line:
                continue
            try:
                obj = json.loads(line)
                events.append(event_from_dict(obj))
            except Exception as exc:
                raise LifecycleAdapterError(
                    f"Invalid lifecycle JSONL at line {lineno}: {exc}"
                ) from exc
        return cls(events, provider_id=provider_id, category=category)

    @classmethod
    def from_file(
        cls,
        path: str | Path,
        *,
        provider_id: str | None = None,
        category: LifecycleProviderCategory | str = LifecycleProviderCategory.USER_CONFIGURATION,
    ) -> JsonLifecycleAdapter:
        """Load lifecycle events from a ``.json`` or ``.jsonl`` file."""
        file_path = Path(path)
        pid = provider_id or f"json:{file_path.name}"
        text = file_path.read_text(encoding="utf-8")
        if file_path.suffix.lower() in {".jsonl", ".ndjson"}:
            return cls.from_json_lines(text, provider_id=pid, category=category)
        return cls.from_json_text(text, provider_id=pid, category=category)

    def to_json_text(self, *, indent: int | None = 2) -> str:
        """Export all loaded lifecycle events as deterministic JSON."""
        all_events = [
            event_to_dict(ev)
            for inst_id in sorted(self._by_instrument)
            for ev in self._by_instrument[inst_id]
        ]
        return json.dumps({"events": all_events}, indent=indent, sort_keys=True)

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
