from ..base import ObservableProfile, common, conditional

PROFILE = ObservableProfile(
    "ferrous_metals", "metals",
    price=common("ore_price"),
    flow=conditional("production_rate"),
    quality=common("iron_content"),
    stock=common("yard_stock"),
    weather=conditional("rainfall"),
    capacity=conditional("furnace_capacity"),
)
