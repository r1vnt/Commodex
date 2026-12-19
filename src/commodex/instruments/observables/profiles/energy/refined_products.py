from ..base import ObservableProfile, common, conditional

PROFILE = ObservableProfile(
    "refined_products", "energy",
    price=common("product_price"),
    flow=common("refinery_output"),
    quality=common("sulphur_content"),
    stock=common("product_stock"),
    weather=conditional("temperature"),
    capacity=common("refinery_capacity"),
)
