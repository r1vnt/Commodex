# Persistence, provenance and timezone identity

Use `commodex.core.calendar.serialisation.dumps` and `loads` for supported records. These are bounded data-only codecs with a type allowlist and integrity checks. They do not execute Python or resolve arbitrary class names. Unknown names and malformed payloads fail. Hashes detect modification; they do not certify authority or grant rights.

Curve-facing inputs/results should retain reference timestamp, public cut-off, ingestion cut-off where supported, convention/rule version, calendar versions, source/amendment IDs, projection status and timezone-data identity. Preserve scoped contract and payment-leg IDs with events/cashflows.

A result loaded under different timezone data can differ. Keep persisted timezone identity and loader validation policy explicit. Avoid storing a local clock without its date/zone interpretation or replacing publication time with retrieval time.

The [quickstart](quickstart.md) round-trips a fixing-to-payment result and checks due date, both cut-offs and provenance. The [installed smoke](../../tests/calendar_installed_smoke.py) exercises the route in distribution tests. New domain records are integrating into the codec; round-trip each intended type rather than assuming arbitrary objects are supported.
