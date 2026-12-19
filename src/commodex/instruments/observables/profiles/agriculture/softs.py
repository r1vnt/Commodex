from ..base import ObservableProfile, common, conditional

PROFILE = ObservableProfile(
    "softs", "agriculture",
    price=common("crop_price"),
    flow=conditional("harvest_rate"),
    quality=common("defects"),
    stock=common("warehouse_stock"),
    weather=common("temperature"),
    capacity=conditional("storage_capacity"),
)
