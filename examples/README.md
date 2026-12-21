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
