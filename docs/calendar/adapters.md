# Notices and optional calendar backends

## Structured exchange notices

`adapters.exchange_notices.ExchangeNoticeAdapter.parse(source_bytes, retrieved_at=...)` accepts bounded UTF-8 JSON with a versioned envelope and supported `ReferenceRecord` amendments. It hashes exact input bytes. It does not scrape, evaluate Python, import payload objects or infer calendar rules from prose.

Supported structured types include holiday, early/late/emergency/session, expiry, delivery, prompt, settlement, regulatory, launch and delisting amendments. Each requires its category, applicability basis, targets and field allowlist. Representing a patch does not imply every downstream interpreter supports every notice type.

Parsed notices remain unverified. Call `notice.review(reviewer, reviewed_at=...)` before `notice.apply(ledger)`. Review authorises ingestion, not official certification. Application returns a new ledger and records ingestion at review time. The notice retains retrieval time separately and preserves publication metadata. Duplicate immutable IDs fail. Incompatible equal-priority amendments remain conflicts.

Each applied `ReferenceRecord` also retains immutable `notice_audit` evidence: notice identity/type, source-byte SHA-256, retrieval time, reviewer and review time. The notice-envelope URL and original record-source URL are stored separately, including when they differ or remain unknown. This evidence participates in record integrity hashes and survives ledger JSON persistence without keeping the notice object alongside it. Publication, retrieval, review and ledger ingestion remain distinct fields.

The [notice tests](../../tests/core/calendar/test_benchmark_notices.py) contain the supported envelope and target examples. General PDFs and free text require separate [capture and normalisation](reference_data.md).

## Optional libraries

Install `.[calendars]` for `holidays`, `exchange-calendars` and `pandas-market-calendars` integrations. The extra also declares `python-dateutil` and Windows timezone data. Bundled engines work without those backend packages.

Use the imports exposed by `commodex.core.calendar.adapters`: `import_holidays_calendar`, `import_exchange_calendar`, `import_pmc_calendar` and `cross_check_calendars`. Imports supply interoperability inputs and comparisons. Backend hours do not automatically verify a product, clearing calendar, expiry or prompt substitution.

Record backend version, source identity, range, timezone and discrepancy evidence. Missing dependencies, unsupported venues/ranges and malformed responses should fail clearly. Compare holiday, session and timezone disagreements before accepting imported data. A complete version/platform compatibility matrix remains evidence to collect; dependency ranges do not certify every combination.
