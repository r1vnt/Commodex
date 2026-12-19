from ..base import ObservableProfile, common, conditional

PROFILE = ObservableProfile(
    "dairy", "agriculture",
    price=common("milk_price"),
    flow=common("milk_output"),
    quality=common("fat_content"),
    stock=common("cold_stock"),
    weather=conditional("temperature"),
    capacity=conditional("processing_capacity"),
)
