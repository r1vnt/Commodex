from ..base import ObservableProfile, common

PROFILE = ObservableProfile(
    "natural_gas", "energy",
    price=common("hub_price"),
    flow=common("pipeline_flow"),
    quality=common("calorific_value"),
    stock=common("storage_inventory"),
    weather=common("heating_degree_days"),
    capacity=common("pipeline_capacity"),
)
