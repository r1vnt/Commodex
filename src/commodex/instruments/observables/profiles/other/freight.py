from ..base import ObservableProfile, common, conditional

PROFILE = ObservableProfile(
    "freight", "other",
    price=common("route_assessment"),
    flow=conditional("loading_rate"),
    quality=conditional("cargo_grade"),
    weather=common("sea_conditions"),
    capacity=common("vessel_capacity"),
)
