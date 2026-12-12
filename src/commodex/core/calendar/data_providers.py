"""Offline provider adapters over the existing calendar registry/configuration schema.

Providers supply immutable definitions, not market authority. Register a new
version/replacement explicitly after external data changes. Nothing fetches URLs.
"""

from __future__ import annotations

import csv
import io
import json
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date, datetime
from itertools import islice
from pathlib import Path
from typing import Protocol, runtime_checkable

from .cycles.base import ContractCycle
from .exceptions import (
    CalendarCoverageError,
    DuplicateCalendarError,
    UnknownCalendarError,
)
from .exchanges.types import ProductDefinition
from .registry import CalendarRegistry, RegisteredCalendar
from .types import TradingSession, UTCTimestamp


@runtime_checkable
class CalendarDataProvider(Protocol):
    @property
    def provider_id(self) -> str: ...

    @property
    def version(self) -> str: ...

    def discover(self) -> tuple[str, ...]: ...

    def get_calendar(
        self,
        calendar_id: str,
        *,
        start: date,
        end: date,
        as_of: datetime | UTCTimestamp | None = None,
    ) -> object: ...


@runtime_checkable
class ProductDataProvider(Protocol):
    """Optional product-definition capability using the existing market model."""

    def get_product(
        self, product_id: str, *, as_of: datetime | UTCTimestamp | None = None
    ) -> ProductDefinition: ...


@runtime_checkable
class SessionDataProvider(Protocol):
    """Optional supplied session capability, separate from session generation."""

    def get_sessions(
        self,
        calendar_id: str,
        *,
        start: date,
        end: date,
        as_of: datetime | UTCTimestamp | None = None,
    ) -> tuple[TradingSession, ...]: ...


@runtime_checkable
class ContractCycleDataProvider(Protocol):
    def get_contract_cycle(
        self, product_id: str, *, as_of: datetime | UTCTimestamp | None = None
    ) -> ContractCycle: ...


class InMemoryCalendarProvider:
    """Pinned Python definitions, validated atomically before becoming visible."""

    def __init__(
        self,
        calendars: Iterable[object] = (),
        *,
        provider_id: str = "MEMORY",
        version: str = "1",
    ) -> None:
        if (
            not isinstance(provider_id, str)
            or not provider_id.strip()
            or not isinstance(version, str)
            or not version.strip()
        ):
            raise ValueError("Providers require nonempty identity and version strings.")
        registry = CalendarRegistry()
        for calendar in calendars:
            registry.register_calendar(calendar)
        self._registry = registry.freeze()
        self._provider_id, self._version = provider_id, version

    @property
    def provider_id(self) -> str:
        return self._provider_id

    @property
    def version(self) -> str:
        return self._version

    def discover(self) -> tuple[str, ...]:
        return self._registry.list_calendars()

    def get_calendar(
        self,
        calendar_id: str,
        *,
        start: date,
        end: date,
        as_of: datetime | UTCTimestamp | None = None,
    ) -> RegisteredCalendar:
        if type(start) is not date or type(end) is not date or start >= end:
            raise ValueError(
                "Provider coverage must be a nonempty half-open date range."
            )
        selected = self._registry.get_calendar(calendar_id, on_date=start, as_of=as_of)
        # Resolve the final included date as well; never silently extend coverage
        # or splice versions whose effective definitions differ mid-request.
        from datetime import timedelta

        last = self._registry.get_calendar(
            calendar_id, on_date=end - timedelta(days=1), as_of=as_of
        )
        if last.version != selected.version:
            raise CalendarCoverageError(
                "Requested provider range crosses calendar versions; split the request."
            )
        return selected

    def snapshot(self) -> InMemoryCalendarProvider:
        return self

    def fingerprint(self) -> str:
        return self._registry.registry_hash()


class JsonCalendarProvider(InMemoryCalendarProvider):
    """Strict configuration JSON file/directory or safe exported snapshot JSON.

    Directory files are sorted and loaded once. File names do not become IDs.
    Unknown fields/versions and duplicates are rejected by the existing schemas.
    """

    def __init__(
        self, path: str | Path, *, provider_id: str = "JSON", version: str = "1"
    ) -> None:
        from .config import compile_configuration
        from .serialisation import loads

        path = Path(path)
        paths = sorted(islice(path.glob("*.json"), 1001)) if path.is_dir() else [path]
        if len(paths) > 1000:
            raise ValueError("Calendar provider exceeds its file count bound.")
        calendars = []
        total = 0
        for source in paths:
            with source.open("rb") as stream:
                raw = stream.read(16_777_217 - total)
            total += len(raw)
            if total > 16_777_216 or len(paths) > 1000:
                raise ValueError("Calendar provider exceeds its file/resource bounds.")
            # Safe snapshot decoder verifies integrity and its code-owned allowlist.
            document = json.loads(raw)
            if isinstance(document, dict) and set(document) == {
                "schema_version",
                "context",
                "value",
                "content_hash",
            }:
                snapshot = loads(raw.decode("utf-8"))
                if not isinstance(snapshot, tuple):
                    raise TypeError(
                        "Provider snapshots contain a tuple of definitions."
                    )
                calendars.extend(snapshot)
            else:
                calendars.extend(compile_configuration(raw))
        super().__init__(calendars, provider_id=provider_id, version=version)


class CsvCalendarProvider(InMemoryCalendarProvider):
    """CSV rows contain a single `configuration` JSON column, preserving the
    complete shared schema (including holidays, sessions, policies and sources).
    CSV never evaluates Python expressions or guesses vendor field meanings.
    """

    def __init__(
        self, path: str | Path, *, provider_id: str = "CSV", version: str = "1"
    ) -> None:
        from .config import compile_configuration

        with Path(path).open("rb") as stream:
            raw = stream.read(16_777_217)
        if len(raw) > 16_777_216:
            raise ValueError("CSV provider exceeds the resource bound.")
        reader = csv.DictReader(io.StringIO(raw.decode("utf-8-sig")))
        if reader.fieldnames != ["configuration"]:
            raise ValueError(
                "CSV provider requires exactly the configuration JSON column."
            )
        calendars = []
        for index, row in enumerate(reader):
            if (
                index >= 10000
                or set(row) != {"configuration"}
                or not row["configuration"]
            ):
                raise ValueError("Malformed or oversized calendar CSV.")
            calendars.extend(compile_configuration(row["configuration"]))
        super().__init__(calendars, provider_id=provider_id, version=version)


@dataclass(frozen=True, slots=True, init=False)
class CompositeCalendarProvider:
    """Combine provider capabilities; competing identities fail by default.

    `precedence='first'` is an explicit first-provider override policy. An
    unavailable selected provider propagates its error, without silent fallback.
    """

    providers: tuple[CalendarDataProvider, ...]
    provider_id: str
    version: str
    precedence: str

    def __init__(
        self,
        providers: Iterable[CalendarDataProvider],
        *,
        provider_id: str = "COMPOSITE",
        version: str = "1",
        precedence: str = "raise",
    ) -> None:
        if precedence not in ("raise", "first"):
            raise ValueError("Provider precedence must be raise or first.")
        selected = tuple(
            p.snapshot() if hasattr(p, "snapshot") else p for p in providers
        )
        object.__setattr__(self, "providers", selected)
        object.__setattr__(self, "provider_id", provider_id)
        object.__setattr__(self, "version", version)
        object.__setattr__(self, "precedence", precedence)

    def snapshot(self) -> CompositeCalendarProvider:
        return self

    def discover(self) -> tuple[str, ...]:
        return tuple(
            sorted(
                {
                    identity
                    for provider in self.providers
                    for identity in provider.discover()
                }
            )
        )

    def get_calendar(
        self,
        calendar_id: str,
        *,
        start: date,
        end: date,
        as_of: datetime | UTCTimestamp | None = None,
    ) -> object:
        matches = [p for p in self.providers if calendar_id in p.discover()]
        if not matches:
            raise UnknownCalendarError("No provider supplies " + calendar_id)
        if len(matches) > 1 and self.precedence == "raise":
            raise DuplicateCalendarError("Conflicting providers supply " + calendar_id)
        return matches[0].get_calendar(calendar_id, start=start, end=end, as_of=as_of)


def export_provider(
    provider: CalendarDataProvider,
    *,
    start: date,
    end: date,
    as_of: datetime | UTCTimestamp | None = None,
) -> str:
    """Export a reproducible data-only snapshot, independent of its origin."""
    from .serialisation import dumps

    definitions = []
    for identity in provider.discover():
        selected = provider.get_calendar(identity, start=start, end=end, as_of=as_of)
        definitions.append(
            selected.definition
            if isinstance(selected, RegisteredCalendar)
            else selected
        )
    return dumps(tuple(definitions))


__all__ = [
    "CalendarDataProvider",
    "CompositeCalendarProvider",
    "ContractCycleDataProvider",
    "CsvCalendarProvider",
    "InMemoryCalendarProvider",
    "JsonCalendarProvider",
    "ProductDataProvider",
    "SessionDataProvider",
    "export_provider",
]
