from ..base import ObservableProfile, common, conditional

PROFILE = ObservableProfile(
    "precious_metals", "metals",
    price=common("bullion_price"),
    flow=conditional("refinery_output"),
    quality=common("fineness"),
    stock=common("vault_stock"),
    weather=conditional("rainfall"),
    capacity=conditional("refining_capacity"),
)
