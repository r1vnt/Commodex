from ..base import ObservableProfile, common, conditional

PROFILE = ObservableProfile(
    "lpg", "energy",
    price=common("cargo_price"),
    flow=common("loading_rate"),
    quality=common("propane_content"),
    stock=common("terminal_stock"),
    weather=conditional("temperature"),
    capacity=common("terminal_capacity"),
)
