from ..base import ObservableProfile, common, conditional

PROFILE = ObservableProfile(
    "concentrates", "metals",
    price=common("concentrate_price"),
    flow=conditional("throughput"),
    quality=common("payable_content"),
    stock=common("stockpile"),
    weather=conditional("rainfall"),
    capacity=conditional("processing_capacity"),
)
