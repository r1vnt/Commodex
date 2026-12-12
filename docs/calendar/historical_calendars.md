# Historical applicability and information cut-offs

| Input | Question answered |
| --- | --- |
| Applicability date/basis | Which rule governs this contract month, session, assessment or delivery date? |
| `reference_timestamp` | Where is a relative tenor such as `M1` anchored? |
| `as_of` | What had been published by this instant? |
| `recorded_as_of` | What had this system ingested by this replay instant? |

`ReferenceLedger.lookup()` uses the record's declared `version_basis`. Supply the corresponding date under `applicability`; do not select a rule using the expiry or payment date it is about to calculate. Contract-month applicability uses the first day of the named month.

Default ledger public-knowledge queries can see a notice published in March but ingested in June when replaying public information in April. `knowledge='system'` bounds ingestion at `as_of`; explicit `recorded_as_of` supplies a separate replay cut-off. Other APIs have their own documented replay defaults, so pass both timestamps when reproducibility requires both.

Unknown publication times remain unknown. Date-only publications retain their precision and source timezone; the ledger conservatively makes them available after that local publication date ends. Explicit inclusion of unknown-publication data is a caller policy, not proof of past availability.

Append amendments with targets, priority and explicit supersession. New retrieval time alone cannot replace a rule. Equal-precedence conflicts raise. Withdrawal must not resurrect superseded data. Projection permission and source-verification policy are separate checks.

Bind historical calendars before eligibility calculations and retain version/amendment reports. A static weekmask can express a synthetic assumption but cannot demonstrate a real holiday's historical availability.
