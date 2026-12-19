from ..base import ObservableProfile, common, conditional

PROFILE = ObservableProfile(
    "chemicals", "other",
    price=common("chemical_price"),
    flow=common("production_rate"),
    quality=common("purity"),
    stock=common("tank_stock"),
    weather=conditional("temperature"),
    capacity=common("plant_capacity"),
)
