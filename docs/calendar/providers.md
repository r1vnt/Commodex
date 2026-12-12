# User-supplied calendar data

Commodex supplies calculation engines, schemas and validation. It does not require an official exchange database, MIC catalogue, commercial assessment feed or live connection to operate or qualify for an engineering release.

The existing `CalendarRegistry` accepts providers alongside directly registered definitions. Providers are structural implementations of `CalendarDataProvider`: an identity, version, `discover()` and `get_calendar(calendar_id, start=..., end=..., as_of=...)`. A holiday-only provider need only supply calendars. Products, contract cycles and session models retain their existing separate registry and adapter interfaces; a provider is not required to invent missing capabilities.

```python
from datetime import date
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from commodex.core.calendar import CalendarRegistry, JsonCalendarProvider

# Self-contained synthetic example. Replace this file with your own dataset.
with TemporaryDirectory() as folder:
    data = {"schema_version": "1.0", "calendar": {
        "id": "CUSTOM.DESK", "type": "business", "timezone": "UTC",
        "weekmask": "1111100", "valid_from": "2027-01-01",
        "valid_to": "2028-01-01"}}
    Path(folder, "calendar.json").write_text(json.dumps(data), encoding="utf-8")
    registry = CalendarRegistry()
    registry.register_provider(JsonCalendarProvider(folder))
    calendar = registry.resolve('CUSTOM.DESK', start=date(2027, 1, 1), end=date(2027, 2, 1))
    assert calendar.is_business_day(date(2027, 1, 4))
```

The directory must contain your own files using the existing strict Calendar configuration schema. JSON paths are captured once, sorted, size limited and validated atomically. Unknown schema versions, keys and duplicate definitions fail explicitly. The returned view preserves its definition/version hashes and public information cutoff. Requests crossing versions must be split rather than silently splicing definitions.

`InMemoryCalendarProvider` accepts existing Python calendar definitions. `CsvCalendarProvider` accepts a CSV with a single `configuration` column containing JSON in the same schema; standard CSV quoting preserves nested holiday/session data. It never guesses vendor column meanings. `export_provider` returns safe snapshot JSON that `JsonCalendarProvider` can reload. No pickle or arbitrary Python execution is involved.

Direct registry definitions take precedence over providers. Two providers advertising the same calendar raise a conflict. `CompositeCalendarProvider(..., precedence='first')` explicitly selects first-provider precedence, permitting user overrides without an implicit fallback. Provider errors propagate; failure is not reclassified as a closed day.

Register replacement versions with `replace_existing=True`; registry caches are invalidated on commit. Failed replacements roll back. Identical imports of pinned built-in providers are idempotent. Unregister using `unregister_provider(provider_id)`. Existing registry snapshots retain their registered providers. External provider responses are validated on every request and are not cached against mutable remote state. Custom providers must pin their own information set or expose a snapshot to ensure reproducible remote queries.

The software gate requires engines, providers, schemas, arbitrary conforming data tests, engineering quality and installation evidence. Zero officially or independently verified bundled schedules does not block that gate. Market-data checks apply only to data distributed or explicitly claimed: verification claims and redistribution permissions still require evidence. `--market-data` requests a separate data evidence evaluation; it never relaxes engineering or per-file 100% coverage requirements.
