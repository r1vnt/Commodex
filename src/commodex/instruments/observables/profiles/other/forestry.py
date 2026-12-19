from ..base import ObservableProfile, common, conditional

PROFILE = ObservableProfile(
    "forestry", "other",
    price=common("timber_price"),
    flow=conditional("harvest_rate"),
    quality=common("moisture"),
    stock=common("timber_stock"),
    weather=common("rainfall"),
    capacity=conditional("mill_capacity"),
)
