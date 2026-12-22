# Synthetic spot transactions

Run all 19 examples from the repository root with the project environment activated.

```powershell
$env:PYTHONPATH = "src"
python examples/spot.py
```

Each example returns a resolved instrument. To inspect an individual case from Python at the repository root, use the same import path.

```python
from examples.spot import EXAMPLES

lng = EXAMPLES["provisional_lng"]()
print(lng.payments[0].obligation.invoice_id)
print([flow.amount.value for flow in lng.cashflows])
print(lng.reconciliation.is_complete)
```

The printed amounts are contractual cashflows. A fully resolved contract has enough information to determine the requested outcomes. Only examples with supplied performance and payment evidence report confirmed settlement.

## Assumptions worth checking

- The LNG contract measures physical performance at loading and bills discharged energy. A USD 100 provisional invoice and USD 47 adjustment bring consideration to USD 147.
- The UK gas example uses the last three hours of a gas day. The power examples integrate 10 MW over 92 quarter-hours on 28 March 2027. A negative price reverses the payer.
- The concentrate assessment includes treatment and refining charges. Wheat uses a contractual 60 lb bushel, a dry weight basis and a grade A premium.
- Allowances and offsets use tonnes of CO₂ equivalent with distinct registry entitlement types. The example buyer accepts offset vintages 2025 and 2026. Transfers do not imply retirement.
- The partial delivery leaves payment and delivery balances open. The rejected delivery records a replacement reference and blocks payment until acceptance.

All figures and eligibility rules are synthetic. The examples use local records and make no external requests. The independent expected outcomes are in [the integration tests](../tests/instruments/spot/test_synthetic_examples.py).

## Importing offline spot records

Install the `schemas` extra for the external record adapters. The [sample documents](../src/commodex/instruments/spot/reference_data/examples/) use decimal strings, explicit offsets on timestamps and synthetic source labels. The following example settles the price on the recorded payable quantity.

```python
from datetime import UTC, datetime
from importlib.resources import files

from commodex.instruments.spot import PayableQuantityRule, SpotContext
from commodex.instruments.spot.adapters import SpotRecordProvider, load_record

energy = files("commodex.instruments.spot").joinpath("reference_data", "examples", "energy")
contract = load_record(energy.joinpath("spot_contract.json").read_bytes()).value
measurement = load_record(energy.joinpath("measurement_record.json").read_bytes())
context = SpotContext(
    as_of=datetime(2027, 1, 10, 14, tzinfo=UTC),
    measurement_provider=SpotRecordProvider([measurement]),
)
rule = PayableQuantityRule(source_stage="payable", unit="bbl", rule_reference="GAUGE")
result = contract.resolve(context, payable_rule=rule, strict=True)
print(result.cashflows[0].amount.value)  # USD 74,887.50
```

Use `adapt_record(mapping)` for parsed dictionaries and `get_schema(record_type)` for standalone JSON Schemas. Keep the returned record for source attribution. The provider filters evidence by event, publication and recording times. Delivery and inspection evidence still require explicit lifecycle recording.

Version 1 covers fixed unit prices, dated physical and service contracts, bilateral, exchange and broker executions, and single-allocation uniform-price auction results. Use Spot's native serialisation for the full internal model.
