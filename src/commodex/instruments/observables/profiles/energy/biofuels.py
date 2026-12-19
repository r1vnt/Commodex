from ..base import ObservableProfile, common, conditional

PROFILE = ObservableProfile(
    "biofuels", "energy",
    price=common("fuel_price"),
    flow=common("blending_flow"),
    quality=common("blend_ratio"),
    stock=common("fuel_inventory"),
    weather=conditional("precipitation"),
    capacity=common("blending_capacity"),
)
