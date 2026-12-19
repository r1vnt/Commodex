from ..base import ObservableProfile, common, conditional

PROFILE = ObservableProfile(
    "crude_oil", "energy",
    price=common("settlement_price"),
    flow=common("pipeline_flow"),
    quality=common("api_gravity"),
    stock=common("tank_stock"),
    weather=conditional("storm_conditions"),
    capacity=common("terminal_capacity"),
)
