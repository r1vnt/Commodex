# Third-party software and source notices

Commodex uses third-party packages under their respective terms. This document does not replace upstream notices or grant rights to their material. Inspect the exact installed/distributed versions and retain required notices before distribution.

Runtime dependencies currently declared in [pyproject.toml](pyproject.toml) are Pint and, on Windows, tzdata. Optional groups include numerical, thermodynamic, dataframe/array, uncertainty, configuration and calendar-backend packages. Development tools have separate terms. Dependency ranges are not an exhaustive software bill of materials for a particular build.

The `tzdata` package supplies IANA timezone data where required; preserve its package/data notices when redistributing it. Optional calendar packages include `holidays`, `exchange-calendars`, `pandas-market-calendars` and `python-dateutil`; imports do not transfer source authority or market-data rights to Commodex.

Calendar discovery/reference material can identify ISO 10383 MIC records, exchange notices and schedules, and benchmark publishers. Their names identify sources and products; they do not imply sponsorship, endorsement or a grant to reproduce protected material. Consult each source's terms and the acquisition rights metadata. The Brent fixture's source-checked classification concerns its stated literal dates only.

Existing third-party fixture notices must remain with those fixtures, including [the NIST notice](tests/core/units/reference_data/standards/NIST-LICENSE.txt). Additional imported material requires its own source-specific notice and permission review. This file does not assert that all planned market sources have been acquired or cleared for redistribution.

See [software licence status](LICENSE_STATUS.md) and [data rights](DATA_LICENSE.md). A complete release-specific dependency/source notice inventory remains to be prepared before external distribution.
