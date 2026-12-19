from ..base import ObservableProfile, common, conditional

PROFILE = ObservableProfile(
    "grains", "agriculture",
    price=common("grain_price"),
    flow=conditional("loading_rate"),
    quality=common("moisture"),
    stock=common("silo_stock"),
    weather=common("rainfall"),
    capacity=conditional("silo_capacity"),
)
