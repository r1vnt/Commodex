from ..base import ObservableProfile, common, conditional

PROFILE = ObservableProfile(
    "hydrogen", "energy",
    price=common("hydrogen_price"),
    flow=common("production_flow"),
    quality=common("purity"),
    stock=common("stored_hydrogen"),
    weather=conditional("temperature"),
    capacity=common("electrolyser_capacity"),
)
