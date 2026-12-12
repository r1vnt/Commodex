# Supported markets, products and tiers

The [coverage manifest](../../src/commodex/core/calendar/reference_data/manifests/coverage.json) is the authority for convention IDs, activities, source evidence and coverage. Discovery counts describe candidate identities, not supported listings. Coverage dates do not certify every intervening contract or activity; read each row's limitation.

| Current evidence or capability | Meaning |
| --- | --- |
| ICE Brent literal LTD/FND/LND cases | Source-checked dates for listed fixture contract months; does not certify the full holiday/session/expiry-clock workflow |
| `UK_POWER`, `EUROPEAN_POWER`, `US_POWER` | Synthetic timezone/load profiles; regional holidays and exchange rules need supplied data |
| `UK_GAS`, `EUROPEAN_GAS`, `US_GAS` | Synthetic gas-day boundaries; nomination, shipper and pipeline terms need separate references |
| Bundled Platts, Argus, ICIS and Fastmarkets series | Synthetic clocks and weekdays; official methodology and holiday verification pending |
| Exchange templates and operational domain modules | Parameterised architectural support requiring appropriately scoped rules and calendars |

The current manifest reports zero independently verified and zero officially verified schedules. Source-checked literal dates remain useful evidence within their stated scope.

## Expansion priorities

These tiers organise reference acquisition. They are not claims of verified product coverage.

| Tier | Intended priorities |
| --- | --- |
| 1 | Brent, WTI, ULSD, RBOB, gasoil, Henry Hub, TTF, NBP, JKM-linked contracts, selected European power, LME base metals, COMEX precious metals, corn/wheat/soybeans, soft commodities, EUA/UKA and selected freight |
| 2 | Additional Asian/Brazilian products, livestock, dairy, steel, certificates/fuel credits, tanker freight and chemicals |
| 3 | Uranium, critical minerals, forestry, seafood, water, wool, gemstones, regional auctions, procurement and specialised OTC operations |

Each production convention needs evidence for listing, holiday basis, sessions, prompt/expiry rules, delivery boundaries and settlement terms. A MIC identifies a market entity; it does not verify a commodity listing. Regional discovery packages do not imply that all discovered venues have supported active products.
