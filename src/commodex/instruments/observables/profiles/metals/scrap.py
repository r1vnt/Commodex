from ..base import ObservableProfile, common, conditional

PROFILE = ObservableProfile(
    "scrap", "metals",
    price=common("scrap_price"),
    flow=conditional("recycling_rate"),
    quality=common("contamination"),
    stock=common("yard_stock"),
    weather=conditional("rainfall"),
    capacity=conditional("processing_capacity"),
)
