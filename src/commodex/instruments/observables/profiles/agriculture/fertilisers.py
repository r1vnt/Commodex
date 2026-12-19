from ..base import ObservableProfile, common, conditional

PROFILE = ObservableProfile(
    "fertilisers", "agriculture",
    price=common("fertiliser_price"),
    flow=conditional("production_rate"),
    quality=common("nutrient_content"),
    stock=common("warehouse_stock"),
    weather=conditional("rainfall"),
    capacity=conditional("production_capacity"),
)
