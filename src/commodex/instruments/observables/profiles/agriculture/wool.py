from ..base import ObservableProfile, common, conditional

PROFILE = ObservableProfile(
    "wool", "agriculture",
    price=common("wool_price"),
    flow=conditional("shearing_rate"),
    quality=common("fibre_diameter"),
    stock=common("bale_stock"),
    weather=common("rainfall"),
    capacity=conditional("warehouse_capacity"),
)
