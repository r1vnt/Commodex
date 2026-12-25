"""Products, listed contracts, cascade maps and continuous definitions from version 1 records.

Each function takes the ``data`` part of an already schema-validated record
and builds the typed objects through ``FuturesFactory`` and the contract
builders, so an external record can never create a future the library would
reject. Decimals arrive as strings and stay exact; dates are ISO strings.
"""

from __future__ import annotations

from collections.abc import Mapping
from datetime import date, time
from decimal import Decimal

from ....core.calendar.rolling.enums import ContractSelectionType, RollExposureBasis
from ....core.calendar.rolling.types import ContractSelectionSpec, RollStrategySpec
from ...base.references import BenchmarkReference, MarketReference
from ...observables.types import CommodityReference
from ...specifications.types import SpecificationReference
from ..base import FuturesInstrument, FuturesProduct
from ..continuous.definition import ContinuousSeriesDefinition
from ..contracts.delivery_period import DeliveryPeriodRules, DeliveryShape
from ..conventions import FuturesConventions
from ..exceptions import FuturesRegistryLookupError, UnsupportedFuturesTypeError
from ..expiry.cascading import CascadeMap, CascadeRule, CascadeStep
from ..factory import FuturesFactory
from ..quotation.economics import ContractEconomics
from ..quotation.price_limits import FuturesPriceLimits
from ..quotation.settlement_precision import SettlementPrecision
from ..references import GradeReference, LocationReference
from ..terms import FinalPriceTerms, FuturesDeliveryTerms, FuturesSettlementTerms

__all__ = ["RECORD_PRODUCT_KINDS", "cascade_map", "continuous_definition", "contract", "product",
           "sector_or_contract"]

RECORD_PRODUCT_KINDS = ("average_price", "cash", "daily_prompt", "delivery_period", "differential", "physical")


def _day(value):
    return date.fromisoformat(value) if value is not None else None


def _dec(value):
    return Decimal(value) if value is not None else None


def _economics(data) -> ContractEconomics:
    terms = {"contract_size": Decimal(data["contract_size"]), "size_unit": data["size_unit"],
             "currency": data["currency"], "quotation_unit": data["quotation_unit"],
             "tick_size": Decimal(data["tick_size"])}
    if "price_scale" in data:
        terms["price_scale"] = Decimal(data["price_scale"])
    return ContractEconomics(**terms)


def _final_price(data) -> FinalPriceTerms | None:
    if data is None:
        return None
    return FinalPriceTerms(source=data["source"], observable_id=data.get("observable_id"),
                           window_start=_day(data.get("window_start")), window_end=_day(data.get("window_end")))


def _delivery(data) -> FuturesDeliveryTerms | None:
    if data is None:
        return None
    return FuturesDeliveryTerms(
        delivery_style=data["delivery_style"],
        locations=tuple(LocationReference(location_id=x) for x in data.get("locations", ())),
        grades=tuple(GradeReference(grade_id=x) for x in data.get("grades", ())),
        delivery_start=_day(data.get("delivery_start")), delivery_end=_day(data.get("delivery_end")),
        warrant_system=data.get("warrant_system"), registry_id=data.get("registry_id"))


def _settlement_options(data) -> dict:
    options = {}
    if "settlement_currency" in data:
        options["settlement_currency"] = data["settlement_currency"]
    if "settlement_precision" in data:
        grid = data["settlement_precision"]
        options["settlement_precision"] = SettlementPrecision(increment=Decimal(grid["increment"]),
                                                              source=grid["source"])
    return options


def product(data) -> FuturesProduct:
    """A ``FuturesProduct`` from a ``futures_product`` record."""
    kind = data["kind"]
    if kind not in RECORD_PRODUCT_KINDS:
        raise UnsupportedFuturesTypeError(f"Product kind {kind!r} is not in the version 1 record format; build it "
                                          f"in code with FuturesFactory.product")
    terms = {
        "product_id": data["product_id"],
        "specification": SpecificationReference(specification_id=data["specification_id"],
                                                version=data.get("specification_version")),
        "commodity": CommodityReference(commodity_id=data["commodity_id"]),
        "market_reference": MarketReference(market_id=data["market_id"], market_type="exchange",
                                            venue_id=data.get("venue_id")),
        "economics": _economics(data["economics"]),
    }
    if "maturity_type" in data:
        terms["maturity_type"] = data["maturity_type"]
    if "price_limits" in data:
        limits = data["price_limits"]
        terms["price_limits"] = FuturesPriceLimits(
            absolute_move=_dec(limits.get("absolute_move")), fraction=_dec(limits.get("fraction")),
            expansions=tuple(Decimal(x) for x in limits.get("expansions", ())), floor=_dec(limits.get("floor")))
    if "conventions" in data:
        c = data["conventions"]
        terms["conventions"] = FuturesConventions(
            clearing_house_id=c.get("clearing_house_id"), timezone=c.get("timezone"),
            trading_day_close=time.fromisoformat(c["trading_day_close"]) if "trading_day_close" in c else None)
    options = _settlement_options(data)
    final_price = _final_price(data.get("final_price"))
    if kind == "cash":
        return FuturesFactory.product(kind="cash", final_price=final_price, settlement_options=options or None,
                                      reference_product=data.get("reference_product"), **terms)
    if kind == "physical":
        return FuturesFactory.product(kind="physical", final_price=final_price, settlement_options=options or None,
                                      delivery_terms=_delivery(data["delivery"]),
                                      assignment_method=data["assignment_method"], **terms)
    if kind == "average_price":
        return FuturesFactory.product(kind="average_price", observable_id=data.get("observable_id"),
                                      reference_product=data.get("reference_product"),
                                      settlement_options=options or None, **terms)
    if kind == "differential":
        return FuturesFactory.product(
            kind="differential", basis=data["basis"], final_price=final_price,
            benchmark=BenchmarkReference(benchmark_id=data["benchmark_id"]) if "benchmark_id" in data else None,
            benchmark_product=data.get("benchmark_product"), final_settlement=data.get("final_settlement", "cash"),
            settlement_options=options or None, **terms)
    settlement = FuturesSettlementTerms(final_settlement=data.get("final_settlement", "physical"),
                                        final_price=final_price or FinalPriceTerms(source="exchange_settlement"),
                                        **options)
    if kind == "delivery_period":
        return FuturesFactory.product(kind="delivery_period", settlement_terms=settlement,
                                      rules=_period_rules(data["delivery_period"]),
                                      delivery_terms=_delivery(data.get("delivery")), **terms)
    return FuturesFactory.product(kind="daily_prompt", settlement_terms=settlement,
                                  delivery_terms=_delivery(data.get("delivery")), **terms)


def _period_rules(data) -> DeliveryPeriodRules:
    shape = data.get("shape")
    shape = DeliveryShape.baseload() if shape is None else DeliveryShape(
        name=shape["name"], hours=frozenset(shape.get("hours", range(24))),
        weekdays=frozenset(shape.get("weekdays", range(7))),
        excluded_dates=tuple(date.fromisoformat(x) for x in shape.get("excluded_dates", ())))
    return DeliveryPeriodRules(rate=Decimal(data["rate"]), rate_unit=data["rate_unit"], interval=data["interval"],
                               quantity_unit=data["quantity_unit"], timezone=data["timezone"], shape=shape,
                               day_start_hour=data.get("day_start_hour", 0))


def contract(data) -> FuturesInstrument:
    """One listed maturity from a ``futures_contract`` record: its product, maturity and event dates."""
    events = {key: (tuple(date.fromisoformat(x) for x in value) if isinstance(value, list)
                    else date.fromisoformat(value)) for key, value in data["events"].items()}
    return FuturesFactory.contract(product(data["product"]), maturity=data["maturity"], events=events)


def sector_or_contract(data):
    """The contract wrapped in its declared sector (with ``sector_terms``), or the plain contract."""
    listed = contract(data)
    if data.get("sector") is None:
        if data.get("sector_terms"):
            raise UnsupportedFuturesTypeError("sector_terms need a sector")
        return listed
    from .sector_terms import sector_contract

    return sector_contract(data["sector"], listed, data.get("sector_terms"))


def cascade_map(data, products: Mapping[str, FuturesProduct] | None = None) -> CascadeMap:
    """A ``CascadeMap`` from a ``cascade_map`` record.

    Each step gives its child product in full (``child_product``) or by id
    (``child_product_id``), looked up in ``products``; an id that is not
    supplied is refused rather than guessed.
    """
    products = dict(products or {})
    rules = []
    for rule in data["rules"]:
        steps = []
        for step in rule["steps"]:
            if "child_product" in step:
                child = product(step["child_product"])
            elif step["child_product_id"] in products:
                child = products[step["child_product_id"]]
            else:
                raise FuturesRegistryLookupError(
                    f"Cascade rule {rule['rule_id']} names product {step['child_product_id']!r}, which was not "
                    f"supplied")
            steps.append(CascadeStep(child_product=child, unit=step["unit"], span=step.get("span", 1),
                                     count=step.get("count")))
        rules.append(CascadeRule(rule_id=rule["rule_id"], parent_product_id=rule["parent_product_id"],
                                 steps=tuple(steps), version=rule.get("version", 1),
                                 effective_from=_day(rule.get("effective_from")),
                                 source=rule.get("source", "product configuration")))
    return CascadeMap(rules=tuple(rules))


def continuous_definition(data) -> ContinuousSeriesDefinition:
    """A ``ContinuousSeriesDefinition`` from a ``continuous_definition`` record."""
    roll = data["roll"]
    selector = ContractSelectionSpec(selection_type=ContractSelectionType(roll.get("selection_type",
                                                                                  "next_listed_contract")),
                                     deferred_rank=roll.get("deferred_rank", 1))
    strategy = RollStrategySpec(strategy_id=roll["strategy_id"], selector=selector,
                                exposure_basis=RollExposureBasis(roll.get("exposure_basis", "contract_count")))
    terms = {key: data[key] for key in ("direction", "roll_date", "weighting", "price_field", "description")
             if key in data}
    if "target_maturity_days" in data:
        terms["target_maturity_days"] = Decimal(data["target_maturity_days"])
    return FuturesFactory.continuous(data["product_id"], strategy=strategy, adjustment=data["adjustment"],
                                     series_id=data.get("series_id"), version=data.get("version", "1"), **terms)
