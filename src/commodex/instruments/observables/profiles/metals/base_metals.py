from ..base import ObservableProfile, common, conditional

PROFILE = ObservableProfile(
    "base_metals", "metals",
    price=common("metal_price"),
    flow=conditional("smelter_output"),
    quality=common("purity"),
    stock=common("warehouse_stock"),
    weather=conditional("rainfall"),
    capacity=conditional("smelter_capacity"),
)
