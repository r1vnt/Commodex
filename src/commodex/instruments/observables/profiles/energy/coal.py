from ..base import ObservableProfile, common, conditional

PROFILE = ObservableProfile(
    "coal", "energy",
    price=common("coal_price"),
    flow=conditional("loading_rate"),
    quality=common("ash_content"),
    stock=common("stockpile"),
    weather=conditional("rainfall"),
    capacity=common("port_capacity"),
)
