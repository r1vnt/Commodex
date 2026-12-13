import pytest

from commodex.core.conventions import SourceType
from commodex.instruments import specifications as sp
from commodex.instruments.specifications import enums


@pytest.mark.parametrize(("classification", "members"), [
    (sp.InstrumentType, "SPOT FORWARD FUTURE SWAP OPTION SPREAD STRUCTURED CUSTOM"),
    (sp.MarketType, "EXCHANGE OTC PHYSICAL AUCTION TENDER"),
    (sp.CommoditySector, "ENERGY METALS INDUSTRIAL_METALS PRECIOUS_METALS FERROUS_METALS "
                         "CRITICAL_MINERALS AGRICULTURE LIVESTOCK DAIRY FERTILISERS CHEMICALS "
                         "ENVIRONMENTAL NUCLEAR FORESTRY FREIGHT WEATHER WATER OTHER"),
    (sp.SettlementType, "CASH PHYSICAL OPTIONAL HYBRID POSITION_CREATION"),
    (sp.QuantityType, "FIXED RATE_BASED VARIABLE FORMULA_BASED"),
    (sp.PriceType, "FIXED FLOATING INDEX_LINKED FORMULA DIFFERENTIAL"),
    (sp.SpecificationStatus, "DRAFT ACTIVE SUSPENDED DEPRECATED DELISTED ARCHIVED"),
    (sp.SpecificationScope, "GLOBAL MARKET VENUE PRODUCT SERIES CONTRACT"),
    (sp.UnderlyingType, "COMMODITY FUTURE INDEX BENCHMARK BASKET SPREAD ENTITLEMENT "
                        "GRADE COMMODITY_LOCATION FUTURES_PRODUCT RATIO FREIGHT_INDEX "
                        "WEATHER_INDEX CAPACITY EXTERNAL SPECIFICATION"),
    (sp.SpecificationSource, "USER_DEFINED EXTERNAL_PROVIDER BUILTIN SYNTHETIC"),
    (sp.TradingMode, "CONTINUOUS AUCTION BILATERAL REQUEST_FOR_QUOTE"),
    (sp.DeliveryType, "DISCRETE CONTINUOUS PROFILED ENTITLEMENT_TRANSFER"),
])
def test_classifications(classification, members):
    assert set(classification.__members__) == set(members.split())
    for name in members.split():
        assert classification(name.lower()) is classification[name]


def test_public_exports_and_shared_source():
    assert sp.SpecificationSource is SourceType
    for name in enums.__all__:
        assert name in sp.__all__
        assert getattr(sp, name) is getattr(enums, name)


def test_bilateral_forward_requires_no_venue():
    spec = sp.ProductSpecification(
        specification_id="gas-forward", version="1", product_id="gas", commodity_id="NG",
        instrument_type=sp.InstrumentType.FORWARD,
        parameters={"market": sp.MarketType.OTC, "trading_mode": sp.TradingMode.BILATERAL},
    )
    assert spec.venue_id is None
    assert spec.applies_to(sp.SpecificationContext(instrument_type="forward"))
    assert spec.parameters["market"] is sp.MarketType.OTC
