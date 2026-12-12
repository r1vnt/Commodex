# Reference verification and discrepancy review

Verification concerns a particular source, activity, date scope and method. Parsing a valid record, finding a source URL or passing an internal calculation is not independent validation of a market convention.

The code distinguishes synthetic/unverified data, source-checked comparisons, degraded states (`conflicting`, `stale`, `unsupported`, `superseded`), and stronger verified states (`independently_verified`, `official_reference_verified`, `officially_verified`). `VerificationStatus` and `ReferenceRecord` support these explicit status tiers, and `CalendarVerificationPolicy` provides four enforcement modes (`strict`, `permissive`, `research`, `synthetic`). Use `policies.evaluate_verification_policy()` instead of inventing ad-hoc verification flags.

The [offline verification tool](../../scripts/calendar/verify_reference_data.py) compares declared expected fields, records source/input hashes, reviewer and review time, and reports discrepancies. A successful source-linked comparison can be `source_checked`; that report does not automatically upgrade the underlying ledger records or certify official authority.

For a production convention, retain independently obtained expected values and explain the contractual rule, calendar basis, effective version, publication precision and applicable products. Compare full workflows where needed: source-checked expiry dates alone cannot verify holiday eligibility, delivery hours, prompt roll or payment.

Conflicting evidence must remain visible. Equal-priority incompatible ledger patches fail; a newer retrieval does not resolve authority. Amendments require explicit targets and supersession where intended. A notice review authorises ingestion and leaves source verification unchanged; its immutable audit survives ledger persistence.

Projection status, source verification and redistribution permission are independent. A confirmed synthetic fixture does not become an official schedule, and an authoritative document is not necessarily redistributable. Current scope remains in the [support manifest](../../src/commodex/core/calendar/reference_data/manifests/coverage.json). Follow the [acquisition workflow](reference_data.md) and [data-rights notice](../../DATA_LICENSE.md) before shipping imported material.
