from ..base import ObservableProfile, common

PROFILE = ObservableProfile(
    "water", "other",
    price=common("water_price"),
    flow=common("discharge_rate"),
    quality=common("salinity"),
    stock=common("reservoir_storage"),
    weather=common("rainfall"),
    capacity=common("reservoir_capacity"),
)
