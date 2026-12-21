"""Nineteen synthetic spot transactions. Run with Python and Commodex on the import path.

All awards, measurements, agreements, fixings and confirmations are fictional.
Each example returns a ResolvedSpotInstrument for further inspection.
"""
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from decimal import Decimal as D

from commodex.core.calendar.periods.types import PricingPeriodContext
from commodex.core.calendar.physical.gas_days import gas_day, uk_gas_convention
from commodex.core.calendar.physical.power_delivery import gb_settlement_convention
from commodex.core.calendar.types import TimeInterval, UTCTimestamp
from commodex.core.conventions.settlement.types import CashObligation
from commodex.core.units import Q_
from commodex.core.units.currencies import FXFixing
from commodex.instruments.cashflows.settlement import SettlementPaymentEvent
from commodex.instruments.observables.entitlements import EntitlementTransferObservation
from commodex.instruments.observables.types import ObservableReference, Observation, ObservationKey, ObservationValue
from commodex.instruments.spot import (
    CommodityReference, GradeReference, LocationReference, PartyReference, PriceFixing, QuantityTerms,
    SpecificationReference, SpotContext, SpotContract, SpotConventions, SpotDates, SpotDeliveryTerms, SpotInstrument,
    SpotProduct, SpotSettlementTerms, agriculture, delivery, energy, environmental, industrial, markets,
    metals, settlement, validate_spot,
)
from commodex.instruments.spot.contracts import (
    BilateralTerms, CertificateTransfer, WarehouseReceiptTransfer, fixed_price, provisional_price,
)
from commodex.instruments.spot.pricing import indexed_price
from commodex.instruments.spot.quantities import record_quantity
from commodex.instruments.spot.references import InstrumentReference

TRADE = datetime(2027, 3, 27, 12, tzinfo=UTC)
DAY = TRADE.date()
HANDOVER = TRADE + timedelta(days=1)
DUE = TRADE + timedelta(days=5)
BUYER = PartyReference(party_id="BUYER")
SELLER = PartyReference(party_id="SELLER")
PARTIES = BilateralTerms(buyer=BUYER, seller=SELLER)
POINT = LocationReference(location_id="SITE")
KNOWN = UTCTimestamp(TRADE)
CALENDAR = PricingPeriodContext(KNOWN, KNOWN, strict=False)
PUBLICATION = dict(published_at=KNOWN, recorded_at=KNOWN, effective_from=DAY)


def purchase(name, quantity, unit, price, mechanism="cargo", *, pricing=None, currency="USD",
             window=None, transfer=None, grade=None):
    """Use explicit delivery dates and independent payment dates throughout."""
    kind, method = "physical", "physical_delivery"
    if isinstance(transfer, CertificateTransfer):
        kind, method = "certificate", "registry_transfer"
    elif isinstance(transfer, WarehouseReceiptTransfer):
        kind, method = "warehouse_receipt", "warehouse_transfer"
    start, end = window or (HANDOVER.date(), HANDOVER.date())
    dates = SpotDates(trade_date=DAY, delivery_commencement=start, delivery_completion=end,
                      title_transfer_date=start if kind == "warehouse_receipt" else None,
                      payment_due_date=DUE.date())
    terms = SpotDeliveryTerms() if transfer else SpotDeliveryTerms(
        delivery_mechanism=mechanism, location_reference=POINT, grade_reference=grade)
    instrument = SpotInstrument(
        instrument_id=name, contract_id=f"C-{name}", trade_date=DAY, dates=dates, contract_type=kind,
        specification=SpecificationReference(specification_id=f"DEMO.{name}", version="1"),
        commodity=CommodityReference(commodity_id=name), delivery_terms=terms,
        quantity_terms=QuantityTerms(quantity=quantity, unit=unit, basis="fixed"),
        pricing_terms=pricing or fixed_price(price, currency="USD", quotation_unit=f"USD/{unit}"),
        settlement_terms=SpotSettlementTerms(settlement_method=method, settlement_currency=currency),
        payment_method="delivery", conventions=SpotConventions(delivery_timing="custom"),
    )
    return SpotContract(instrument=instrument, parties=PARTIES, transfer=transfer)


def resolve(contract, at=TRADE, **inputs):
    return contract.resolve(SpotContext(as_of=at), strict=True, **inputs)


def receipt(flow, amount=None):
    return SettlementPaymentEvent(
        event_id="BANK-CONFIRMATION", payment_id="REMITTANCE", event_timestamp=DUE,
        kind="partial_payment" if amount is not None else "payment_confirmed",
        amount=flow.amount.value if amount is None else amount, currency=flow.currency,
        payer=flow.payer, receiver=flow.receiver, source_system="DEMO", target_cashflow_id=flow.cashflow_id,
    )


def inspect(delivered, delivery_id, *, reject=False):
    evidence = delivery.InspectionEvidence(inspection=delivery.InspectionRecord(
        inspection_id="LAB", instrument_id=delivered.contract.instrument.instrument_id,
        inspector_id="SURVEYOR", inspected_at=HANDOVER, location="SITE", passed=not reject,
        delivery_id=delivery_id))
    decision = delivery.AcceptanceDecision(
        outcome="reject" if reject else "accept", criteria_reference="SPEC",
        reason="off grade" if reject else "conforming")
    return delivered.inspect(evidence, source_id="LAB").decide_acceptance(
        evidence, decision, decided_at=HANDOVER, party_id="BUYER", source_id="BUYER")


def physical_delivery(quantity=1000, *, reject=False):
    cargo = purchase("CRUDE", 1000, "bbl", 75)
    condition = "acceptance" if reject else "against_delivery"
    plan = resolve(cargo, conditions=settlement.SettlementConditions(condition=condition))
    delivered = plan.settlement.record_delivery(delivery_id="D", quantity=quantity,
                                                delivered_at=HANDOVER, source_id="PORT")
    flow = plan.cashflows[0]
    if quantity < 1000:
        return resolve(cargo, DUE, settlement=delivered, payment_events=[receipt(flow, 30000)])
    reviewed = inspect(delivered, "D", reject=reject)
    if reject:
        remedy = delivery.DeliveryRemedy(
            rule_id="REPLACE", failure="failed_inspection", obligation_id=reviewed.delivery.state.obligation_id,
            action="replacement", replacement_obligation_id="NEW-CARGO")
        failed = reviewed.record_failure(failure=remedy.failure, event_id="FAIL", occurred_at=HANDOVER,
                                         evidence_reference="LAB", remedy=remedy)
        return resolve(cargo, HANDOVER, settlement=failed, reconcile=True)
    return resolve(cargo, DUE, settlement=reviewed, payment_events=[receipt(flow)])


def benchmark_cargo():
    fixing = PriceFixing(name="index", reference=ObservableReference(observable_id="DEMO.OIL"),
                         key=ObservationKey(observation_date=DAY))
    terms = indexed_price(fixing, differential=D("1.20"), currency="USD", quotation_unit="USD/bbl")
    cargo = purchase("INDEXED_CRUDE", 100000, "bbl", None, pricing=terms)
    return resolve_assessment(cargo, fixing, D("75"), "USD/bbl")


def resolve_assessment(cargo, fixing, amount, unit, **inputs):
    assessment = Observation(
        observation_id="FINAL", observable_reference=fixing.reference, observation_key=fixing.key,
        value=ObservationValue(value_type="decimal", value=amount, currency="USD", unit=unit),
        status="final", published_at=HANDOVER)
    return resolve(cargo, HANDOVER, pricing_inputs={"observations": (assessment,)}, **inputs)


def measurement(amount, stage, method="weighbridge"):
    return record_quantity(amount, "kg", stage=stage, record_id=stage, source="SURVEYOR",
                           observed_at=HANDOVER, method=method, basis="gross")


def lng_cargo():
    quote = dict(currency="USD", quotation_unit="USD/MJ")
    terms = provisional_price("0.02", final_terms=fixed_price("0.03", **quote))
    cargo = energy.LNGSpot(contract=purchase("LNG", 5000, "MJ", None, pricing=terms),
                           cargo=energy.CargoTerms(cargo_id="TANKER", destination=POINT))
    records = energy.CargoMeasurements(cargo_id="TANKER", loaded=measurement(100, "loaded", "bill_of_lading"),
                                       discharged=measurement(98, "discharged", "discharge_measurement"))
    heat = energy.HeatingValue(measurement_reference="LAB", value=50, energy_unit="MJ",
                                per_unit="kg", basis="gcv_hhv")
    payable = cargo.payable_energy(records, stage="discharged", heating_value=heat, target_unit="MJ")
    first = resolve(cargo.contract, provisional=True)
    issued = settlement.issue_invoices(first.settlement, [settlement.InvoiceRequirement(
        invoice_id="PROVISIONAL", invoice_date=DAY, cashflow_ids=(first.cashflows[0].cashflow_id,))])
    # Performance at loading, payment on discharged energy.
    loaded = cargo.payable_energy(records, stage="loaded", heating_value=heat, target_unit="MJ")
    delivered = issued.record_delivery(delivery_id="TANKER", quantity=loaded.value,
                                       delivered_at=HANDOVER, source_id="TERMINAL")
    inputs = dict(quantity_records=[records.loaded, records.discharged, payable])
    final = resolve(cargo.contract, HANDOVER, settlement=inspect(delivered, "TANKER"), **inputs)
    confirmations = [replace(receipt(flow), event_id=f"E{i}", payment_id=f"P{i}")
                     for i, flow in enumerate(final.cashflows)]
    return resolve(cargo.contract, DUE, settlement=final.settlement, payment_events=confirmations, **inputs)


def energy_contract(name, mechanism, price):
    terms = fixed_price(price, currency="USD", quotation_unit="USD/MWh")
    return purchase(name, 10, "MW", None, mechanism, pricing=terms)


def scheduled_contract(profile, total, start, end):
    instrument = profile.contract.instrument
    dates = replace(instrument.dates, delivery_commencement=start.value, delivery_completion=end.value)
    quantity = QuantityTerms(quantity=total.magnitude, unit="MWh", basis="fixed")
    return replace(profile.contract, instrument=replace(instrument, dates=dates, quantity_terms=quantity))


def within_day_gas():
    gas = energy.NaturalGasSpot(contract=energy_contract("GAS", "pipeline", 20),
                                product="within_day", convention=uk_gas_convention(**PUBLICATION), hub=POINT)
    period = gas_day(DAY, gas.convention, context=CALENDAR)
    window = TimeInterval(period.end.value - timedelta(hours=3), period.end)
    rate = Q_(gas.contract.quantity, "MW")
    total = gas.scheduled_quantity(DAY, window=window, rate=rate, context=CALENDAR, target_unit="MWh")
    return resolve(scheduled_contract(gas, total, window.start, window.end), window.start.value)


def power(price=50):
    profile = energy.ElectricitySpot.from_calendar(
        contract=energy_contract("POWER", "grid", price), market="day_ahead", pricing_point=POINT,
        location_type="zone", tenor="2027-03-28", convention=gb_settlement_convention(**PUBLICATION),
        context=CALENDAR, resolution=timedelta(minutes=15))
    slots = profile.schedule.intervals
    total = profile.scheduled_energy(Q_(profile.contract.quantity, "MW"))
    return resolve(scheduled_contract(profile, total, slots[0].interval.start, slots[-1].interval.end))

def copper():
    transfer = WarehouseReceiptTransfer(warehouse=POINT, receipt_id="WARRANT", title_reference="TITLE")
    contract = purchase("COPPER", 25, "tonne", 8000, transfer=transfer)
    commercial = delivery.CommercialDeliveryTerms(
        deliverer=SELLER, recipient=BUYER,
        title=delivery.TitleTransferConvention(trigger="warrant_transfer", transfer_point="SITE"))
    plan = resolve(contract, delivery_options={"terms": commercial})
    recorded = plan.settlement.record_delivery(delivery_id="D", quantity=25,
                                               delivered_at=HANDOVER, source_id="WAREHOUSE")
    titled = settlement.record_warehouse_title(recorded, title_reference="TITLE", trigger="warrant_transfer",
                                                transferred_at=HANDOVER, source_id="WAREHOUSE")
    return resolve(contract, DUE, settlement=titled, payment_events=[receipt(plan.cashflows[0])])


def gold():
    bar = metals.BullionBar(
        bar_id="AU-01", gross_weight=metals.MetalMass(100, "troy_ounce"),
        assay=metals.BullionAssay(name="ASSAY", primary_metal="Au", fineness=.995))
    gold = metals.PreciousMetalSpot(
        contract=purchase("GOLD", 100, "troy_ounce", 2000, "allocated_bullion"),
        metal="Au", account_type="allocated", bars=[bar])
    fine = gold.fine_weight()
    payable = record_quantity(fine.magnitude, "troy_ounce", stage="payable", source=bar.bar_id,
                              record_id="ASSAY", observed_at=HANDOVER, method="assay", basis="net")
    return resolve(gold.contract, HANDOVER, quantity_records=[payable])


def concentrate():
    # The parties agree a net USD price per wet tonne from the final assay.
    wet = D(100)
    fixing = PriceFixing(name="net", reference=ObservableReference(observable_id="DEMO.NET"),
                         key=ObservationKey(observation_date=HANDOVER.date()))
    terms = indexed_price(fixing, currency="USD", quotation_unit="USD/tonne")
    cargo = metals.ConcentrateSpot(
        contract=purchase("CONCENTRATE", wet, "tonne", None, pricing=terms), lot_id="LOT",
        treatment_charge_per_dry_tonne=10, components=[
            metals.PayableComponent(component="Cu", payable_fraction=".96", refining_charge_per_payable_tonne=50)])
    assay = metals.ConcentrateAssay(assay_id="ASSAY", lot_id="LOT", stage="final", moisture_fraction=".10",
                                     composition=metals.ElementComposition({"Cu": D(".25")}))
    invoice = cargo.settle(assay, wet_tonnes=wet, prices={"Cu": Q_(D(8000), "USD/tonne")})
    return resolve_assessment(cargo.contract, fixing, invoice.settlement.net_value.magnitude / wet, "USD/tonne")


def wheat():
    # The agreed grade earns a USD 1 premium over a USD 5 base per dry bushel.
    grade = GradeReference(grade_id="A")
    fixing = PriceFixing(name="grain", reference=ObservableReference(observable_id="DEMO.GRAIN"),
                         key=ObservationKey(observation_date=HANDOVER.date()))
    pricing = indexed_price(fixing, currency="USD", quotation_unit="USD/lb")
    grain = agriculture.GrainSpot(
        contract=purchase("WHEAT", 600, "lb", None, "truck", grade=grade, pricing=pricing),
        grain="wheat", grades=[grade], assay=agriculture.GrainAssay(name="LAB", grain="wheat", bushel_weight_lb=60),
        terms=agriculture.AgriculturalTerms(limits={"protein_pct": agriculture.QualityThreshold(min_value=11)}),
        quality=agriculture.WheatQualitySpec(moisture_pct=D(14), protein_pct=D(12)))
    if grain.inspect_lot().status != "compliant":
        raise ValueError("Grade requires confirmed protein content")
    gross = record_quantity(600, "lb", stage="delivered", record_id="W", source="SCALE",
                            observed_at=HANDOVER, method="weighbridge", basis="gross")
    dry = grain.adjusted_weight(gross, base_moisture_pct=0, allow_moisture_gain=False, target_unit="lb")
    bushels = grain.bushels(Q_(dry.value, "lb"))
    premium = {"A": D(1)}[grade.grade_id]
    price = bushels * (5 + premium) / dry.value
    return resolve_assessment(grain.contract, fixing, price, "USD/lb", quantity_records=[dry])


def milk():
    quality = agriculture.MilkQualitySpec(butterfat_pct=4, protein_pct=3, lactose_pct=5, density_kg_per_m3=1030)
    rates = {"butterfat": Q_(D(5), "USD/kg"), "protein": Q_(D(3), "USD/kg")}
    terms = agriculture.milk_component_price(quality, rates, currency="USD", milk_unit="kg")
    dairy = agriculture.DairySpot(contract=purchase("MILK", 100, "kg", None, "truck", pricing=terms),
                                   product="milk", quality=quality)
    return resolve(dairy.contract)


def livestock():
    weight = record_quantity(1000, "kg", stage="delivered", record_id="LIVE", source="SCALE",
                             observed_at=TRADE, method="weighbridge", basis="gross")
    product = SpotProduct(product_id="LIVE", specification=SpecificationReference(specification_id="SALE"),
                          commodity=CommodityReference(commodity_id="CATTLE"), contract_type="physical",
                          conventions=SpotConventions(delivery_timing="next_day"))
    award = markets.AuctionResult(
        auction_id="SALE", award_id="WIN", winner=BUYER, instrument=InstrumentReference(instrument_id="CATTLE"),
        quantity=weight.value, unit="kg", price=3, currency="USD", quotation_unit="USD/kg")
    allocation = markets.AwardAllocation.from_product(
        product=product, award=award, trade_id="SALE-1", contract_id="LOT-1", parties=PARTIES, trade_date=DAY,
        delivery_terms=SpotDeliveryTerms(delivery_mechanism="truck", location_reference=POINT),
        settlement_terms=SpotSettlementTerms(settlement_method="physical_delivery", settlement_currency="USD"))
    lot = markets.AwardLot(lot_id="LOT", quantity=weight.value, unit="kg", clearing_price=3, allocations=[allocation])
    sale = markets.AuctionAwards(organiser=SELLER, direction="sell", auction_id="SALE",
                                 pricing="uniform_price", lots=[lot], auction_format="ascending")
    trade, = sale.to_trades()
    dated = replace(trade.instrument, payment_method="delivery",
                    dates=SpotDates(trade_date=DAY, payment_due_date=DUE.date()))
    cattle = agriculture.LivestockSpot(contract=replace(allocation.contract, instrument=dated),
                                        species="cattle", headcount=2, live_weight=weight)
    return resolve(cattle.contract, HANDOVER, quantity_records=[weight])


def fertiliser():
    cargo = industrial.FertiliserSpot(contract=purchase("UREA", 100, "tonne", 300), product="urea",
                                       assay=industrial.FertilizerAssay(name="LAB", n_pct=46))
    if cargo.nutrient_mass(Q_(cargo.contract.quantity, "tonne"), nutrient="N").to("tonne").magnitude < 45:
        raise ValueError("Minimum nitrogen content unmet")
    return resolve(cargo.contract)


def certificate(profile, unit, *, vintage=2026):
    transfer = CertificateTransfer(registry_id="REG", entitlement_reference="LOT", receiving_account="DEST")
    contract = purchase(profile.attribute_type, 100, unit, 5, transfer=transfer)
    if profile is environmental.CarbonOffsetSpot and vintage not in (2025, 2026):
        raise ValueError("Vintage outside the agreed offset vintages")
    terms = environmental.EnvironmentalTerms(programme_id="DEMO", registry_id="REG", vintage=vintage,
                                             transfer_eligibility="eligible", expiry_date=DUE.date(),
                                             registry_timezone="UTC")
    validate_spot(contract, strict=True, environmental_terms=terms, registry_date=HANDOVER.date())
    plan = resolve(contract, reconcile=True)
    dated = plan.settlement.contract
    asset = profile(contract=dated, terms=terms)
    flow = plan.cashflows[0]
    cash = CashObligation(obligation_id="CASH", contract_id=dated.instrument.contract_id,
                          payer_id="BUYER", receiver_id="SELLER", due_date=DUE.date(),
                          convention_id="TERMS", reference_version="1", amount=flow.amount.value, currency="USD")
    registry = asset.settlement(trade=dated.record_trade(trade_id="TRADE", direction="buy"),
                                payment=cash, obligation_id="TRANSFER")
    confirmation = EntitlementTransferObservation(
        transfer_id="TX", entitlement_reference="LOT", registry_reference="REG", entitlement_kind=asset.entitlement_kind,
        unit=unit, source_reference="REGISTRY", transferred_at=HANDOVER, from_account_reference="ORIGIN",
        to_account_reference="DEST", transferred_quantity=100)
    return resolve(contract, DUE, registry_settlement=registry.confirm(confirmation), payment_events=[receipt(flow)])


def cross_currency():
    fixing = FXFixing(base="USD", quote="EUR", rate=D(".90"), timestamp=HANDOVER,
                      source="SYNTHETIC", tenor="spot", methodology="contract")
    return resolve(purchase("OIL", 1000, "bbl", 75, currency="EUR"), HANDOVER, pricing_inputs={"fx_fixing": fixing})


EXAMPLES = {
    "fixed_crude": physical_delivery,
    "benchmark_crude": benchmark_cargo,
    "provisional_lng": lng_cargo,
    "within_day_gas": within_day_gas,
    "day_ahead_power": power,
    "negative_power": lambda: power(-20),
    "warehouse_copper": copper,
    "allocated_gold": gold,
    "concentrate": concentrate,
    "wheat": wheat,
    "milk": milk,
    "livestock_auction": livestock,
    "fertiliser": fertiliser,
    "allowance": lambda: certificate(environmental.CarbonAllowanceSpot, "tCO2e"),
    "offset": lambda: certificate(environmental.CarbonOffsetSpot, "tCO2e"),
    "renewable": lambda: certificate(environmental.RenewableCertificateSpot, "REC"),
    "fx": cross_currency,
    "partial": lambda: physical_delivery(400),
    "rejected": lambda: physical_delivery(reject=True),
}


def describe(name, result):
    """Keep contractual consideration separate from confirmed settlement."""
    flows = " + ".join(f"{flow.currency} {flow.amount.value:,.2f} from {flow.payer.party_id}"
                       for flow in result.cashflows)
    print(f"{name:20} {result.status:20} {flows}")
    if result.reconciliation and result.reconciliation.is_complete:
        print("    Delivery and payment confirmed")
    elif result.unresolved_requirements:
        print("    Awaiting", ", ".join(item.name for item in result.unresolved_requirements))
        if result.reconciliation:
            positions = result.reconciliation.monetary.obligation_positions
            print("    Outstanding delivery", result.settlement.progress.outstanding_quantity,
                  result.quantities.contracted.unit)
            for flow in result.cashflows:
                balance = positions[flow.cashflow_id].outstanding_amount
                print(f"    Outstanding consideration {flow.currency} {balance:,.2f}")
            for failure in result.settlement.failures:
                print("    Contractual remedy", failure.event.payload["action"],
                      failure.event.payload["replacement_obligation_id"])


if __name__ == "__main__":
    for name, example in EXAMPLES.items():
        describe(name, example())
