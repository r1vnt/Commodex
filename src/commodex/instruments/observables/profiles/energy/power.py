from ..base import ObservableProfile, common, conditional

PROFILE = ObservableProfile(
    "power", "energy",
    price=common("wholesale_price"),
    flow=common("metered_generation"),
    quality=conditional("voltage"),
    stock=conditional("battery_inventory"),
    weather=common("wind_speed"),
    capacity=common("generation_capacity"),
)
