from ..base import ObservableProfile, common, conditional

PROFILE = ObservableProfile(
    "oilseeds", "agriculture",
    price=common("seed_price"),
    flow=conditional("crush_rate"),
    quality=common("oil_content"),
    stock=common("seed_stock"),
    weather=common("rainfall"),
    capacity=conditional("crushing_capacity"),
)
