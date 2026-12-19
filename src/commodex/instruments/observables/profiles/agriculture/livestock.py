from ..base import ObservableProfile, common, conditional

PROFILE = ObservableProfile(
    "livestock", "agriculture",
    price=common("livestock_price"),
    quality=common("grade"),
    stock=common("herd_size"),
    weather=common("temperature"),
    capacity=conditional("housing_capacity"),
)
