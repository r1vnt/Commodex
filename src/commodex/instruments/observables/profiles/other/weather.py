from ..base import ObservableProfile, common, conditional

PROFILE = ObservableProfile(
    "weather", "other",
    price=conditional("reference_price"),
    weather=common("temperature"),
)
