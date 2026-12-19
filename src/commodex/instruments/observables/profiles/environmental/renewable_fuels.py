from ..base import ObservableProfile, common, conditional

PROFILE = ObservableProfile(
    "renewable_fuels", "environmental",
    price=common("credit_price"),
    flow=conditional("qualifying_volume"),
    quality=common("fuel_category"),
    stock=common("credit_balance"),
    weather=conditional("weather_conditions"),
    capacity=conditional("production_capacity"),
)
