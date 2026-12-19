from ..base import ObservableProfile, common, conditional

PROFILE = ObservableProfile(
    "seafood", "other",
    price=common("catch_price"),
    flow=conditional("catch_rate"),
    quality=common("grade"),
    stock=common("frozen_stock"),
    weather=common("sea_temperature"),
    capacity=conditional("vessel_capacity"),
)
