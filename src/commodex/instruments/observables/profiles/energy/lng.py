from ..base import ObservableProfile, common, conditional

PROFILE = ObservableProfile(
    "lng", "energy",
    price=common("cargo_price"),
    flow=common("sendout_rate"),
    quality=common("methane_content"),
    stock=common("tank_inventory"),
    weather=conditional("sea_conditions"),
    capacity=common("regasification_capacity"),
)
