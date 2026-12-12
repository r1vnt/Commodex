# Offline acquisition, provenance and verification

The runtime uses local versioned data. Tools under `scripts/calendar` capture documents obtained separately; they do not fetch websites. A source-specific script name does not mean it understands every document format from that organisation.

## Capture original bytes

For a locally obtained document:

```sh
python scripts/calendar/import_exchange_notices.py local-notice.pdf --source-url https://example.invalid/notice --retrieved-at 2027-01-03T12:00:00Z --output-root artifacts/calendar-reference
```

Replace the sample path, URL and time with actual evidence. Optional `--published-at` accepts a date or an offset-aware instant. Omit it when unknown; do not invent midnight. `--redistribution-status` defaults to `unknown`; select `permitted` only with documented permission.

Capture stores original bytes by SHA-256 and separate metadata under the output root. It retains publication precision, retrieval time and `unverified` status. MIC, CME, ICE, LME, SGX, SHFE, B3, benchmark and notice wrappers share this capture mechanism. They are not automatic official schedule parsers.

## Normalise and compare

Prepare a reviewed, supported `ReferenceRecord` JSON document before normalising:

```sh
python scripts/calendar/normalise_reference_data.py local-records.json --output artifacts/calendar-reference/normalised.json
python scripts/calendar/validate_reference_data.py
python scripts/calendar/verify_reference_data.py local-records.json independent-cases.json --reviewer REVIEWER --reviewed-at 2027-01-04T12:00:00Z
```

Normalisation validates the data-only schema and serialises a ledger. It does not translate PDF prose. The validation wrapper checks packaged schemas and integrity. Verification requires nonempty, unique cases with explicit expected fields and emits hashes/discrepancies. A matching fixture marked `independent_expected_values: true` with an HTTPS source URL can emit a `source_checked` report; it does not establish official verification or distribution permission.

The MIC wrapper additionally accepts `--normalised-output PATH` for a locally obtained ISO RA CSV. It validates the supplied column schema and retains publication precision in the output provenance. Date-only publication remains unknown at the instant level.

Generate coverage counts and the product support matrix directly from packaged evidence:

```sh
python scripts/calendar/generate_coverage_report.py --output artifacts/calendar-reference/coverage.json
```

The report separates source-checked date cases, registered product definitions and verified schedules. Discovery candidates do not count as verified market coverage.

`tests/core/calendar/test_first_curve_source_cases.py` is the executable selected-case example for ICE Brent. It checks January 2027 sessions, the New Year closure, Sunday-to-Monday trade-date attribution, a modified settlement window and a lifecycle cutoff driving the listed M1 roll. Literal expectations come from the [ICE schedule](https://www.ice.com/publicdocs/Trading_Schedule.pdf), [expiry times](https://www.ice.com/publicdocs/futures/ICE_Futures_Contract_Expiry_Times.pdf) and [product specification](https://www.ice.com/products/219/Brent-Crude-Oil-Futures). The source publication instants remain unknown; the example labels its availability assumption as synthetic. These selected cases do not certify a complete venue calendar.

Keep raw capture, normalised records, comparison reports and released snapshots separate. Preserve source ID/URL/document/section, byte hash, publication precision, retrieval/ingestion time, applicability, targets, reviewer, method and known rights. Append new evidence rather than silently rewriting historical snapshots.

Package records only after distribution permission and required manifest/schema/checksum entries have been reviewed. Source-checked literal lifecycle cases cover named dates only. Additional markets and activities need their own evidence. See [data rights](../../DATA_LICENSE.md).
